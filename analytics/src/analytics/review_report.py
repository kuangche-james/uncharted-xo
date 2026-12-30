"""`python -m analytics.review_report`: M6 Polars review report (#258).

Reads the frozen M1-M5 evidence from #256 (`docs/evidence/m6/manifest.json`, `pulls.jsonl`, and
`docs/reviews/m4/`, `docs/reviews/m5/`), runs one versioned Polars calculation, and emits one report
in two forms (`report.json` and `report.md`) verified to agree.

Any missing, changed, unlisted, symlinked, or malformed frozen file refuses the entire run and
writes nothing: per CODING_STANDARDS.md ("A bad record costs only itself"), a partial tally of
frozen evidence would look like a complete report.
"""

from __future__ import annotations

import argparse
import errno
import fcntl
import hashlib
import json
import math
import os
import re
import stat
import sys
import tempfile
import unicodedata
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

import polars as pl

SCHEMA_VERSION = 1
CALCULATION_VERSION = "1.0.0"
QUANTILE_METHOD = "linear"
TOLERANCES: dict[str, float] = {
    "json_float_abs": 1e-6,
    "markdown_minutes_abs": 0.01,
    "markdown_seconds_abs": 0.1,
    "markdown_rate_abs": 0.0001,
}

EVIDENCE_DIR = "docs/evidence/m6"
MANIFEST_PATH = f"{EVIDENCE_DIR}/manifest.json"
PULLS_PATH = f"{EVIDENCE_DIR}/pulls.jsonl"
RECORD_DIRS: dict[int, str] = {4: "docs/reviews/m4", 5: "docs/reviews/m5"}
M4_LEDGERS: tuple[int, ...] = (
    141, 142, 145, 146, 147, 151, 152, 153, 155, 156, 157, 160, 161, 163,
    164, 165, 166, 171, 172, 174, 176, 177, 178, 181, 188, 190, 196,
)  # fmt: skip
M4_CODE_PRS = range(147, 182)
M4_STANDARDIZED_PRS = range(141, 197)
FIRST_RECORDED_PR = 141
BOOTSTRAP_PR = 304
UTC_SECOND_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
REAL_VERDICTS: tuple[str, ...] = ("real code bug", "real doc error", "real test gap")
VERDICTS: tuple[str, ...] = (
    *REAL_VERDICTS,
    "design note or accepted risk",
    "nit",
    "speculative",
    "hallucinated",
)
BUCKET_KEYS: dict[str, str] = {
    "real code bug": "real_code_bug",
    "real doc error": "real_doc_error",
    "real test gap": "real_test_gap",
}
BAD_CATEGORIES = ("Cc", "Cf", "Cs", "Zl", "Zp")
AGENTS: tuple[str, ...] = ("codex", "claude", "antigravity")
ATTEMPT_STATUSES: tuple[str, ...] = (
    "pending",
    "completed",
    "timed_out",
    "quota_exhausted",
    "unavailable",
    "failed",
    "ambiguous",
    "superseded",
)
OTHER_STATUSES: tuple[str, ...] = (
    "pending",
    "failed",
    "quota_exhausted",
    "unavailable",
    "ambiguous",
)
UUID4_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
SHA40_RE = re.compile(r"[0-9a-f]{40}")
UTC_ANY_RE = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T([01][0-9]|2[0-3]):[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?Z"
)
VENDORED_PREFIXES: tuple[str, ...] = (".agents/skills/", "omarchy/vendor/")
POLICY_DEFS: tuple[tuple[str, str], ...] = (
    ("m1_pre_coderabbit", "M1 PRs #6-#7 before .coderabbit.yaml"),
    ("m1_coderabbit", "M1 PRs #8-#20 with CodeRabbit"),
    ("m2_m3_coderabbit_cubic", "M2-M3 PRs #21-#110 with CodeRabbit and cubic"),
    ("m4_coderabbit_only", "M4 PRs #112-#146 with CodeRabbit only"),
    ("m4_coderabbit_codex", "M4 PRs #147-#200 with CodeRabbit and Codex"),
    ("m5_pre_bootstrap", "M5 PRs #202 and #291-#304 before #150 bootstrap"),
    ("m5_two_reviewers", "M5 PRs #306-#352 with two independent reviewers per non-docs PR"),
)
PENDING_COHORTS: tuple[dict[str, Any], ...] = (
    {
        "cohort_id": "m6_one_reviewer_adr_0007",
        "description": "M6 code PRs under ADR-0007 one-reviewer policy (after #346)",
        "status": "pending",
        "coverage": "unavailable",
        "distinct_confirmed_defects": None,
        "distinct_historical_real_findings": None,
    },
    {
        "cohort_id": "m6_diff_cover_pilot_341",
        "description": "Prospective M6 diff-cover trial cohort (#341), never pooled with M1-M5",
        "status": "pending",
        "coverage": "unavailable",
        "distinct_confirmed_defects": None,
        "distinct_historical_real_findings": None,
    },
    {
        "cohort_id": "m6_promptfoo_pilot_355",
        "description": "Offline Promptfoo evaluation pilot (#355), never pooled with M1-M5",
        "status": "pending",
        "coverage": "unavailable",
        "distinct_confirmed_defects": None,
        "distinct_historical_real_findings": None,
    },
)


class ReviewReportError(ValueError):
    """Raised when frozen inputs are corrupt, missing, or inconsistent, or outputs disagree."""


def _no_constant(token: str) -> Any:
    raise ValueError(f"nonstandard JSON constant {token}")


def _finite_float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        shown = token if len(token) <= 64 else f"{token[:64]}..."
        raise ValueError(f"non-finite JSON number {shown}")
    return value


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("repeated JSON key")
    return record


def _loads_strict(text: str) -> Any:
    return json.loads(
        text,
        object_pairs_hook=_unique_keys,
        parse_constant=_no_constant,
        parse_float=_finite_float,
    )


def _is_safe_relpath(rel: Any) -> bool:
    if type(rel) is not str or not rel or rel.startswith("/") or "\\" in rel or "\x00" in rel:
        return False
    parts = PurePosixPath(rel).parts
    return bool(parts) and all(part not in ("", ".", "..") for part in parts)


def _reject_symlinks(root: Path, rel: str) -> Path:
    """Return the path under root, rejecting symlinks on any component from root to target."""
    root_resolved = root.resolve()
    current = root
    for part in PurePosixPath(rel).parts:
        current = current / part
        if current.is_symlink():
            raise ReviewReportError(f"{rel}: symlink not allowed")
    resolved = current.resolve()
    if root_resolved not in resolved.parents:
        raise ReviewReportError(f"{rel}: unsafe path escapes repository root")
    return current


def _read_regular_bytes(root: Path, rel: str) -> bytes:
    path = _reject_symlinks(root, rel)
    try:
        if not path.exists():
            raise ReviewReportError(f"{rel}: missing")
        if not path.is_file():
            raise ReviewReportError(f"{rel}: not a regular file")
        return path.read_bytes()
    except OSError as error:
        raise ReviewReportError(f"{rel}: missing or unreadable ({error.strerror})") from None


def _is_pos_int(value: Any) -> bool:
    return type(value) is int and 0 < value < 2**63


def _is_nonneg_int(value: Any) -> bool:
    return type(value) is int and 0 <= value < 2**63


def _is_utc_second(value: Any) -> bool:
    if type(value) is not str:
        return False
    try:
        return datetime.strptime(value, UTC_SECOND_FORMAT).strftime(UTC_SECOND_FORMAT) == value
    except ValueError:
        return False


def _is_text(value: Any) -> bool:
    return type(value) is str and value != ""


def _is_history(value: Any) -> bool:
    return (
        type(value) is list
        and all(
            type(change) is dict
            and _is_utc_second(change.get("at"))
            and (change.get("milestone", 0) is None or _is_pos_int(change.get("milestone")))
            for change in value
        )
        and value == sorted(value, key=lambda change: change["at"])
    )


def _is_note(*texts: str):
    return lambda value: value is None or (
        type(value) is dict
        and _is_pos_int(value.get("milestone"))
        and all(_is_text(value.get(text)) for text in texts)
    )


PULL_FIELDS: dict[str, Any] = {
    "pull_request": lambda v: type(v) is int and 0 < v < 10**6,
    "title": _is_text,
    "bot": lambda v: type(v) is bool,
    "base": _is_text,
    "created_at": _is_utc_second,
    "merged_at": lambda v: v is None or _is_utc_second(v),
    "milestones": _is_history,
    "issues": lambda v: (
        type(v) is list
        and all(
            type(issue) is dict
            and type(issue.get("number")) is int
            and 0 < issue.get("number") < 10**6
            and _is_text(issue.get("relation"))
            and _is_history(issue.get("milestones"))
            for issue in v
        )
    ),
    "named_in": _is_note("path"),
    "carried_from": _is_note("path"),
    "decision": _is_note("by", "reason"),
    "files": lambda v: type(v) is list and v != [] and all(_is_text(path) for path in v),
}


def _load_manifest(root: Path) -> tuple[dict[str, Any], str]:
    raw = _read_regular_bytes(root, MANIFEST_PATH)
    try:
        manifest = _loads_strict(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ReviewReportError(f"{MANIFEST_PATH}: {error}") from None
    if type(manifest) is not dict:
        raise ReviewReportError(f"{MANIFEST_PATH}: not a JSON object")
    if not _is_pos_int(manifest.get("version")):
        raise ReviewReportError(f"{MANIFEST_PATH}: invalid version")
    github = manifest.get("github")
    if (
        type(github) is not dict
        or not _is_pos_int(github.get("last_pull_request"))
        or type(github.get("main_at")) is not str
        or not github.get("main_at")
    ):
        raise ReviewReportError(f"{MANIFEST_PATH}: invalid github metadata")
    milestones = manifest.get("milestones")
    if type(milestones) is not list or not milestones:
        raise ReviewReportError(f"{MANIFEST_PATH}: invalid milestones")
    for window in milestones:
        if (
            type(window) is not dict
            or not _is_pos_int(window.get("milestone"))
            or not _is_utc_second(window.get("closed_at"))
        ):
            raise ReviewReportError(f"{MANIFEST_PATH}: invalid milestone entry")
    files = manifest.get("files")
    if type(files) is not list or not files:
        raise ReviewReportError(f"{MANIFEST_PATH}: invalid files list")
    for entry in files:
        if (
            type(entry) is not dict
            or type(entry.get("path")) is not str
            or not _is_nonneg_int(entry.get("size"))
            or type(entry.get("sha256")) is not str
            or len(entry.get("sha256")) != 64
        ):
            raise ReviewReportError(f"{MANIFEST_PATH}: invalid file entry")
        if not _is_safe_relpath(entry["path"]):
            raise ReviewReportError(f"{MANIFEST_PATH}: {entry['path']}: unsafe path")
    return manifest, hashlib.sha256(raw).hexdigest()


def _verify_manifest_files(root: Path, manifest: dict[str, Any]) -> None:
    problems: list[str] = []
    entries = manifest["files"]
    listed = Counter(entry["path"] for entry in entries)
    needed = {PULLS_PATH} | {f"{RECORD_DIRS[4]}/pr-{num}.jsonl" for num in M4_LEDGERS}
    present = set(needed)
    for folder in RECORD_DIRS.values():
        folder_path = _reject_symlinks(root, folder)
        if not folder_path.is_dir():
            problems.append(f"{folder}: missing directory")
            continue
        for item in folder_path.iterdir():
            rel = f"{folder}/{item.name}"
            if item.is_symlink():
                problems.append(f"{rel}: symlink not allowed")
            else:
                present.add(rel)

    problems.extend(f"{path}: not in the manifest" for path in sorted(present - listed.keys()))
    problems.extend(f"{path}: listed twice" for path, times in sorted(listed.items()) if times > 1)
    for entry in entries:
        rel = entry["path"]
        try:
            content = _read_regular_bytes(root, rel)
        except ReviewReportError as error:
            problems.append(str(error))
            continue
        if (len(content), hashlib.sha256(content).hexdigest()) != (entry["size"], entry["sha256"]):
            problems.append(f"{rel}: changed since the freeze")
    if problems:
        raise ReviewReportError("\n".join(problems))


def _read_jsonl(root: Path, rel: str, fields: dict[str, Any]) -> list[dict[str, Any]]:
    raw = _read_regular_bytes(root, rel)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ReviewReportError(f"{rel}: {error}") from None
    if text == "":
        return []
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    rows: list[dict[str, Any]] = []
    for line_no, line in enumerate(lines, 1):
        try:
            record = _loads_strict(line)
        except (ValueError, RecursionError) as error:
            raise ReviewReportError(f"{rel}:{line_no}: {error}") from None
        if type(record) is not dict:
            raise ReviewReportError(f"{rel}:{line_no}: not an object")
        lacks = [field for field in fields if field not in record]
        if lacks:
            raise ReviewReportError(f"{rel}:{line_no}: no {', '.join(lacks)}")
        wrong = [field for field, valid in fields.items() if not valid(record[field])]
        if wrong:
            raise ReviewReportError(f"{rel}:{line_no}: invalid {', '.join(wrong)}")
        rows.append(record)
    return rows


def _is_doc(path: str) -> bool:
    return path.endswith(".md") or path.startswith("docs/reviews/")


def _is_docs_only(files: list[str]) -> bool:
    return bool(files) and all(_is_doc(path) for path in files)


def _is_m4_code(pull: dict[str, Any]) -> bool:
    return not pull["bot"] and any(
        not (path.endswith(".md") or path.startswith(("docs/", ".agents/")))
        and path != ".coderabbit.yaml"
        for path in pull["files"]
    )


def _record_folder(pull: dict[str, Any]) -> int | None:
    for milestone, folder in RECORD_DIRS.items():
        if all(path.startswith(f"{folder}/") for path in pull["files"]):
            return milestone
    return None


def _milestone_at(history: list[dict[str, Any]], timestamp: str) -> int | None:
    changes = [change["milestone"] for change in history if change["at"] <= timestamp]
    return changes[-1] if changes else None


def _origin_milestones(pull: dict[str, Any]) -> list[int]:
    started = [
        change["milestone"]
        for issue in pull["issues"]
        for change in issue["milestones"]
        if change["milestone"] is not None and change["at"] <= pull["merged_at"]
    ]
    if pull["carried_from"]:
        started.append(pull["carried_from"]["milestone"])
    return started


def _attribute_milestone(
    pull: dict[str, Any], manifest: dict[str, Any], listed: set[str]
) -> tuple[int | None, int | None, str | None]:
    """Return (delivered, origin, rule) matching #210/#256 rule order."""
    merged_at = pull["merged_at"]
    claims: list[tuple[str, int]] = []
    if decision := pull["decision"]:
        claims.append(("Decision", decision["milestone"]))
    if milestone := _milestone_at(pull["milestones"], merged_at):
        claims.append(("PR milestone", milestone))
    for issue in pull["issues"]:
        if milestone := _milestone_at(issue["milestones"], merged_at):
            claims.append(("Linked issue", milestone))
    for milestone, folder in RECORD_DIRS.items():
        if f"{folder}/pr-{pull['pull_request']}.jsonl" in listed:
            claims.append(("Committed record", milestone))
    if milestone := _record_folder(pull):
        claims.append(("Committed record", milestone))
    if named := pull["named_in"]:
        claims.append(("Committed record", named["milestone"]))
    for window in manifest["milestones"]:
        if merged_at <= window["closed_at"]:
            claims.append(("Date window", window["milestone"]))
            break
    if not claims:
        return None, None, None
    valid_milestones = {window["milestone"] for window in manifest["milestones"]}
    candidates = _origin_milestones(pull)
    for milestone in [*candidates, *(claim[1] for claim in claims)]:
        if milestone not in valid_milestones:
            raise ReviewReportError(
                f"{PULLS_PATH}: PR {pull['pull_request']}: M{milestone} is not in the manifest"
            )
    rule, delivered = claims[0]
    origin = min([*candidates, delivered])
    return delivered, origin, rule


def _is_dependency_path(path: str, files: list[str]) -> bool:
    if path.startswith(VENDORED_PREFIXES):
        return True
    name = path.rpartition("/")[2]
    if name == "pyproject.toml":
        return path.removesuffix(name) + "uv.lock" in files
    return name.endswith((".lock", ".pin")) or name == "requirements.txt"


def _is_dependency_only(files: list[str]) -> bool:
    return bool(files) and not _is_docs_only(files) and all(
        _is_doc(path) or _is_dependency_path(path, files) for path in files
    )


def _policy_for(milestone: int | None, pull_request: int) -> str:
    if milestone is None:
        return "unresolved"
    if milestone == 1:
        return "m1_pre_coderabbit" if pull_request < 8 else "m1_coderabbit"
    if milestone in (2, 3):
        return "m2_m3_coderabbit_cubic"
    if milestone == 4:
        return "m4_coderabbit_only" if pull_request < 147 else "m4_coderabbit_codex"
    if milestone == 5:
        return "m5_pre_bootstrap" if pull_request <= BOOTSTRAP_PR else "m5_two_reviewers"
    return "m6_one_reviewer"


def _select_production_sample(pulls_df: pl.DataFrame) -> tuple[list[int], list[int]]:
    """Mirror #241 production sample selection from merged PRs with bootstrap #304."""
    ordered = pulls_df.sort(["merged_at", "pull_request"])
    eligible: list[int] = []
    bootstrapped = False
    for row in ordered.iter_rows(named=True):
        pr = row["pull_request"]
        if pr == BOOTSTRAP_PR:
            bootstrapped = True
            continue
        if (
            not bootstrapped
            or row["docs_only"]
            or row["dependency_only"]
            or row["policy_id"] != "m5_two_reviewers"
        ):
            continue
        eligible.append(pr)
    return eligible[:5], eligible[5:]


def _load_pulls_df(
    root: Path, manifest: dict[str, Any]
) -> tuple[pl.DataFrame, list[int], int]:
    pulls = _read_jsonl(root, PULLS_PATH, PULL_FIELDS)
    counts = Counter(pull["pull_request"] for pull in pulls)
    twice = [f"PR {number} is listed twice" for number, times in sorted(counts.items()) if times > 1]
    if twice:
        raise ReviewReportError("\n".join(twice))

    listed = {entry["path"] for entry in manifest["files"]}
    merged_rows: list[dict[str, Any]] = []
    excluded_not_merged: list[int] = []
    unresolved = 0
    for line_no, pull in enumerate(pulls, 1):
        if pull["merged_at"] and pull["merged_at"] < pull["created_at"]:
            raise ReviewReportError(f"{PULLS_PATH}:{line_no}: merged before it was created")
        if pull["merged_at"] is None or pull["base"] != "main":
            excluded_not_merged.append(pull["pull_request"])
            continue
        delivered, origin, rule = _attribute_milestone(pull, manifest, listed)
        if delivered is None:
            unresolved += 1
        created = datetime.fromisoformat(pull["created_at"])
        merged = datetime.fromisoformat(pull["merged_at"])
        merged_rows.append(
            {
                "pull_request": pull["pull_request"],
                "milestone": delivered,
                "origin": origin,
                "carried_over": delivered is not None and origin != delivered,
                "rule": rule,
                "policy_id": _policy_for(delivered, pull["pull_request"]),
                "bot": pull["bot"],
                "docs_only": _is_docs_only(pull["files"]),
                "dependency_only": _is_dependency_only(pull["files"]),
                "archive_only": _record_folder(pull) is not None,
                "m4_code": _is_m4_code(pull),
                "created_at": pull["created_at"],
                "merged_at": pull["merged_at"],
                "elapsed_seconds": (merged - created).total_seconds(),
            }
        )
    schema = {
        "pull_request": pl.Int64,
        "milestone": pl.Int64,
        "origin": pl.Int64,
        "carried_over": pl.Boolean,
        "rule": pl.String,
        "policy_id": pl.String,
        "bot": pl.Boolean,
        "docs_only": pl.Boolean,
        "dependency_only": pl.Boolean,
        "archive_only": pl.Boolean,
        "m4_code": pl.Boolean,
        "created_at": pl.String,
        "merged_at": pl.String,
        "elapsed_seconds": pl.Float64,
    }
    return pl.DataFrame(merged_rows, schema=schema), sorted(excluded_not_merged), unresolved


def _delivery_quantiles(frame: pl.DataFrame, *, excluded_count: int, exclusions: dict[str, int]) -> dict[str, Any]:
    count = frame.height
    if count == 0:
        return {
            "population": 0,
            "excluded_count": excluded_count,
            "exclusions": exclusions,
            "median_seconds": None,
            "median_minutes": None,
            "p90_seconds": None,
            "p90_minutes": None,
            "coverage": "unavailable",
        }
    stats = frame.select(
        pl.col("elapsed_seconds").quantile(0.5, interpolation=QUANTILE_METHOD).alias("med"),
        pl.col("elapsed_seconds").quantile(0.9, interpolation=QUANTILE_METHOD).alias("p90"),
    ).row(0, named=True)
    med_s = float(stats["med"])
    p90_s = float(stats["p90"])
    return {
        "population": count,
        "excluded_count": excluded_count,
        "exclusions": exclusions,
        "median_seconds": med_s,
        "median_minutes": round(med_s / 60.0, 2),
        "p90_seconds": p90_s,
        "p90_minutes": round(p90_s / 60.0, 2),
        "coverage": "complete",
    }


def _delivery_block(frame: pl.DataFrame) -> dict[str, Any]:
    all_merged = _delivery_quantiles(frame, excluded_count=0, exclusions={})
    bot_excluded = int(frame.filter(pl.col("bot")).height)
    docs_excluded = int(frame.filter((~pl.col("bot")) & pl.col("docs_only")).height)
    filtered = frame.filter((~pl.col("bot")) & (~pl.col("docs_only")))
    non_docs = _delivery_quantiles(
        filtered,
        excluded_count=bot_excluded + docs_excluded,
        exclusions={"bot": bot_excluded, "docs_only": docs_excluded},
    )
    return {"all_merged": all_merged, "non_docs_non_bot": non_docs}


def _is_review_text(value: Any) -> bool:
    return (
        type(value) is str
        and value != ""
        and value == value.strip()
        and all(unicodedata.category(ch) not in BAD_CATEGORIES for ch in value)
    )


REVIEW_FIELDS: dict[str, Any] = {
    "id": _is_review_text,
    "reviewer": _is_review_text,
    "stage": _is_review_text,
    "severity": _is_review_text,
    "verdict": lambda v: type(v) is str and v in VERDICTS,
    "verdict_by": lambda v: type(v) is str and v in ("agent", "owner"),
    "resolution": _is_review_text,
    "same_as": lambda v: v is None or _is_review_text(v),
}


def _rate(numerator: int | None, denominator: int | None) -> dict[str, int | float | None]:
    if numerator is None or denominator is None or denominator == 0:
        return {"numerator": numerator, "denominator": denominator, "rate": None}
    return {"numerator": numerator, "denominator": denominator, "rate": numerator / denominator}


def _resolve_groups(rows: list[dict[str, Any]], rel: str) -> list[str]:
    by_id: dict[str, dict[str, Any]] = {}
    for row in rows:
        rid = row["id"]
        if rid in by_id:
            raise ReviewReportError(f"{rel}: duplicate finding id {rid}")
        by_id[rid] = row
    resolved: list[str] = []
    for row in rows:
        current = row["id"]
        seen = {current}
        parent = row["same_as"]
        while parent is not None:
            if parent in seen:
                raise ReviewReportError(f"{rel}: {row['id']}: same_as cycle at {parent}")
            if parent not in by_id:
                raise ReviewReportError(f"{rel}: {row['id']}: same_as target {parent} not found")
            seen.add(parent)
            current = parent
            parent = by_id[current]["same_as"]
        resolved.append(current)
    return resolved


def _load_review_files(
    root: Path, manifest: dict[str, Any]
) -> tuple[dict[int, str], pl.DataFrame, list[dict[str, Any]]]:
    """Load all PR finding files and closing review files separately.

    Returns (pr_to_relpath, findings_df, closing_reviews).
    """
    pr_files: dict[int, str] = {}
    finding_rows: list[dict[str, Any]] = []
    closing_counts: dict[int, dict[str, int]] = {}

    for entry in sorted(manifest["files"], key=lambda item: item["path"]):
        rel = entry["path"]
        posix = PurePosixPath(rel)
        parent = posix.parent.as_posix()
        if parent not in RECORD_DIRS.values():
            continue
        name = posix.name
        if name.endswith(".attempts.jsonl"):
            continue
        folder_ms = next(ms for ms, folder in RECORD_DIRS.items() if folder == parent)
        if name in ("signoff.jsonl", "audit.jsonl"):
            rows = _read_jsonl(root, rel, REVIEW_FIELDS)
            _resolve_groups(rows, rel)
            slot = closing_counts.setdefault(folder_ms, {"signoff_rows": 0, "audit_rows": 0})
            slot["signoff_rows" if name == "signoff.jsonl" else "audit_rows"] += len(rows)
            continue
        if not (name.startswith("pr-") and name.endswith(".jsonl")):
            continue
        pr_str = name[3:-6]
        if not pr_str.isdigit():
            raise ReviewReportError(f"{rel}: unrecognized review filename")
        pr_num = int(pr_str)
        if pr_num in pr_files:
            raise ReviewReportError(f"{rel}: duplicate finding file for PR {pr_num}")
        pr_files[pr_num] = rel
        rows = _read_jsonl(root, rel, REVIEW_FIELDS)
        groups = _resolve_groups(rows, rel)
        for row_index, (row, group_id) in enumerate(zip(rows, groups, strict=True)):
            finding_rows.append(
                {
                    "pull_request": pr_num,
                    "source_file": rel,
                    "row_index": row_index,
                    "id": row["id"],
                    "group_id": group_id,
                    "reviewer": row["reviewer"],
                    "stage": row["stage"],
                    "severity": row["severity"],
                    "verdict": row["verdict"],
                    "verdict_by": row["verdict_by"],
                    "resolution": row["resolution"],
                    "is_real": row["verdict"] in REAL_VERDICTS,
                }
            )

    schema = {
        "pull_request": pl.Int64,
        "source_file": pl.String,
        "row_index": pl.Int64,
        "id": pl.String,
        "group_id": pl.String,
        "reviewer": pl.String,
        "stage": pl.String,
        "severity": pl.String,
        "verdict": pl.String,
        "verdict_by": pl.String,
        "resolution": pl.String,
        "is_real": pl.Boolean,
    }
    closing = [
        {"milestone": ms, "signoff_rows": counts["signoff_rows"], "audit_rows": counts["audit_rows"]}
        for ms, counts in sorted(closing_counts.items())
    ]
    return pr_files, pl.DataFrame(finding_rows, schema=schema), closing


def _count_owner_confirmed(
    groups_df: pl.DataFrame,
) -> tuple[int, dict[str, int], list[str]]:
    confirmed_buckets = {key: 0 for key in BUCKET_KEYS.values()}
    disputed_owner: list[str] = []
    confirmed_total = 0
    for item in groups_df.filter(pl.col("owner_verdicts").list.len() > 0).iter_rows(named=True):
        verdicts = item["owner_verdicts"]
        if len(verdicts) > 1:
            disputed_owner.append(item["group_id"])
            continue
        verdict = verdicts[0]
        if verdict in REAL_VERDICTS:
            confirmed_total += 1
            confirmed_buckets[BUCKET_KEYS[verdict]] += 1
    return confirmed_total, confirmed_buckets, sorted(disputed_owner)


def _summarize_findings_subset(
    frame: pl.DataFrame, *, file_count: int
) -> dict[str, Any]:
    """Compute distinct/unique/shared real findings and confirmed defects via Polars."""
    zero_buckets = {key: 0 for key in BUCKET_KEYS.values()}
    if frame.is_empty():
        return {
            "files": file_count,
            "rows": 0,
            "groups": 0,
            "distinct_historical_real_findings": 0,
            "historical_post_pr_only": 0,
            "historical_buckets": dict(zero_buckets),
            "historical_post_pr_buckets": dict(zero_buckets),
            "agent_assessed_real_groups": 0,
            "owner_confirmed_real_groups": 0,
            "shared_real_groups": 0,
            "conflicting_groups": [],
            "disputed_owner_groups": [],
            "distinct_confirmed_defects": 0,
            "confirmed_post_pr_only": 0,
            "confirmed_buckets": dict(zero_buckets),
            "confirmed_post_pr_buckets": dict(zero_buckets),
            "raw_real_rows": {"total": 0, "agent": 0, "owner": 0},
            "by_review": [],
        }

    ordered = frame.sort("pull_request", "row_index")
    groups_df = ordered.group_by(["pull_request", "group_id"], maintain_order=True).agg(
        pl.col("verdict").first().alias("first_verdict"),
        pl.col("verdict").n_unique().alias("verdict_count"),
        pl.col("reviewer").n_unique().alias("reviewer_count"),
        pl.col("verdict").filter(pl.col("verdict_by") == "owner").unique().alias("owner_verdicts"),
        (pl.col("stage") == "post-pr").any().alias("has_post_pr"),
    )

    real_groups = groups_df.filter(pl.col("first_verdict").is_in(list(REAL_VERDICTS)))
    hist_buckets = {
        key: int(real_groups.filter(pl.col("first_verdict") == verdict).height)
        for verdict, key in BUCKET_KEYS.items()
    }
    post_real_groups = real_groups.filter(pl.col("has_post_pr"))
    hist_post_buckets = {
        key: int(post_real_groups.filter(pl.col("first_verdict") == verdict).height)
        for verdict, key in BUCKET_KEYS.items()
    }

    def _group_sort_key(gid: str) -> tuple[int, int, str]:
        if gid.startswith("pr") and "-" in gid:
            head, tail = gid[2:].split("-", 1)
            if head.isdigit() and tail.isdigit():
                return (int(head), int(tail), gid)
        return (0, 0, gid)

    conflicting = sorted(
        groups_df.filter(pl.col("verdict_count") > 1)["group_id"].to_list(),
        key=_group_sort_key,
    )

    confirmed_total, confirmed_buckets, disputed_owner = _count_owner_confirmed(groups_df)
    real_owner_confirmed, _, _ = _count_owner_confirmed(real_groups)
    confirmed_post_total, confirmed_post_buckets, _ = _count_owner_confirmed(
        groups_df.filter(pl.col("has_post_pr"))
    )

    raw_real = ordered.filter(pl.col("is_real"))
    raw_agent = int(raw_real.filter(pl.col("verdict_by") == "agent").height)
    raw_owner = int(raw_real.filter(pl.col("verdict_by") == "owner").height)

    real_pairs = (
        ordered.join(
            real_groups.select(["pull_request", "group_id", "first_verdict", "reviewer_count"]),
            on=["pull_request", "group_id"],
            how="inner",
        )
        .select(["pull_request", "group_id", "reviewer", "first_verdict", "reviewer_count"])
        .unique()
    )
    by_rev_df = (
        real_pairs.group_by("reviewer")
        .agg(
            pl.len().alias("distinct_real"),
            (pl.col("reviewer_count") == 1).sum().alias("unique_real"),
            (pl.col("reviewer_count") > 1).sum().alias("shared_real"),
            *[
                ((pl.col("reviewer_count") == 1) & (pl.col("first_verdict") == verdict))
                .sum()
                .alias(f"unique_{key}")
                for verdict, key in BUCKET_KEYS.items()
            ],
            *[
                (pl.col("first_verdict") == verdict).sum().alias(f"distinct_{key}")
                for verdict, key in BUCKET_KEYS.items()
            ],
        )
        .sort(["unique_real", "distinct_real", "reviewer"], descending=[True, True, False])
    )
    by_review = [
        {
            "reviewer": row["reviewer"],
            "distinct_real": int(row["distinct_real"]),
            "unique_real": int(row["unique_real"]),
            "shared_real": int(row["shared_real"]),
            "distinct_buckets": {
                key: int(row[f"distinct_{key}"]) for key in BUCKET_KEYS.values()
            },
            "unique_buckets": {key: int(row[f"unique_{key}"]) for key in BUCKET_KEYS.values()},
        }
        for row in by_rev_df.iter_rows(named=True)
    ]

    return {
        "files": file_count,
        "rows": ordered.height,
        "groups": groups_df.height,
        "distinct_historical_real_findings": real_groups.height,
        "historical_post_pr_only": post_real_groups.height,
        "historical_buckets": hist_buckets,
        "historical_post_pr_buckets": hist_post_buckets,
        "agent_assessed_real_groups": real_groups.height - real_owner_confirmed,
        "owner_confirmed_real_groups": real_owner_confirmed,
        "shared_real_groups": int(real_groups.filter(pl.col("reviewer_count") > 1).height),
        "conflicting_groups": conflicting,
        "disputed_owner_groups": disputed_owner,
        "distinct_confirmed_defects": confirmed_total,
        "confirmed_post_pr_only": confirmed_post_total,
        "confirmed_buckets": confirmed_buckets,
        "confirmed_post_pr_buckets": confirmed_post_buckets,
        "raw_real_rows": {"total": raw_real.height, "agent": raw_agent, "owner": raw_owner},
        "by_review": by_review,
    }


def _milestone_findings(
    ms_df: pl.DataFrame, pr_files: dict[int, str], findings_df: pl.DataFrame
) -> dict[str, Any]:
    pr_numbers = ms_df["pull_request"].to_list()
    observed_prs = sorted(pr for pr in pr_numbers if pr in pr_files)
    owed_prs = sorted(
        row["pull_request"]
        for row in ms_df.iter_rows(named=True)
        if row["pull_request"] >= FIRST_RECORDED_PR and not row["bot"] and not row["archive_only"]
    )
    owed_set = set(owed_prs)
    extra_exempt = sorted(pr for pr in observed_prs if pr not in owed_set)
    missing_prs = [pr for pr in owed_prs if pr not in pr_files]
    owed_observed = len(owed_prs) - len(missing_prs)
    if not observed_prs:
        return {
            "coverage": "unavailable",
            "observed_files": 0,
            "extra_exempt_observed_prs": extra_exempt,
            "missing_record_prs": missing_prs,
            "empty_record_prs": [],
            "completeness": _rate(
                owed_observed if owed_prs else None, len(owed_prs) if owed_prs else None
            ),
            "rows": None,
            "groups": None,
            "distinct_historical_real_findings": None,
            "historical_buckets": None,
            "shared_real_groups": None,
            "conflicting_groups": [],
            "disputed_owner_groups": [],
            "distinct_confirmed_defects": None,
            "confirmed_buckets": None,
            "raw_real_rows": None,
            "by_review": [],
        }

    sub = findings_df.filter(pl.col("pull_request").is_in(observed_prs))
    non_empty_prs = set(sub["pull_request"].unique().to_list()) if not sub.is_empty() else set()
    empty_prs = sorted(pr for pr in observed_prs if pr not in non_empty_prs)
    summary = _summarize_findings_subset(sub, file_count=len(observed_prs))
    return {
        "coverage": "partial" if missing_prs else "complete",
        "observed_files": len(observed_prs),
        "extra_exempt_observed_prs": extra_exempt,
        "missing_record_prs": missing_prs,
        "empty_record_prs": empty_prs,
        "completeness": _rate(owed_observed, len(owed_prs)) if owed_prs else _rate(None, None),
        "rows": summary["rows"],
        "groups": summary["groups"],
        "distinct_historical_real_findings": summary["distinct_historical_real_findings"],
        "historical_buckets": summary["historical_buckets"],
        "shared_real_groups": summary["shared_real_groups"],
        "conflicting_groups": summary["conflicting_groups"],
        "disputed_owner_groups": summary["disputed_owner_groups"],
        "distinct_confirmed_defects": summary["distinct_confirmed_defects"],
        "confirmed_buckets": summary["confirmed_buckets"],
        "raw_real_rows": summary["raw_real_rows"],
        "by_review": summary["by_review"],
        "_detail": summary,
    }


def _matches(pattern: re.Pattern[str]):
    return lambda v: type(v) is str and pattern.fullmatch(v) is not None


def _is_utc_any(value: Any) -> bool:
    if type(value) is not str or not UTC_ANY_RE.fullmatch(value):
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


_is_uuid4 = _matches(UUID4_RE)
ATTEMPT_FIELDS: dict[str, Any] = {
    "event_id": _is_uuid4,
    "assignment_id": _is_uuid4,
    "attempt_id": _is_uuid4,
    "pull_request": _is_pos_int,
    "head_sha": lambda v: v is None or _matches(SHA40_RE)(v),
    "reviewer": lambda v: v is None or (type(v) is str and v in AGENTS),
    "primary_author": lambda v: v is None or (type(v) is str and v in (*AGENTS, "human")),
    "attempt_number": lambda v: v is None or _is_pos_int(v),
    "retry_of": lambda v: v is None or _is_uuid4(v),
    "captured_at": _is_utc_any,
    "status": lambda v: type(v) is str and v in ATTEMPT_STATUSES,
}


def _check_attempt_rows(rows: list[dict[str, Any]], rel: str, pr_num: int) -> None:
    events: set[str] = set()
    settled: dict[tuple[str, str, str], Any] = {}
    for line_no, row in enumerate(rows, 1):
        if row["pull_request"] != pr_num:
            raise ReviewReportError(f"{rel}:{line_no}: pull_request does not match filename")
        eid = row["event_id"]
        if eid in events:
            raise ReviewReportError(f"{rel}:{line_no}: repeated event_id")
        events.add(eid)
        provenance = row.get("provenance") if type(row.get("provenance")) is dict else {}
        for key, fields in (
            ("assignment_id", ("pull_request", "head_sha", "reviewer")),
            ("attempt_id", ("assignment_id", "attempt_number", "retry_of")),
        ):
            for field in fields:
                claim = provenance.get(field) if type(provenance.get(field)) is dict else {}
                if field in ("head_sha", "reviewer") and claim.get("assurance") == "disputed":
                    continue
                known = settled.setdefault((key, row[key], field), row[field])
                if known != row[field]:
                    raise ReviewReportError(f"{rel}:{line_no}: conflicting {key}")
        attempt_num, retry_of = row["attempt_number"], row["retry_of"]
        if attempt_num is None:
            if row["status"] != "ambiguous" or retry_of is not None:
                raise ReviewReportError(f"{rel}:{line_no}: invalid attempt_number/retry_of")
        elif (attempt_num > 1) != (retry_of is not None):
            raise ReviewReportError(f"{rel}:{line_no}: invalid attempt_number/retry_of")


def _load_attempt_files(
    root: Path, manifest: dict[str, Any]
) -> tuple[dict[int, str], pl.DataFrame]:
    attempt_files: dict[int, str] = {}
    event_rows: list[dict[str, Any]] = []
    for entry in sorted(manifest["files"], key=lambda item: item["path"]):
        rel = entry["path"]
        posix = PurePosixPath(rel)
        if posix.parent.as_posix() not in RECORD_DIRS.values():
            continue
        name = posix.name
        if not (name.startswith("pr-") and name.endswith(".attempts.jsonl")):
            continue
        pr_str = name[3 : -len(".attempts.jsonl")]
        if not pr_str.isdigit():
            raise ReviewReportError(f"{rel}: unrecognized attempts filename")
        pr_num = int(pr_str)
        if pr_num in attempt_files:
            raise ReviewReportError(f"{rel}: duplicate attempts file for PR {pr_num}")
        attempt_files[pr_num] = rel
        rows = _read_jsonl(root, rel, ATTEMPT_FIELDS)
        _check_attempt_rows(rows, rel, pr_num)
        for row_index, row in enumerate(rows):
            event_rows.append(
                {
                    "pull_request": pr_num,
                    "source_file": rel,
                    "row_index": row_index,
                    "assignment_id": row["assignment_id"],
                    "attempt_id": row["attempt_id"],
                    "attempt_number": row["attempt_number"],
                    "retry_of": row["retry_of"],
                    "head_sha": row["head_sha"],
                    "reviewer": row["reviewer"],
                    "primary_author": row["primary_author"],
                    "captured_at": row["captured_at"],
                    "status": row["status"],
                    "status_rank": 0 if row["status"] == "pending" else 1,
                }
            )
    schema = {
        "pull_request": pl.Int64,
        "source_file": pl.String,
        "row_index": pl.Int64,
        "assignment_id": pl.String,
        "attempt_id": pl.String,
        "attempt_number": pl.Int64,
        "retry_of": pl.String,
        "head_sha": pl.String,
        "reviewer": pl.String,
        "primary_author": pl.String,
        "captured_at": pl.String,
        "status": pl.String,
        "status_rank": pl.Int64,
    }
    return attempt_files, pl.DataFrame(event_rows, schema=schema)


def _reduce_attempts_df(events_df: pl.DataFrame) -> pl.DataFrame:
    """Collapse attempt events to one row per distinct attempt_id with PR final head."""
    schema = {
        "pull_request": pl.Int64,
        "source_file": pl.String,
        "attempt_id": pl.String,
        "assignment_id": pl.String,
        "reviewer": pl.String,
        "head_sha": pl.String,
        "retry_of": pl.String,
        "final_status": pl.String,
        "final_head_sha": pl.String,
        "is_retry": pl.Boolean,
        "on_final_head": pl.Boolean,
        "stale_kind": pl.String,
    }
    if events_df.is_empty():
        return pl.DataFrame([], schema=schema)

    ordered = events_df.sort(["pull_request", "captured_at", "status_rank", "row_index"])
    final_heads = ordered.group_by("pull_request", maintain_order=True).agg(
        pl.col("head_sha").last().alias("final_head_sha")
    )
    reduced = (
        ordered.group_by("attempt_id", maintain_order=True)
        .agg(
            pl.col("pull_request").last(),
            pl.col("source_file").last(),
            pl.col("assignment_id").last(),
            pl.col("reviewer").last(),
            pl.col("head_sha").last(),
            pl.col("retry_of").last(),
            pl.col("status").last().alias("final_status"),
        )
        .join(final_heads, on="pull_request", how="left")
        .with_columns(
            pl.col("retry_of").is_not_null().alias("is_retry"),
            (pl.col("head_sha") == pl.col("final_head_sha")).alias("on_final_head"),
        )
        .with_columns(
            pl.when(pl.col("final_status") == "superseded")
            .then(pl.lit("superseded"))
            .when(
                (pl.col("final_status") == "completed")
                & pl.col("head_sha").is_not_null()
                & pl.col("final_head_sha").is_not_null()
                & (~pl.col("on_final_head"))
            )
            .then(pl.lit("invalidated_after_completion"))
            .otherwise(pl.lit(None, dtype=pl.String))
            .alias("stale_kind")
        )
        .sort(["pull_request", "attempt_id"])
    )
    return reduced.select(list(schema.keys()))


def _summarize_attempt_counts(attempts_df: pl.DataFrame) -> dict[str, Any]:
    started = attempts_df.height
    retries = int(attempts_df.filter(pl.col("is_retry")).height)
    completed = int(attempts_df.filter(pl.col("final_status") == "completed").height)
    completed_final = int(
        attempts_df.filter((pl.col("final_status") == "completed") & pl.col("on_final_head")).height
    )
    timed_out = int(attempts_df.filter(pl.col("final_status") == "timed_out").height)
    superseded = int(attempts_df.filter(pl.col("stale_kind") == "superseded").height)
    invalidated = int(
        attempts_df.filter(pl.col("stale_kind") == "invalidated_after_completion").height
    )
    made_stale = superseded + invalidated
    assignments_total = int(attempts_df["assignment_id"].n_unique()) if started else 0
    assignments_final = (
        int(attempts_df.filter(pl.col("on_final_head"))["assignment_id"].n_unique())
        if started
        else 0
    )
    other = {
        status: int(attempts_df.filter(pl.col("final_status") == status).height)
        for status in OTHER_STATUSES
    }
    return {
        "started": started,
        "retries": retries,
        "completed": completed,
        "completed_on_final_head": completed_final,
        "timed_out": timed_out,
        "made_stale": made_stale,
        "made_stale_superseded": superseded,
        "made_stale_invalidated_after_completion": invalidated,
        "assignments_total": assignments_total,
        "assignments_final_head": assignments_final,
        "other_statuses": other,
        "final_head_completion_rate": _rate(completed_final, assignments_final),
        "attempt_completion_rate": _rate(completed, started),
        "timeout_rate": _rate(timed_out, started),
        "stale_rate": _rate(made_stale, started),
    }


def _summarize_attempts(attempts_df: pl.DataFrame) -> dict[str, Any]:
    totals = _summarize_attempt_counts(attempts_df)
    by_reviewer: list[dict[str, Any]] = []
    if not attempts_df.is_empty():
        reviewers = sorted(
            {rev for rev in attempts_df["reviewer"].to_list() if rev is not None}
        )
        for rev in reviewers:
            sub = attempts_df.filter(pl.col("reviewer") == rev)
            by_reviewer.append({"reviewer": rev, **_summarize_attempt_counts(sub)})
    return {**totals, "by_reviewer": by_reviewer}


def _milestone_attempts(
    ms_df: pl.DataFrame, attempt_files: dict[int, str], attempts_df: pl.DataFrame
) -> dict[str, Any]:
    pr_numbers = ms_df["pull_request"].to_list()
    observed_prs = sorted(pr for pr in pr_numbers if pr in attempt_files)
    owed_prs = sorted(
        row["pull_request"]
        for row in ms_df.iter_rows(named=True)
        if row["pull_request"] > BOOTSTRAP_PR
        and not row["bot"]
        and not row["docs_only"]
        and not row["archive_only"]
    )
    owed_set = set(owed_prs)
    extra_exempt = sorted(pr for pr in observed_prs if pr not in owed_set)
    missing_prs = [pr for pr in owed_prs if pr not in attempt_files]
    owed_observed = len(owed_prs) - len(missing_prs)
    if not observed_prs:
        return {
            "coverage": "unavailable",
            "observed_files": 0,
            "extra_exempt_observed_prs": extra_exempt,
            "missing_record_prs": missing_prs,
            "empty_record_prs": [],
            "completeness": _rate(
                owed_observed if owed_prs else None, len(owed_prs) if owed_prs else None
            ),
            "started": None,
            "retries": None,
            "completed": None,
            "completed_on_final_head": None,
            "timed_out": None,
            "made_stale": None,
            "made_stale_superseded": None,
            "made_stale_invalidated_after_completion": None,
            "assignments_total": None,
            "assignments_final_head": None,
            "other_statuses": None,
            "final_head_completion_rate": _rate(None, None),
            "attempt_completion_rate": _rate(None, None),
            "timeout_rate": _rate(None, None),
            "stale_rate": _rate(None, None),
            "by_reviewer": [],
        }

    sub = attempts_df.filter(pl.col("pull_request").is_in(observed_prs))
    non_empty_prs = set(sub["pull_request"].unique().to_list()) if not sub.is_empty() else set()
    empty_prs = sorted(pr for pr in observed_prs if pr not in non_empty_prs)
    summary = _summarize_attempts(sub)
    return {
        "coverage": "partial" if missing_prs else "complete",
        "observed_files": len(observed_prs),
        "extra_exempt_observed_prs": extra_exempt,
        "missing_record_prs": missing_prs,
        "empty_record_prs": empty_prs,
        "completeness": _rate(owed_observed, len(owed_prs)) if owed_prs else _rate(None, None),
        **summary,
    }


def _defect_denominators(findings_block: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    detail = findings_block.pop("_detail", None)
    if detail is None:
        return (
            {
                "all_stages": None,
                "post_pr_only": None,
                "buckets": None,
                "post_pr_buckets": None,
            },
            {
                "all_stages": None,
                "post_pr_only": None,
                "owner_confirmed_groups": None,
                "agent_assessed_groups": None,
                "conflicting_groups": [],
                "buckets": None,
                "post_pr_buckets": None,
            },
        )
    confirmed = {
        "all_stages": detail["distinct_confirmed_defects"],
        "post_pr_only": detail["confirmed_post_pr_only"],
        "buckets": detail["confirmed_buckets"],
        "post_pr_buckets": detail["confirmed_post_pr_buckets"],
    }
    historical = {
        "all_stages": detail["distinct_historical_real_findings"],
        "post_pr_only": detail["historical_post_pr_only"],
        "owner_confirmed_groups": detail["owner_confirmed_real_groups"],
        "agent_assessed_groups": detail["agent_assessed_real_groups"],
        "conflicting_groups": detail["conflicting_groups"],
        "buckets": detail["historical_buckets"],
        "post_pr_buckets": detail["historical_post_pr_buckets"],
    }
    return confirmed, historical


def _build_policy_or_cohort_entry(
    frame: pl.DataFrame,
    pr_files: dict[int, str],
    findings_df: pl.DataFrame,
    attempt_files: dict[int, str],
    attempts_df: pl.DataFrame,
) -> dict[str, Any]:
    findings_block = _milestone_findings(frame, pr_files, findings_df)
    confirmed, historical = _defect_denominators(findings_block)
    attempts_block = _milestone_attempts(frame, attempt_files, attempts_df)
    return {
        "merged_prs": frame.height,
        "pull_requests": sorted(frame["pull_request"].to_list()),
        "shared_defects_counted_once": True,
        "distinct_confirmed_defects": confirmed,
        "distinct_historical_real_findings": historical,
        "delivery_time": _delivery_block(frame),
        "findings": findings_block,
        "attempts": attempts_block,
    }


def _m4_reference_cohorts(pulls_df: pl.DataFrame, findings_df: pl.DataFrame) -> dict[str, Any]:
    pub17 = pulls_df.filter(
        pl.col("pull_request").is_in(list(M4_CODE_PRS)) & pl.col("m4_code")
    ).sort("elapsed_seconds", "pull_request")
    std18 = pulls_df.filter(
        pl.col("pull_request").is_in(list(M4_STANDARDIZED_PRS)) & pl.col("m4_code")
    ).sort("elapsed_seconds", "pull_request")
    pub_stats = _delivery_quantiles(pub17, excluded_count=0, exclusions={})
    std_stats = _delivery_quantiles(std18, excluded_count=0, exclusions={})
    pub17_findings = _summarize_findings_subset(
        findings_df.filter(pl.col("pull_request").is_in(pub17["pull_request"].to_list())),
        file_count=pub17.height,
    )
    coderabbit_pub17 = next(
        (
            row["unique_buckets"]["real_code_bug"]
            for row in pub17_findings["by_review"]
            if row["reviewer"] == "coderabbit"
        ),
        0,
    )
    retro_df = findings_df.filter(pl.col("pull_request").is_in(list(M4_LEDGERS)))
    retro_summary = _summarize_findings_subset(retro_df, file_count=len(M4_LEDGERS))
    return {
        "published_17_code_prs": {
            "definition": "M4 code PRs in #147-#181 excluding bots, docs/, .agents/, .coderabbit.yaml",
            "count": pub_stats["population"],
            "pull_requests": pub17["pull_request"].to_list(),
            "median_seconds": pub_stats["median_seconds"],
            "median_minutes": pub_stats["median_minutes"],
            "p90_seconds": pub_stats["p90_seconds"],
            "p90_minutes": pub_stats["p90_minutes"],
            "published_median_minutes": 100,
            "coderabbit_exclusive_bugs": coderabbit_pub17,
        },
        "standardized_18_code_prs": {
            "definition": "M4 code PRs in #141-#196 excluding bots, docs/, .agents/, .coderabbit.yaml",
            "count": std_stats["population"],
            "pull_requests": std18["pull_request"].to_list(),
            "median_seconds": std_stats["median_seconds"],
            "median_minutes": std_stats["median_minutes"],
            "p90_seconds": std_stats["p90_seconds"],
            "p90_minutes": std_stats["p90_minutes"],
        },
        "retro_27_ledgers": {
            "definition": "The 27 finding files pr-141.jsonl through pr-196.jsonl counted by the M4 retro",
            "pull_requests": list(M4_LEDGERS),
            **retro_summary,
        },
    }


def build_report(root: Path) -> dict[str, Any]:
    """Validate #256's frozen evidence under root and compute the M6 report with Polars."""
    manifest, manifest_sha = _load_manifest(root)
    _verify_manifest_files(root, manifest)
    pulls_df, excluded_not_merged, unresolved = _load_pulls_df(root, manifest)
    pr_files, findings_df, closing_reviews = _load_review_files(root, manifest)
    attempt_files, events_df = _load_attempt_files(root, manifest)
    attempts_df = _reduce_attempts_df(events_df)

    milestones_out: list[dict[str, Any]] = []
    for window in manifest["milestones"]:
        ms = window["milestone"]
        ms_df = pulls_df.filter(pl.col("milestone") == ms)
        findings_block = _milestone_findings(ms_df, pr_files, findings_df)
        findings_block.pop("_detail", None)
        milestones_out.append(
            {
                "milestone": ms,
                "closed_at": window["closed_at"],
                "population": {
                    "merged_prs": ms_df.height,
                    "carried_over": int(ms_df.filter(pl.col("carried_over")).height),
                    "bot": int(ms_df.filter(pl.col("bot")).height),
                    "docs_only": int(ms_df.filter(pl.col("docs_only")).height),
                    "archive_only": int(ms_df.filter(pl.col("archive_only")).height),
                    "code_prs_m4_rule": int(ms_df.filter(pl.col("m4_code")).height),
                },
                "delivery_time": _delivery_block(ms_df),
                "findings": findings_block,
                "attempts": _milestone_attempts(ms_df, attempt_files, attempts_df),
            }
        )

    policies_out: list[dict[str, Any]] = []
    for policy_id, description in POLICY_DEFS:
        pol_df = pulls_df.filter(pl.col("policy_id") == policy_id)
        policies_out.append(
            {
                "policy_id": policy_id,
                "description": description,
                **_build_policy_or_cohort_entry(
                    pol_df, pr_files, findings_df, attempt_files, attempts_df
                ),
            }
        )
    if not pulls_df.filter(pl.col("policy_id") == "m6_one_reviewer").is_empty():
        pol_df = pulls_df.filter(pl.col("policy_id") == "m6_one_reviewer")
        policies_out.append(
            {
                "policy_id": "m6_one_reviewer",
                "description": "M6+ PRs under ADR-0007 one-reviewer policy",
                **_build_policy_or_cohort_entry(
                    pol_df, pr_files, findings_df, attempt_files, attempts_df
                ),
            }
        )

    sample_prs, later_prs = _select_production_sample(pulls_df)
    m5_two_prs = set(
        pulls_df.filter(pl.col("policy_id") == "m5_two_reviewers")["pull_request"].to_list()
    )
    sample_set, later_set = set(sample_prs), set(later_prs)
    other_reviewed = sorted(
        pr for pr in attempt_files if pr in m5_two_prs and pr not in sample_set and pr not in later_set
    )
    cohorts_out: list[dict[str, Any]] = []
    for cohort_id, description, pr_list in (
        ("m5_production_sample", "#241 first five eligible merges in merge order", sample_prs),
        ("m5_later_eligible", "#241 eligible merges after the first five", later_prs),
        ("m5_other_reviewed", "Non-sample M5 two-reviewer PRs with attempt records", other_reviewed),
    ):
        cohort_df = pulls_df.filter(pl.col("pull_request").is_in(pr_list))
        entry = _build_policy_or_cohort_entry(
            cohort_df, pr_files, findings_df, attempt_files, attempts_df
        )
        entry["pull_requests"] = pr_list
        cohorts_out.append(
            {"cohort_id": cohort_id, "policy_id": "m5_two_reviewers", "description": description, **entry}
        )

    github = manifest["github"]
    return {
        "schema_version": SCHEMA_VERSION,
        "calculation_version": CALCULATION_VERSION,
        "quantile_method": QUANTILE_METHOD,
        "tolerances": dict(TOLERANCES),
        "manifest": {
            "version": manifest["version"],
            "file_count": len(manifest["files"]),
            "last_pull_request": github["last_pull_request"],
            "main_at": github["main_at"],
            "extracted_from": github.get("extracted_from"),
            "extracted_to": github.get("extracted_to"),
            "api_version": github.get("api_version"),
            "sha256": manifest_sha,
        },
        "population": {
            "merged_to_main": pulls_df.height,
            "unresolved_milestones": unresolved,
            "excluded_not_merged_to_main": excluded_not_merged,
        },
        "milestones": milestones_out,
        "policies": policies_out,
        "cohorts": cohorts_out,
        "pending_cohorts": [dict(item) for item in PENDING_COHORTS],
        "milestone_closing_reviews": closing_reviews,
        "m4_reference_cohorts": _m4_reference_cohorts(pulls_df, findings_df),
        "trace": _build_trace(pulls_df, findings_df, attempts_df),
    }


def _build_trace(
    pulls_df: pl.DataFrame, findings_df: pl.DataFrame, attempts_df: pl.DataFrame
) -> dict[str, Any]:
    stale_df = attempts_df.filter(pl.col("stale_kind").is_not_null()).sort(
        ["pull_request", "reviewer", "attempt_id"]
    )
    stale_items = [
        {
            "pull_request": int(row["pull_request"]),
            "source_file": row["source_file"],
            "attempt_id": row["attempt_id"],
            "reviewer": row["reviewer"],
            "head_sha": row["head_sha"],
            "final_head_sha": row["final_head_sha"],
            "stale_kind": row["stale_kind"],
        }
        for row in stale_df.iter_rows(named=True)
    ]

    confirmed_items: list[dict[str, Any]] = []
    if not findings_df.is_empty():
        ordered = findings_df.sort("pull_request", "row_index")
        groups = ordered.group_by(["pull_request", "group_id"], maintain_order=True).agg(
            pl.col("source_file").first(),
            pl.col("id").alias("contributing_rows"),
            pl.col("reviewer").unique().sort().alias("reviewers"),
            pl.col("id").filter(pl.col("verdict_by") == "owner").alias("owner_rows"),
            pl.col("verdict")
            .filter(pl.col("verdict_by") == "owner")
            .unique()
            .alias("owner_verdicts"),
        )
        for row in groups.iter_rows(named=True):
            verdicts = row["owner_verdicts"]
            if len(verdicts) == 1 and verdicts[0] in REAL_VERDICTS:
                confirmed_items.append(
                    {
                        "pull_request": int(row["pull_request"]),
                        "group_id": row["group_id"],
                        "source_file": row["source_file"],
                        "verdict": verdicts[0],
                        "owner_rows": sorted(row["owner_rows"]),
                        "reviewers": list(row["reviewers"]),
                        "contributing_rows": list(row["contributing_rows"]),
                    }
                )

    pub17 = pulls_df.filter(
        pl.col("pull_request").is_in(list(M4_CODE_PRS)) & pl.col("m4_code")
    ).sort("elapsed_seconds", "pull_request")
    sorted_prs = [
        {"pull_request": int(row["pull_request"]), "elapsed_seconds": float(row["elapsed_seconds"])}
        for row in pub17.iter_rows(named=True)
    ]
    med_s = (
        float(pub17.select(pl.col("elapsed_seconds").quantile(0.5, interpolation=QUANTILE_METHOD)).item())
        if pub17.height
        else None
    )
    mid_pr = sorted_prs[len(sorted_prs) // 2]["pull_request"] if len(sorted_prs) % 2 == 1 else None
    return {
        "m5_attempts_made_stale": {"count": len(stale_items), "items": stale_items},
        "m4_owner_confirmed_defects": {"count": len(confirmed_items), "items": confirmed_items},
        "m4_published_17_code_median": {
            "count": len(sorted_prs),
            "median_seconds": med_s,
            "median_pr": mid_pr,
            "source_file": PULLS_PATH,
            "sorted_prs": sorted_prs,
        },
    }


def _fmt_num(value: float | None, digits: int | None = None) -> str:
    if value is None:
        return "null"
    if digits is None:
        return str(value)
    return f"{value:.{digits}f}"


def _fmt_rate(rate_obj: dict[str, Any]) -> str:
    num = rate_obj["numerator"]
    den = rate_obj["denominator"]
    rate = rate_obj["rate"]
    if num is None or den is None:
        return "null"
    if rate is None:
        return f"{num}/{den} (null)"
    return f"{num}/{den} ({rate:.4f})"


def _fmt_prs(prs: list[int]) -> str:
    return ",".join(str(pr) for pr in prs) if prs else "none"


def render_markdown(report: dict[str, Any]) -> str:
    """Render the single Polars report object deterministically as Markdown."""
    manifest = report["manifest"]
    pop = report["population"]
    lines: list[str] = [
        "# M6 Review & Delivery Report",
        "",
        "Generated from one Polars calculation (`analytics.review_report`) over the frozen M1–M5 evidence (#256).",
        "",
        "## Metadata",
        "",
        "| Field | Value |",
        "| --- | --- |",
        f"| schema_version | {report['schema_version']} |",
        f"| calculation_version | {report['calculation_version']} |",
        f"| quantile_method | {report['quantile_method']} |",
        f"| manifest_version | {manifest['version']} |",
        f"| manifest_file_count | {manifest['file_count']} |",
        f"| manifest_last_pull_request | {manifest['last_pull_request']} |",
        f"| manifest_main_at | {manifest['main_at']} |",
        f"| merged_to_main | {pop['merged_to_main']} |",
        f"| unresolved_milestones | {pop['unresolved_milestones']} |",
        f"| excluded_not_merged_to_main | {_fmt_prs(pop['excluded_not_merged_to_main'])} |",
        "",
        "## Milestones",
        "",
        (
            "| Milestone | Merged | Carried over | Median (s) | Median (min) | P90 (s) | P90 (min) | "
            "Finding completeness | Historical real | Confirmed | Missing findings | Empty findings | "
            "Attempt completeness | Started | Completed (final) | Timed out | Made stale |"
        ),
        (
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | --- | --- | "
            "--- | ---: | ---: | ---: | ---: |"
        ),
    ]
    for row in report["milestones"]:
        all_m = row["delivery_time"]["all_merged"]
        f_blk = row["findings"]
        a_blk = row["attempts"]
        lines.append(
            f"| M{row['milestone']} | {row['population']['merged_prs']} "
            f"| {row['population']['carried_over']} "
            f"| {_fmt_num(all_m['median_seconds'], 1)} | {_fmt_num(all_m['median_minutes'], 2)} "
            f"| {_fmt_num(all_m['p90_seconds'], 1)} | {_fmt_num(all_m['p90_minutes'], 2)} "
            f"| {_fmt_rate(f_blk['completeness'])} "
            f"| {_fmt_num(f_blk['distinct_historical_real_findings'])} "
            f"| {_fmt_num(f_blk['distinct_confirmed_defects'])} "
            f"| {_fmt_prs(f_blk['missing_record_prs'])} | {_fmt_prs(f_blk['empty_record_prs'])} "
            f"| {_fmt_rate(a_blk['completeness'])} "
            f"| {_fmt_num(a_blk['started'])} | {_fmt_num(a_blk['completed_on_final_head'])} "
            f"| {_fmt_num(a_blk['timed_out'])} | {_fmt_num(a_blk['made_stale'])} |"
        )

    m4_ref = report["m4_reference_cohorts"]
    pub17 = m4_ref["published_17_code_prs"]
    std18 = m4_ref["standardized_18_code_prs"]
    retro = m4_ref["retro_27_ledgers"]
    lines += [
        "",
        "## M4 Reference Cohorts",
        "",
        "| Cohort | Count | Median (s) | Median (min) | Published (min) | CodeRabbit exclusive bugs |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
        (
            f"| published_17_code_prs | {pub17['count']} | {_fmt_num(pub17['median_seconds'], 1)} "
            f"| {_fmt_num(pub17['median_minutes'], 2)} | {pub17['published_median_minutes']} "
            f"| {pub17['coderabbit_exclusive_bugs']} |"
        ),
        (
            f"| standardized_18_code_prs | {std18['count']} | {_fmt_num(std18['median_seconds'], 1)} "
            f"| {_fmt_num(std18['median_minutes'], 2)} | null | null |"
        ),
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| retro_files | {retro['files']} |",
        f"| retro_rows | {retro['rows']} |",
        f"| retro_groups | {retro['groups']} |",
        f"| retro_distinct_real | {retro['distinct_historical_real_findings']} |",
        f"| retro_real_code_bugs | {retro['historical_buckets']['real_code_bug']} |",
        f"| retro_real_doc_errors | {retro['historical_buckets']['real_doc_error']} |",
        f"| retro_real_test_gaps | {retro['historical_buckets']['real_test_gap']} |",
        f"| retro_shared_real | {retro['shared_real_groups']} |",
        f"| retro_conflicts | {len(retro['conflicting_groups'])} |",
        f"| retro_confirmed_defects | {retro['distinct_confirmed_defects']} |",
        f"| retro_raw_real_total | {retro['raw_real_rows']['total']} |",
        f"| retro_raw_real_agent | {retro['raw_real_rows']['agent']} |",
        f"| retro_raw_real_owner | {retro['raw_real_rows']['owner']} |",
        "",
        "## Findings per Review",
        "",
        "| Scope | Reviewer | Distinct real | Unique real | Shared real | Unique code | Unique doc | Unique test |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for scope, rows in (
        ("M4_retro_27", retro["by_review"]),
        *[
            (f"M{ms['milestone']}", ms["findings"]["by_review"])
            for ms in report["milestones"]
            if ms["findings"]["by_review"]
        ],
    ):
        for rev in rows:
            ub = rev["unique_buckets"]
            lines.append(
                f"| {scope} | {rev['reviewer']} | {rev['distinct_real']} | {rev['unique_real']} "
                f"| {rev['shared_real']} | {ub['real_code_bug']} | {ub['real_doc_error']} "
                f"| {ub['real_test_gap']} |"
            )

    lines += [
        "",
        "## Policies (never pooled)",
        "",
        (
            "| Policy | Merged | Confirmed (all) | Confirmed (post-pr) | Historical (all) | "
            "Historical (post-pr) | Agent groups | Owner groups | Finding completeness | Attempt completeness |"
        ),
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |",
    ]
    for pol in report["policies"]:
        conf = pol["distinct_confirmed_defects"]
        hist = pol["distinct_historical_real_findings"]
        lines.append(
            f"| {pol['policy_id']} | {pol['merged_prs']} "
            f"| {_fmt_num(conf['all_stages'])} | {_fmt_num(conf['post_pr_only'])} "
            f"| {_fmt_num(hist['all_stages'])} | {_fmt_num(hist['post_pr_only'])} "
            f"| {_fmt_num(hist['agent_assessed_groups'])} "
            f"| {_fmt_num(hist['owner_confirmed_groups'])} "
            f"| {_fmt_rate(pol['findings']['completeness'])} "
            f"| {_fmt_rate(pol['attempts']['completeness'])} |"
        )

    lines += [
        "",
        "## M5 Cohorts (#241)",
        "",
        (
            "| Cohort | Policy | PRs | Confirmed (all) | Historical (all) | Finding completeness | "
            "Started | Completed (final) | Timed out | Made stale |"
        ),
        "| --- | --- | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |",
    ]
    for cohort in report["cohorts"]:
        att = cohort["attempts"]
        lines.append(
            f"| {cohort['cohort_id']} | {cohort['policy_id']} "
            f"| {_fmt_prs(cohort['pull_requests'])} "
            f"| {_fmt_num(cohort['distinct_confirmed_defects']['all_stages'])} "
            f"| {_fmt_num(cohort['distinct_historical_real_findings']['all_stages'])} "
            f"| {_fmt_rate(cohort['findings']['completeness'])} "
            f"| {_fmt_num(att['started'])} | {_fmt_num(att['completed_on_final_head'])} "
            f"| {_fmt_num(att['timed_out'])} | {_fmt_num(att['made_stale'])} |"
        )

    m5 = next((row for row in report["milestones"] if row["milestone"] == 5), None)
    lines += [
        "",
        "## M5 Attempts by Reviewer",
        "",
        "| Reviewer | Started | Retries | Completed | Completed (final) | Timed out | Made stale | Superseded |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for rev in (m5["attempts"]["by_reviewer"] if m5 else []):
        lines.append(
            f"| {rev['reviewer']} | {rev['started']} | {rev['retries']} | {rev['completed']} "
            f"| {rev['completed_on_final_head']} | {rev['timed_out']} | {rev['made_stale']} "
            f"| {rev['made_stale_superseded']} |"
        )

    lines += [
        "",
        "## Pending Cohorts",
        "",
        "| Cohort | Status | Coverage | Confirmed defects |",
        "| --- | --- | --- | --- |",
    ]
    for item in report["pending_cohorts"]:
        lines.append(
            f"| {item['cohort_id']} | {item['status']} | {item['coverage']} "
            f"| {_fmt_num(item['distinct_confirmed_defects'])} |"
        )

    trace = report["trace"]
    med_trace = trace["m4_published_17_code_median"]
    conf_trace = trace["m4_owner_confirmed_defects"]
    stale_trace = trace["m5_attempts_made_stale"]
    lines += [
        "",
        "## Worked Trace",
        "",
        (
            f"- m4_published_17_code_median: count={med_trace['count']}, "
            f"median_seconds={_fmt_num(med_trace['median_seconds'], 1)}, "
            f"median_pr={_fmt_num(med_trace['median_pr'])}, source={med_trace['source_file']}"
        ),
        f"- m4_owner_confirmed_defects: count={conf_trace['count']}",
        f"- m5_attempts_made_stale: count={stale_trace['count']}",
        "",
        "| PR | Reviewer | Attempt ID | Stale kind | Source |",
        "| ---: | --- | --- | --- | --- |",
    ]
    for item in stale_trace["items"]:
        lines.append(
            f"| {item['pull_request']} | {item['reviewer']} | {item['attempt_id']} "
            f"| {item['stale_kind']} | {item['source_file']} |"
        )

    return "\n".join(lines) + "\n"


def _parse_md_sections(md_text: str) -> dict[str, list[list[str]]]:
    """Parse Markdown `## Heading` sections into lists of pipe-delimited table data rows."""
    sections: dict[str, list[list[str]]] = {}
    current: str | None = None
    for raw_line in md_text.splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            current = line[3:].strip()
            sections.setdefault(current, [])
            continue
        if current is None or not line.startswith("|") or not line.endswith("|"):
            continue
        cells = [cell.strip() for cell in line[1:-1].split("|")]
        if all(set(cell) <= {"-", ":", " "} and cell for cell in cells):
            continue
        sections[current].append(cells)
    return sections


def _check_int_cell(
    mismatches: list[str], label: str, expected: int | None, actual: str
) -> None:
    if expected is None:
        if actual != "null":
            mismatches.append(f"{label}: json=null md={actual!r}")
        return
    if actual == "null":
        mismatches.append(f"{label}: json={expected} md='null'")
        return
    try:
        parsed = int(actual)
    except ValueError:
        mismatches.append(f"{label}: json={expected} md={actual!r}")
        return
    if parsed != expected:
        mismatches.append(f"{label}: json={expected} md={parsed}")


def _check_float_cell(
    mismatches: list[str], label: str, expected: float | None, actual: str, tol: float
) -> None:
    if expected is None:
        if actual != "null":
            mismatches.append(f"{label}: json=null md={actual!r}")
        return
    if actual == "null":
        mismatches.append(f"{label}: json={expected} md='null'")
        return
    try:
        parsed = float(actual)
    except ValueError:
        mismatches.append(f"{label}: json={expected} md={actual!r}")
        return
    if not math.isfinite(parsed) or abs(parsed - expected) > tol:
        mismatches.append(f"{label}: json={expected} md={parsed} (tol={tol})")


def _check_rate_cell(
    mismatches: list[str], label: str, rate_obj: dict[str, Any], actual: str, tol: float
) -> None:
    num = rate_obj["numerator"]
    den = rate_obj["denominator"]
    rate = rate_obj["rate"]
    if num is None or den is None:
        if actual != "null":
            mismatches.append(f"{label}: json=null md={actual!r}")
        return
    match = re.fullmatch(r"(\d+)/(\d+) \((null|-?[0-9.]+)\)", actual)
    if not match:
        mismatches.append(f"{label}: json={num}/{den} ({rate}) md={actual!r}")
        return
    md_num, md_den, md_rate = int(match.group(1)), int(match.group(2)), match.group(3)
    if (md_num, md_den) != (num, den):
        mismatches.append(f"{label}: json={num}/{den} md={md_num}/{md_den}")
    _check_float_cell(mismatches, f"{label}.rate", rate, md_rate, tol)


def _check_prs_cell(
    mismatches: list[str], label: str, expected: list[int], actual: str
) -> None:
    exp_text = _fmt_prs(expected)
    if actual != exp_text:
        mismatches.append(f"{label}: json={exp_text!r} md={actual!r}")


def _index_table_rows(
    mismatches: list[str],
    label: str,
    rows: list[list[str]],
    expected_len: int,
    key_fn,
    expected_keys: set[Any],
) -> dict[Any, list[str]]:
    indexed: dict[Any, list[str]] = {}
    for row in rows:
        if len(row) != expected_len:
            mismatches.append(f"{label}: malformed row {row!r} (expected {expected_len} columns)")
            continue
        key = key_fn(row)
        if key in indexed:
            mismatches.append(f"{label}: duplicate row key {key!r}")
            continue
        indexed[key] = row
    extra = sorted((key for key in indexed if key not in expected_keys), key=str)
    for key in extra:
        mismatches.append(f"{label}: unexpected extra row {key!r}")
    return indexed


def verify_report_agreement(json_text: str, md_text: str) -> list[str]:
    """Independently parse both JSON and Markdown outputs and return any mismatches."""
    try:
        report = _loads_strict(json_text)
    except (ValueError, RecursionError) as error:
        return [f"invalid report.json: {error}"]
    if type(report) is not dict:
        return ["invalid report.json: not an object"]
    try:
        tol = report["tolerances"]
        tol_s = float(tol["markdown_seconds_abs"])
        tol_m = float(tol["markdown_minutes_abs"])
        tol_r = float(tol["markdown_rate_abs"])
        sections = _parse_md_sections(md_text)
    except (KeyError, TypeError, ValueError) as error:
        return [f"invalid report metadata: {error}"]

    mismatches: list[str] = []

    def check_str(label: str, expected: Any, actual: str) -> None:
        if actual != str(expected):
            mismatches.append(f"{label}: json={expected!r} md={actual!r}")

    def section_data(heading: str) -> list[list[str]]:
        rows = sections.get(heading, [])
        return rows[1:] if len(rows) >= 1 else []

    # Metadata
    manifest = report["manifest"]
    pop = report["population"]
    meta_expected = [
        ("schema_version", report["schema_version"]),
        ("calculation_version", report["calculation_version"]),
        ("quantile_method", report["quantile_method"]),
        ("manifest_version", manifest["version"]),
        ("manifest_file_count", manifest["file_count"]),
        ("manifest_last_pull_request", manifest["last_pull_request"]),
        ("manifest_main_at", manifest["main_at"]),
        ("merged_to_main", pop["merged_to_main"]),
        ("unresolved_milestones", pop["unresolved_milestones"]),
        ("excluded_not_merged_to_main", _fmt_prs(pop["excluded_not_merged_to_main"])),
    ]
    meta = _index_table_rows(
        mismatches,
        "Metadata",
        section_data("Metadata"),
        2,
        lambda r: r[0],
        {key for key, _ in meta_expected},
    )
    for key, expected in meta_expected:
        row = meta.get(key)
        if row is None:
            mismatches.append(f"Metadata.{key}: missing row in markdown")
        else:
            check_str(f"Metadata.{key}", expected, row[1])

    # Milestones
    ms_rows = _index_table_rows(
        mismatches,
        "Milestones",
        section_data("Milestones"),
        17,
        lambda r: r[0],
        {f"M{ms['milestone']}" for ms in report["milestones"]},
    )
    for ms in report["milestones"]:
        key = f"M{ms['milestone']}"
        row = ms_rows.get(key)
        if row is None:
            mismatches.append(f"Milestones.{key}: missing or malformed row in markdown")
            continue
        all_m = ms["delivery_time"]["all_merged"]
        f_blk, a_blk = ms["findings"], ms["attempts"]
        _check_int_cell(mismatches, f"Milestones.{key}.merged", ms["population"]["merged_prs"], row[1])
        _check_int_cell(mismatches, f"Milestones.{key}.carried", ms["population"]["carried_over"], row[2])
        _check_float_cell(mismatches, f"Milestones.{key}.median_s", all_m["median_seconds"], row[3], tol_s)
        _check_float_cell(mismatches, f"Milestones.{key}.median_m", all_m["median_minutes"], row[4], tol_m)
        _check_float_cell(mismatches, f"Milestones.{key}.p90_s", all_m["p90_seconds"], row[5], tol_s)
        _check_float_cell(mismatches, f"Milestones.{key}.p90_m", all_m["p90_minutes"], row[6], tol_m)
        _check_rate_cell(mismatches, f"Milestones.{key}.finding_comp", f_blk["completeness"], row[7], tol_r)
        _check_int_cell(mismatches, f"Milestones.{key}.hist_real", f_blk["distinct_historical_real_findings"], row[8])
        _check_int_cell(mismatches, f"Milestones.{key}.confirmed", f_blk["distinct_confirmed_defects"], row[9])
        _check_prs_cell(mismatches, f"Milestones.{key}.missing_f", f_blk["missing_record_prs"], row[10])
        _check_prs_cell(mismatches, f"Milestones.{key}.empty_f", f_blk["empty_record_prs"], row[11])
        _check_rate_cell(mismatches, f"Milestones.{key}.attempt_comp", a_blk["completeness"], row[12], tol_r)
        _check_int_cell(mismatches, f"Milestones.{key}.started", a_blk["started"], row[13])
        _check_int_cell(mismatches, f"Milestones.{key}.completed_final", a_blk["completed_on_final_head"], row[14])
        _check_int_cell(mismatches, f"Milestones.{key}.timed_out", a_blk["timed_out"], row[15])
        _check_int_cell(mismatches, f"Milestones.{key}.made_stale", a_blk["made_stale"], row[16])

    # M4 Reference Cohorts (two tables under same heading)
    m4_section = sections.get("M4 Reference Cohorts", [])
    m4_ref = report["m4_reference_cohorts"]
    retro = m4_ref["retro_27_ledgers"]
    m4_table1_raw: list[list[str]] = []
    m4_kv_raw: list[list[str]] = []
    for row in m4_section:
        if len(row) == 6:
            if row[0] != "Cohort":
                m4_table1_raw.append(row)
        elif len(row) == 2:
            if row[0] != "Metric":
                m4_kv_raw.append(row)
        else:
            mismatches.append(f"M4: malformed row {row!r}")
    m4_table1 = _index_table_rows(
        mismatches,
        "M4.cohorts",
        m4_table1_raw,
        6,
        lambda r: r[0],
        {"published_17_code_prs", "standardized_18_code_prs"},
    )
    for name, pub_min, cr_bugs in (
        ("published_17_code_prs", m4_ref["published_17_code_prs"]["published_median_minutes"], m4_ref["published_17_code_prs"]["coderabbit_exclusive_bugs"]),
        ("standardized_18_code_prs", None, None),
    ):
        obj = m4_ref[name]
        row = m4_table1.get(name)
        if row is None:
            mismatches.append(f"M4.{name}: missing row in markdown")
        else:
            _check_int_cell(mismatches, f"M4.{name}.count", obj["count"], row[1])
            _check_float_cell(mismatches, f"M4.{name}.median_s", obj["median_seconds"], row[2], tol_s)
            _check_float_cell(mismatches, f"M4.{name}.median_m", obj["median_minutes"], row[3], tol_m)
            _check_int_cell(mismatches, f"M4.{name}.published_m", pub_min, row[4])
            _check_int_cell(mismatches, f"M4.{name}.cr_bugs", cr_bugs, row[5])
    retro_expected = [
        ("retro_files", retro["files"]),
        ("retro_rows", retro["rows"]),
        ("retro_groups", retro["groups"]),
        ("retro_distinct_real", retro["distinct_historical_real_findings"]),
        ("retro_real_code_bugs", retro["historical_buckets"]["real_code_bug"]),
        ("retro_real_doc_errors", retro["historical_buckets"]["real_doc_error"]),
        ("retro_real_test_gaps", retro["historical_buckets"]["real_test_gap"]),
        ("retro_shared_real", retro["shared_real_groups"]),
        ("retro_conflicts", len(retro["conflicting_groups"])),
        ("retro_confirmed_defects", retro["distinct_confirmed_defects"]),
        ("retro_raw_real_total", retro["raw_real_rows"]["total"]),
        ("retro_raw_real_agent", retro["raw_real_rows"]["agent"]),
        ("retro_raw_real_owner", retro["raw_real_rows"]["owner"]),
    ]
    m4_kv = _index_table_rows(
        mismatches,
        "M4.retro",
        m4_kv_raw,
        2,
        lambda r: r[0],
        {key for key, _ in retro_expected},
    )
    for key, expected in retro_expected:
        row = m4_kv.get(key)
        if row is None:
            mismatches.append(f"M4.{key}: missing row in markdown")
        else:
            _check_int_cell(mismatches, f"M4.{key}", expected, row[1])

    # Findings per Review
    expected_fpr: list[tuple[str, dict[str, Any]]] = []
    for scope, rows in (
        ("M4_retro_27", retro["by_review"]),
        *[
            (f"M{ms['milestone']}", ms["findings"]["by_review"])
            for ms in report["milestones"]
            if ms["findings"]["by_review"]
        ],
    ):
        for rev in rows:
            expected_fpr.append((scope, rev))
    fpr_rows = _index_table_rows(
        mismatches,
        "FindingsPerReview",
        section_data("Findings per Review"),
        8,
        lambda r: (r[0], r[1]),
        {(scope, rev["reviewer"]) for scope, rev in expected_fpr},
    )
    for scope, rev in expected_fpr:
        key = (scope, rev["reviewer"])
        row = fpr_rows.get(key)
        if row is None:
            mismatches.append(f"FindingsPerReview.{scope}.{rev['reviewer']}: missing row in markdown")
            continue
        ub = rev["unique_buckets"]
        label = f"FindingsPerReview.{scope}.{rev['reviewer']}"
        _check_int_cell(mismatches, f"{label}.distinct_real", rev["distinct_real"], row[2])
        _check_int_cell(mismatches, f"{label}.unique_real", rev["unique_real"], row[3])
        _check_int_cell(mismatches, f"{label}.shared_real", rev["shared_real"], row[4])
        _check_int_cell(mismatches, f"{label}.unique_code", ub["real_code_bug"], row[5])
        _check_int_cell(mismatches, f"{label}.unique_doc", ub["real_doc_error"], row[6])
        _check_int_cell(mismatches, f"{label}.unique_test", ub["real_test_gap"], row[7])

    # Policies
    pol_rows = _index_table_rows(
        mismatches,
        "Policies",
        section_data("Policies (never pooled)"),
        10,
        lambda r: r[0],
        {pol["policy_id"] for pol in report["policies"]},
    )
    for pol in report["policies"]:
        pid = pol["policy_id"]
        row = pol_rows.get(pid)
        if row is None:
            mismatches.append(f"Policies.{pid}: missing or malformed row in markdown")
            continue
        conf = pol["distinct_confirmed_defects"]
        hist = pol["distinct_historical_real_findings"]
        _check_int_cell(mismatches, f"Policies.{pid}.merged", pol["merged_prs"], row[1])
        _check_int_cell(mismatches, f"Policies.{pid}.conf_all", conf["all_stages"], row[2])
        _check_int_cell(mismatches, f"Policies.{pid}.conf_post", conf["post_pr_only"], row[3])
        _check_int_cell(mismatches, f"Policies.{pid}.hist_all", hist["all_stages"], row[4])
        _check_int_cell(mismatches, f"Policies.{pid}.hist_post", hist["post_pr_only"], row[5])
        _check_int_cell(mismatches, f"Policies.{pid}.agent_groups", hist["agent_assessed_groups"], row[6])
        _check_int_cell(mismatches, f"Policies.{pid}.owner_groups", hist["owner_confirmed_groups"], row[7])
        _check_rate_cell(mismatches, f"Policies.{pid}.finding_comp", pol["findings"]["completeness"], row[8], tol_r)
        _check_rate_cell(mismatches, f"Policies.{pid}.attempt_comp", pol["attempts"]["completeness"], row[9], tol_r)

    # Cohorts
    coh_rows = _index_table_rows(
        mismatches,
        "Cohorts",
        section_data("M5 Cohorts (#241)"),
        10,
        lambda r: r[0],
        {cohort["cohort_id"] for cohort in report["cohorts"]},
    )
    for cohort in report["cohorts"]:
        cid = cohort["cohort_id"]
        row = coh_rows.get(cid)
        if row is None:
            mismatches.append(f"Cohorts.{cid}: missing or malformed row in markdown")
            continue
        att = cohort["attempts"]
        check_str(f"Cohorts.{cid}.policy_id", cohort["policy_id"], row[1])
        _check_prs_cell(mismatches, f"Cohorts.{cid}.prs", cohort["pull_requests"], row[2])
        _check_int_cell(mismatches, f"Cohorts.{cid}.conf_all", cohort["distinct_confirmed_defects"]["all_stages"], row[3])
        _check_int_cell(mismatches, f"Cohorts.{cid}.hist_all", cohort["distinct_historical_real_findings"]["all_stages"], row[4])
        _check_rate_cell(mismatches, f"Cohorts.{cid}.finding_comp", cohort["findings"]["completeness"], row[5], tol_r)
        _check_int_cell(mismatches, f"Cohorts.{cid}.started", att["started"], row[6])
        _check_int_cell(mismatches, f"Cohorts.{cid}.completed_final", att["completed_on_final_head"], row[7])
        _check_int_cell(mismatches, f"Cohorts.{cid}.timed_out", att["timed_out"], row[8])
        _check_int_cell(mismatches, f"Cohorts.{cid}.made_stale", att["made_stale"], row[9])

    # M5 Attempts by Reviewer
    m5 = next((row for row in report["milestones"] if row["milestone"] == 5), None)
    m5_by_reviewer = m5["attempts"]["by_reviewer"] if m5 else []
    att_rev_rows = _index_table_rows(
        mismatches,
        "M5AttemptsByReviewer",
        section_data("M5 Attempts by Reviewer"),
        8,
        lambda r: r[0],
        {rev["reviewer"] for rev in m5_by_reviewer},
    )
    for rev in m5_by_reviewer:
        name = rev["reviewer"]
        row = att_rev_rows.get(name)
        if row is None:
            mismatches.append(f"M5AttemptsByReviewer.{name}: missing or malformed row in markdown")
            continue
        _check_int_cell(mismatches, f"M5AttemptsByReviewer.{name}.started", rev["started"], row[1])
        _check_int_cell(mismatches, f"M5AttemptsByReviewer.{name}.retries", rev["retries"], row[2])
        _check_int_cell(mismatches, f"M5AttemptsByReviewer.{name}.completed", rev["completed"], row[3])
        _check_int_cell(mismatches, f"M5AttemptsByReviewer.{name}.completed_final", rev["completed_on_final_head"], row[4])
        _check_int_cell(mismatches, f"M5AttemptsByReviewer.{name}.timed_out", rev["timed_out"], row[5])
        _check_int_cell(mismatches, f"M5AttemptsByReviewer.{name}.made_stale", rev["made_stale"], row[6])
        _check_int_cell(mismatches, f"M5AttemptsByReviewer.{name}.superseded", rev["made_stale_superseded"], row[7])

    # Pending Cohorts
    pend_rows = _index_table_rows(
        mismatches,
        "Pending",
        section_data("Pending Cohorts"),
        4,
        lambda r: r[0],
        {item["cohort_id"] for item in report["pending_cohorts"]},
    )
    for item in report["pending_cohorts"]:
        cid = item["cohort_id"]
        row = pend_rows.get(cid)
        if row is None:
            mismatches.append(f"Pending.{cid}: missing or malformed row in markdown")
            continue
        check_str(f"Pending.{cid}.status", item["status"], row[1])
        check_str(f"Pending.{cid}.coverage", item["coverage"], row[2])
        _check_int_cell(mismatches, f"Pending.{cid}.confirmed", item["distinct_confirmed_defects"], row[3])

    # Worked Trace table keyed by attempt_id (col 2), plus summary bullets.
    stale_items = report["trace"]["m5_attempts_made_stale"]["items"]
    by_attempt = _index_table_rows(
        mismatches,
        "WorkedTrace",
        section_data("Worked Trace"),
        5,
        lambda r: r[2],
        {item["attempt_id"] for item in stale_items},
    )
    for item in stale_items:
        row = by_attempt.get(item["attempt_id"])
        if row is None:
            mismatches.append(f"WorkedTrace.{item['attempt_id']}: missing row in markdown")
            continue
        _check_int_cell(mismatches, f"WorkedTrace.{item['attempt_id']}.pr", item["pull_request"], row[0])
        check_str(f"WorkedTrace.{item['attempt_id']}.reviewer", item["reviewer"], row[1])
        check_str(f"WorkedTrace.{item['attempt_id']}.stale_kind", item["stale_kind"], row[3])
        check_str(f"WorkedTrace.{item['attempt_id']}.source", item["source_file"], row[4])

    md_lines = md_text.splitlines()
    med_trace = report["trace"]["m4_published_17_code_median"]
    conf_trace = report["trace"]["m4_owner_confirmed_defects"]
    stale_trace = report["trace"]["m5_attempts_made_stale"]
    for label, expected_line in (
        (
            "m4_published_17_code_median",
            (
                f"- m4_published_17_code_median: count={med_trace['count']}, "
                f"median_seconds={_fmt_num(med_trace['median_seconds'], 1)}, "
                f"median_pr={_fmt_num(med_trace['median_pr'])}, source={med_trace['source_file']}"
            ),
        ),
        (
            "m4_owner_confirmed_defects",
            f"- m4_owner_confirmed_defects: count={conf_trace['count']}",
        ),
        (
            "m5_attempts_made_stale",
            f"- m5_attempts_made_stale: count={stale_trace['count']}",
        ),
    ):
        if expected_line not in md_lines:
            mismatches.append(f"WorkedTrace.{label}: summary line missing or differs")

    return mismatches


def _open_dir_nofollow(path: Path) -> int:
    flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
    try:
        return os.open(path, flags)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ReviewReportError(f"{path}: symlink output directory not allowed") from None
        raise ReviewReportError(
            f"{path}: unable to open directory ({error.strerror or error})"
        ) from None


def _fsync_dir_nofollow(path: Path) -> None:
    fd = _open_dir_nofollow(path)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _read_regular_file_nofollow(path: Path) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ReviewReportError(f"{path}: symlink not allowed") from None
        raise ReviewReportError(f"{path}: unreadable ({error.strerror or error})") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ReviewReportError(f"{path}: not a regular file")
        with os.fdopen(fd, "rb") as handle:
            fd = -1
            return handle.read()
    finally:
        if fd >= 0:
            os.close(fd)


def _ensure_dir_no_symlink(out_dir: Path) -> None:
    if out_dir.is_symlink():
        raise ReviewReportError(f"{out_dir}: symlink output directory not allowed")
    if out_dir.exists():
        if not out_dir.is_dir():
            raise ReviewReportError(f"{out_dir}: not a directory")
        return
    missing: list[Path] = []
    probe = out_dir
    while not probe.exists():
        if probe.is_symlink():
            raise ReviewReportError(f"{probe}: symlink output directory not allowed")
        missing.append(probe)
        if probe.parent == probe:
            break
        probe = probe.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    # Sync the existing parent and every newly created intermediate directory per CODING_STANDARDS.md.
    if missing:
        _fsync_dir_nofollow(missing[-1].parent)
        for created in reversed(missing[1:]):
            _fsync_dir_nofollow(created)


def _atomic_write_text(dir_fd: int, out_dir: Path, name: str, text: str) -> None:
    target = out_dir / name
    if target.is_symlink():
        raise ReviewReportError(f"{target}: symlink target not allowed")
    if target.exists() and not target.is_file():
        raise ReviewReportError(f"{target}: not a regular file")
    data = text.encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(dir=out_dir, prefix=f".{name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    os.fsync(dir_fd)


def write_reports(root: Path, out_dir: Path) -> dict[str, Any]:
    """Compute once, verify JSON/Markdown agreement, and atomically write both outputs."""
    report = build_report(root)
    json_text = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
    md_text = render_markdown(report)
    mismatches = verify_report_agreement(json_text, md_text)
    if mismatches:
        raise ReviewReportError("report agreement failed:\n" + "\n".join(mismatches))
    _ensure_dir_no_symlink(out_dir)
    dir_fd = _open_dir_nofollow(out_dir)
    try:
        try:
            fcntl.flock(dir_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ReviewReportError(f"another run is writing {out_dir}") from error
        _atomic_write_text(dir_fd, out_dir, "report.json", json_text)
        _atomic_write_text(dir_fd, out_dir, "report.md", md_text)
    finally:
        os.close(dir_fd)
    return report


def _check_existing_reports(root: Path, out_dir: Path) -> None:
    report = build_report(root)
    expected_json = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
    expected_md = render_markdown(report)
    problems: list[str] = []

    if out_dir.is_symlink() or not out_dir.is_dir():
        raise ReviewReportError(f"{out_dir}: missing or not a directory")
    dir_fd = _open_dir_nofollow(out_dir)
    os.close(dir_fd)
    json_path = out_dir / "report.json"
    md_path = out_dir / "report.md"
    actual_json: str | None = None
    actual_md: str | None = None
    for label, path in (("report.json", json_path), ("report.md", md_path)):
        if path.is_symlink() or not path.exists():
            problems.append(f"{path}: missing or not a regular file")
            continue
        try:
            text = _read_regular_file_nofollow(path).decode("utf-8")
        except (ReviewReportError, UnicodeDecodeError) as error:
            problems.append(f"{path}: {error}" if isinstance(error, UnicodeDecodeError) else str(error))
            continue
        if label == "report.json":
            actual_json = text
        else:
            actual_md = text

    if actual_json is not None and actual_md is not None:
        problems.extend(verify_report_agreement(actual_json, actual_md))
    if actual_json is not None and actual_json != expected_json:
        problems.append(f"{json_path}: differs from frozen calculation")
    if actual_md is not None and actual_md != expected_md:
        problems.append(f"{md_path}: differs from frozen calculation")
    if problems:
        raise ReviewReportError("\n".join(problems))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m analytics.review_report",
        description="Build or check the M6 Polars review report (#258).",
    )
    parser.add_argument(
        "root",
        nargs="?",
        type=Path,
        default=Path(__file__).resolve().parents[3],
        help="Repository root containing docs/evidence/m6/manifest.json",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output directory for report.json and report.md (default: ROOT/docs/evidence/m6)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check existing report.json and report.md without overwriting them",
    )
    args = parser.parse_args(argv)
    out_dir = args.out_dir if args.out_dir is not None else args.root / EVIDENCE_DIR
    try:
        if args.check:
            _check_existing_reports(args.root, out_dir)
            print(f"OK {out_dir / 'report.json'} and {out_dir / 'report.md'}")
        else:
            report = write_reports(args.root, out_dir)
            print(
                f"Wrote {out_dir / 'report.json'} and {out_dir / 'report.md'} "
                f"({report['population']['merged_to_main']} merged PRs)"
            )
    except ReviewReportError as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

