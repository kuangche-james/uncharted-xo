"""`python -m analytics.review_report`: M6 Polars review report (#258).

Reads the frozen M1-M5 evidence from #256 (`docs/evidence/m6/manifest.json`, `pulls.jsonl`, and
`docs/reviews/m4/`, `docs/reviews/m5/`), runs one versioned Polars calculation, and emits one report
in two forms (`report.json` and `report.md`) verified to agree.

Validation mirrors the schemas in `tools/evidence/` intentionally instead of importing from outside
`analytics/`, because `analytics/` is packaged independently (`analytics/pyproject.toml`).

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
import secrets
import stat
import sys
import unicodedata
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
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
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024
MAX_INT_DIGITS = 18

EVIDENCE_DIR = "docs/evidence/m6"
MANIFEST_PATH = f"{EVIDENCE_DIR}/manifest.json"
PULLS_PATH = f"{EVIDENCE_DIR}/pulls.jsonl"
RECORD_DIRS: dict[int, str] = {4: "docs/reviews/m4", 5: "docs/reviews/m5"}
# Frozen PRs with attempt records (#407). Each GitHub PR head matched the
# second parent of its merge commit. Pin both so shallow, offline rebuilds
# need no Git history and a different merge cannot inherit review credit.
# PR number -> (merge commit, reviewed branch head at merge)
MERGE_HEADS = {
    307: ("9e43504e318b3535f4335843ccb5eddf64cab96c", "5505b8dd0e21f48482bac62a19d2c0c03aafffce"),
    308: ("360128ed7b257f0fe20271afc4537ec17f8a457d", "8fd7236809f4ef77db6baebea30561e00caa8010"),
    310: ("3d92c22731e4476c9cc20d3c33c6c177c4498952", "f9e909ffb42cdc1f196af7d8617b832fe7c34e01"),
    313: ("98a8f7841486aab4db413e55080de70e5e0190ca", "733949eede6492060484fd381b372aebeb562418"),
    314: ("fdf9fb1f5dcf8bce541d9e5d87433d11c3b06d4f", "6da9d8787858360f363bdb9310d96367dc58ceee"),
    316: ("383fcfc7e73a0bb5cb6e26f6b45745880d15ddc0", "9ec388e0c4bc2efd94c8501b857fd842c0481ee4"),
    324: ("5a0e15c16d810e99197063491c5083f63142d57e", "a9298e6c6a0ea6aab2445d8b9aaddbdd523e83c1"),
    328: ("e7352dbb09c03ebd57a5637ffd9b3a5725792f57", "092ffe8a0b50ab8a41432df5bd9ef9a621963930"),
    330: ("984530f9de8af46911312d3ddb7fb7a7869e8f35", "0ec3c6722c9a156d6d498bb4874d906986f2765c"),
    331: ("c3b998d0cbbb574a98d20a267e0d1b44aaf92b26", "d162a0c952f241d9ae84cd1e7a3b34809011c3f5"),
    335: ("47abfaaf10836500425c70a8a4d2e37d1e95d67b", "83491228b3f01974482100be1ec57ec7bdaf56bd"),
    339: ("cb3a55627391664458f0273268a80b5119139681", "0f8804d16d95c1f1a9e06f1a54e24bb64665cdfd"),
}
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
BUCKET_ORDER: tuple[str, ...] = ("real_code_bug", "real_doc_error", "real_test_gap")
DISALLOWED_UNICODE_CATEGORIES = ("Cc", "Cf", "Cs", "Zl", "Zp")
REVIEWER_FORBIDDEN_CHARS = frozenset("|<>[]")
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
NON_TERMINAL_OR_FAILED_STATUSES: tuple[str, ...] = (
    "pending",
    "failed",
    "quota_exhausted",
    "unavailable",
    "ambiguous",
)
UUID4_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
SHA40_RE = re.compile(r"[0-9a-f]{40}")
SHA64_RE = re.compile(r"[0-9a-f]{64}")
MAIN_AT_RE = re.compile(r"[0-9a-f]{7,40}")
API_VERSION_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
ASCII_PR_RE = re.compile(r"[1-9][0-9]{0,5}")
ASCII_INT_RE = re.compile(rf"-?[0-9]{{1,{MAX_INT_DIGITS}}}")
ASCII_FLOAT_RE = re.compile(rf"-?[0-9]{{1,{MAX_INT_DIGITS}}}(?:\.[0-9]{{1,12}})?")
ASCII_RATE_RE = re.compile(
    rf"([0-9]{{1,{MAX_INT_DIGITS}}})/([0-9]{{1,{MAX_INT_DIGITS}}}) "
    rf"\((null|-?[0-9]{{1,{MAX_INT_DIGITS}}}(?:\.[0-9]{{1,12}})?)\)"
)
REFERENCE_RE = re.compile(
    r"(workflow_run|check_run|pull_request|pull_request_review|issue_comment)"
    r"/[1-9][0-9]{0,18}"
    r"|commit/[0-9a-f]{40}"
)
ATTEMPT_CLAIMS = frozenset({
    "head_sha",
    "reviewer",
    "primary_author",
    "reviewer_contributed",
    "model",
    "subscription_basis",
    "status",
})
ATTEMPT_PROVENANCE_KEYS = frozenset({"assurance", "declared", "method", "reference", "verified_at"})
EXPECTED_SECTIONS: tuple[str, ...] = (
    "Metadata",
    "Milestones",
    "Milestone Population & Non-Docs Delivery",
    "Milestone Attempts & Rates",
    "M4 Reference Cohorts",
    "Findings per Review",
    "Policies (never pooled)",
    "M5 Cohorts (#241)",
    "Attempts by Reviewer",
    "Pending Cohorts",
    "Offline Promptfoo pilot (#355)",
    "Worked Trace",
    "Warnings & Optional Gaps",
)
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
)

# Exact headers checked in both render_markdown and verify_report_agreement.
HDR_METADATA = ["Field", "Value"]
HDR_MILESTONES = [
    "Milestone", "Merged", "Carried over", "Median (s)", "Median (min)", "P90 (s)", "P90 (min)",
    "Finding completeness", "Historical real", "Confirmed", "Missing findings", "Empty findings",
    "Extra-exempt findings",
]
HDR_MS_POP_NDNB = [
    "Milestone", "Bot", "Docs-only", "Archive-only", "M4-rule code", "NDNB pop",
    "NDNB excluded", "Bot excl", "Docs excl", "NDNB Median (s)", "NDNB Median (min)",
    "NDNB P90 (s)", "NDNB P90 (min)",
]
HDR_MS_ATTEMPTS = [
    "Milestone", "Attempt completeness", "Missing attempts", "Empty attempts",
    "Extra-exempt attempts", "Started", "Retries", "Completed", "Completed (final)",
    "Timed out", "Made stale", "Superseded", "Invalidated", "Assignments total",
    "Assignments final", "Unattributed reviewer", "Disputed status", "Final-head rate",
    "Attempt rate", "Timeout rate", "Stale rate",
]
HDR_M4_COHORTS = [
    "Cohort", "Count", "Median (s)", "Median (min)", "P90 (s)", "P90 (min)",
    "Published (min)", "CodeRabbit exclusive bugs",
]
HDR_M4_RETRO = ["Metric", "Value"]
HDR_FPR = [
    "Scope", "Reviewer", "Distinct real", "Unique real", "Shared real",
    "Unique code", "Unique doc", "Unique test",
]
HDR_POLICIES = [
    "Policy", "Merged", "Confirmed (all)", "Confirmed (post-pr)", "Confirmed (code/doc/test)",
    "Confirmed post-pr (code/doc/test)", "Historical (all)", "Historical (post-pr)",
    "Historical (code/doc/test)", "Historical post-pr (code/doc/test)", "Agent groups",
    "Owner groups", "Disputed/overruled", "All Median (min)", "All P90 (min)",
    "Finding completeness", "Attempt completeness",
]
HDR_COHORTS = [
    "Cohort", "Policy", "PRs", "Confirmed (all)", "Confirmed (post-pr)", "Historical (all)",
    "Historical (post-pr)", "Finding completeness", "Attempt completeness", "Started",
    "Retries", "Completed", "Completed (final)", "Timed out", "Made stale",
    "Final-head rate", "Timeout rate", "Stale rate",
]
HDR_ATT_BY_REV = [
    "Scope", "Reviewer", "Started", "Retries", "Completed", "Completed (final)",
    "Timed out", "Made stale", "Superseded", "Invalidated", "Disputed status",
    "Final-head rate", "Timeout rate", "Stale rate",
]
HDR_PENDING = ["Cohort", "Status", "Coverage", "Confirmed defects", "Historical real"]
HDR_TRACE_CONF = ["PR", "Group ID", "Verdict", "Owner rows", "Reviewers", "Source"]
HDR_TRACE_STALE = ["PR", "Reviewer", "Attempt ID", "Stale kind", "Source"]


class ReviewReportError(ValueError):
    """Raised when frozen inputs are corrupt, missing, or inconsistent, or outputs disagree."""


def _dump_report_json(report: dict[str, Any]) -> str:
    return json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"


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


def _has_bad_unicode(text: str) -> bool:
    return any(unicodedata.category(ch) in DISALLOWED_UNICODE_CATEGORIES for ch in text)


def _is_safe_relpath(rel: Any) -> bool:
    if type(rel) is not str or not rel or rel.startswith("/") or rel.endswith("/"):
        return False
    if "\\" in rel or "\x00" in rel or _has_bad_unicode(rel):
        return False
    parts = rel.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    return PurePosixPath(rel).as_posix() == rel


def _is_allowed_manifest_path(rel: str) -> bool:
    if rel == PULLS_PATH:
        return True
    parts = rel.split("/")
    return len(parts) == 4 and "/".join(parts[:3]) in RECORD_DIRS.values()


def _is_symlink_errno(error: OSError, name: str | Path, *, dir_fd: int | None = None) -> bool:
    if error.errno == errno.ELOOP:
        return True
    if error.errno == errno.ENOTDIR:
        try:
            st = os.lstat(name) if dir_fd is None else os.lstat(name, dir_fd=dir_fd)
            return stat.S_ISLNK(st.st_mode)
        except OSError:
            return False
    return False


def _open_dir_nofollow(path: Path, *, allow_root_symlink: bool = False) -> int:
    if allow_root_symlink:
        try:
            return os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        except OSError as error:
            raise ReviewReportError(
                f"{str(path)!r}: unable to open directory ({error.strerror or error})"
            ) from None
    abs_path = path if path.is_absolute() else Path.cwd() / path
    parts = [part for part in abs_path.parts if part != "/"]
    try:
        current_fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    except OSError as error:
        raise ReviewReportError(
            f"{str(path)!r}: unable to open directory ({error.strerror or error})"
        ) from None
    flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
    try:
        for part in parts:
            if part == ".":
                continue
            if part == "..":
                try:
                    next_fd = os.open("..", os.O_RDONLY | os.O_DIRECTORY, dir_fd=current_fd)
                except OSError as error:
                    raise ReviewReportError(
                        f"{str(path)!r}: unable to open directory ({error.strerror or error})"
                    ) from None
            else:
                try:
                    next_fd = os.open(part, flags, dir_fd=current_fd)
                except OSError as error:
                    if _is_symlink_errno(error, part, dir_fd=current_fd):
                        raise ReviewReportError(
                            f"{str(path)!r}: symlink directory not allowed"
                        ) from None
                    raise ReviewReportError(
                        f"{str(path)!r}: unable to open directory ({error.strerror or error})"
                    ) from None
            os.close(current_fd)
            current_fd = next_fd
        return current_fd
    except BaseException:
        os.close(current_fd)
        raise


def _walk_parent_dir_fd(root_fd: int, parts: Sequence[str], rel: str) -> int:
    """Open nested directory relative to root_fd with O_NOFOLLOW on every component."""
    current_fd = os.dup(root_fd)
    flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
    try:
        for part in parts:
            try:
                next_fd = os.open(part, flags, dir_fd=current_fd)
            except OSError as error:
                if _is_symlink_errno(error, part, dir_fd=current_fd):
                    raise ReviewReportError(f"{rel!r}: symlink not allowed") from None
                raise ReviewReportError(
                    f"{rel!r}: missing or unreadable ({error.strerror or error})"
                ) from None
            os.close(current_fd)
            current_fd = next_fd
        return current_fd
    except BaseException:
        os.close(current_fd)
        raise


def _read_fd_regular_bytes(
    parent_fd: int, name: str, label: str, *, max_bytes: int = MAX_FILE_BYTES
) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(name, flags, dir_fd=parent_fd)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ReviewReportError(f"{label!r}: symlink not allowed") from None
        raise ReviewReportError(
            f"{label!r}: missing or unreadable ({error.strerror or error})"
        ) from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ReviewReportError(f"{label!r}: not a regular file")
        if st.st_size > max_bytes:
            raise ReviewReportError(f"{label!r}: exceeds {max_bytes} byte limit")
        with os.fdopen(fd, "rb") as handle:
            fd = -1
            data = handle.read(max_bytes + 1)
    except OSError as error:
        raise ReviewReportError(
            f"{label!r}: missing or unreadable ({error.strerror or error})"
        ) from None
    finally:
        if fd >= 0:
            os.close(fd)
    if len(data) > max_bytes:
        raise ReviewReportError(f"{label!r}: exceeds {max_bytes} byte limit")
    return data


def _read_rel_bytes(root_fd: int, rel: str, *, max_bytes: int = MAX_FILE_BYTES) -> bytes:
    parts = rel.split("/")
    parent_fd = _walk_parent_dir_fd(root_fd, parts[:-1], rel)
    try:
        return _read_fd_regular_bytes(parent_fd, parts[-1], rel, max_bytes=max_bytes)
    finally:
        os.close(parent_fd)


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


def _is_milestone_override(*texts: str) -> Callable[[Any], bool]:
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
    "merge_commit": lambda v: v is None or _matches(SHA40_RE)(v),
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
    "named_in": _is_milestone_override("path"),
    "carried_from": _is_milestone_override("path"),
    "decision": _is_milestone_override("by", "reason"),
    "files": lambda v: type(v) is list and v != [] and all(_is_text(path) for path in v),
}


def _load_manifest(root_fd: int) -> tuple[dict[str, Any], str]:
    raw = _read_rel_bytes(root_fd, MANIFEST_PATH)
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
        or MAIN_AT_RE.fullmatch(github["main_at"]) is None
    ):
        raise ReviewReportError(f"{MANIFEST_PATH}: invalid github metadata")
    for field in ("extracted_from", "extracted_to"):
        value = github.get(field)
        if value is not None and not _is_utc_second(value):
            raise ReviewReportError(f"{MANIFEST_PATH}: invalid github.{field}")
    api_ver = github.get("api_version")
    if api_ver is not None and (
        type(api_ver) is not str or API_VERSION_RE.fullmatch(api_ver) is None
    ):
        raise ReviewReportError(f"{MANIFEST_PATH}: invalid github.api_version")
    milestones = manifest.get("milestones")
    if type(milestones) is not list or not milestones:
        raise ReviewReportError(f"{MANIFEST_PATH}: invalid milestones")
    prev_ms = 0
    for window in milestones:
        if (
            type(window) is not dict
            or not _is_pos_int(window.get("milestone"))
            or not _is_utc_second(window.get("closed_at"))
        ):
            raise ReviewReportError(f"{MANIFEST_PATH}: invalid milestone entry")
        if window["milestone"] <= prev_ms:
            raise ReviewReportError(f"{MANIFEST_PATH}: duplicate or out-of-order milestone")
        prev_ms = window["milestone"]
    files = manifest.get("files")
    if type(files) is not list or not files:
        raise ReviewReportError(f"{MANIFEST_PATH}: invalid files list")
    for entry in files:
        if (
            type(entry) is not dict
            or type(entry.get("path")) is not str
            or not _is_nonneg_int(entry.get("size"))
            or type(entry.get("sha256")) is not str
            or SHA64_RE.fullmatch(entry["sha256"]) is None
        ):
            raise ReviewReportError(f"{MANIFEST_PATH}: invalid file entry")
        rel = entry["path"]
        if not _is_safe_relpath(rel) or not _is_allowed_manifest_path(rel):
            raise ReviewReportError(f"{MANIFEST_PATH}: {rel!r}: unsafe path")
    return manifest, hashlib.sha256(raw).hexdigest()


def _verify_manifest_files(root_fd: int, manifest: dict[str, Any]) -> dict[str, bytes]:
    """Verify every listed and present frozen file once and return verified byte contents."""
    problems: list[str] = []
    entries = manifest["files"]
    listed = Counter(entry["path"] for entry in entries)
    needed = {PULLS_PATH} | {f"{RECORD_DIRS[4]}/pr-{num}.jsonl" for num in M4_LEDGERS}
    present = set(needed)
    for folder in RECORD_DIRS.values():
        try:
            folder_fd = _walk_parent_dir_fd(root_fd, folder.split("/"), folder)
        except ReviewReportError as error:
            problems.append(str(error))
            continue
        try:
            for name in sorted(os.listdir(folder_fd)):
                rel = f"{folder}/{name}"
                try:
                    st = os.lstat(name, dir_fd=folder_fd)
                except OSError as error:
                    problems.append(f"{rel!r}: unreadable ({error.strerror or error})")
                    continue
                if stat.S_ISLNK(st.st_mode):
                    problems.append(f"{rel!r}: symlink not allowed")
                else:
                    present.add(rel)
        finally:
            os.close(folder_fd)

    problems.extend(f"{path!r}: not in the manifest" for path in sorted(present - listed.keys()))
    problems.extend(f"{path!r}: listed twice" for path, times in sorted(listed.items()) if times > 1)

    verified: dict[str, bytes] = {}
    seen_paths: set[str] = set()
    total_bytes = 0
    for entry in entries:
        rel = entry["path"]
        if rel in seen_paths:
            continue
        seen_paths.add(rel)
        if entry["size"] > MAX_FILE_BYTES:
            problems.append(f"{rel!r}: exceeds {MAX_FILE_BYTES} byte limit")
            continue
        try:
            content = _read_rel_bytes(root_fd, rel)
        except ReviewReportError as error:
            problems.append(str(error))
            continue
        total_bytes += len(content)
        if total_bytes > MAX_TOTAL_BYTES:
            problems.append(f"frozen evidence exceeds {MAX_TOTAL_BYTES} byte total limit")
            break
        if (len(content), hashlib.sha256(content).hexdigest()) != (entry["size"], entry["sha256"]):
            problems.append(f"{rel!r}: changed since the freeze")
            continue
        verified[rel] = content
    if problems:
        raise ReviewReportError("\n".join(problems))
    return verified


def _parse_jsonl(
    raw: bytes,
    rel: str,
    fields: dict[str, Any],
    *,
    require_trailing_newline: bool = False,
    allow_extra: bool = True,
) -> list[dict[str, Any]]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ReviewReportError(f"{rel!r}: {error}") from None
    if text == "":
        return []
    if require_trailing_newline and not text.endswith("\n"):
        line_no = text.count("\n") + 1
        raise ReviewReportError(f"{rel!r}:{line_no}: cut off (missing trailing newline)")
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    rows: list[dict[str, Any]] = []
    for line_no, line in enumerate(lines, 1):
        try:
            record = _loads_strict(line)
        except (ValueError, RecursionError) as error:
            raise ReviewReportError(f"{rel!r}:{line_no}: {error}") from None
        if type(record) is not dict:
            raise ReviewReportError(f"{rel!r}:{line_no}: not an object")
        if not allow_extra and record.keys() - fields.keys():
            raise ReviewReportError(f"{rel!r}:{line_no}: unknown field")
        lacks = [field for field in fields if field not in record]
        if lacks:
            raise ReviewReportError(f"{rel!r}:{line_no}: no {', '.join(lacks)}")
        wrong = [field for field, valid in fields.items() if not valid(record[field])]
        if wrong:
            raise ReviewReportError(f"{rel!r}:{line_no}: invalid {', '.join(wrong)}")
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
    merged_at = pull["merged_at"]
    started = (
        [
            change["milestone"]
            for issue in pull["issues"]
            for change in issue["milestones"]
            if change["milestone"] is not None and change["at"] <= merged_at
        ]
        if merged_at is not None
        else []
    )
    if pull["carried_from"]:
        started.append(pull["carried_from"]["milestone"])
    return started


def _validate_milestones(
    pull: dict[str, Any], valid_milestones: set[int], extra: Sequence[int] = ()
) -> list[int]:
    candidates = _origin_milestones(pull)
    for milestone in [*candidates, *extra]:
        if milestone not in valid_milestones:
            raise ReviewReportError(
                f"{PULLS_PATH}: PR {pull['pull_request']}: M{milestone} is not in the manifest"
            )
    return candidates


def _attribute_milestone(
    pull: dict[str, Any],
    manifest: dict[str, Any],
    listed: set[str],
    candidates: list[int] | None = None,
) -> tuple[int | None, int | None]:
    """Return (delivered, origin) matching #210/#256 rule order."""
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
    valid_milestones = {window["milestone"] for window in manifest["milestones"]}
    if candidates is None:
        candidates = _validate_milestones(pull, valid_milestones, [claim[1] for claim in claims])
    else:
        for _, milestone in claims:
            if milestone not in valid_milestones:
                raise ReviewReportError(
                    f"{PULLS_PATH}: PR {pull['pull_request']}: M{milestone} is not in the manifest"
                )
    if not claims:
        return None, None
    _, delivered = claims[0]
    origin = min([*candidates, delivered])
    return delivered, origin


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
    verified: dict[str, bytes], manifest: dict[str, Any]
) -> tuple[pl.DataFrame, list[int], list[int]]:
    pulls = _parse_jsonl(verified[PULLS_PATH], PULLS_PATH, PULL_FIELDS)
    counts = Counter(pull["pull_request"] for pull in pulls)
    twice = [f"PR {number} is listed twice" for number, times in sorted(counts.items()) if times > 1]
    if twice:
        raise ReviewReportError("\n".join(twice))

    listed = set(verified.keys())
    valid_milestones = {window["milestone"] for window in manifest["milestones"]}
    merged_rows: list[dict[str, Any]] = []
    excluded_not_merged: list[int] = []
    unresolved_prs: list[int] = []
    for line_no, pull in enumerate(pulls, 1):
        if pull["merged_at"] and pull["merged_at"] < pull["created_at"]:
            raise ReviewReportError(f"{PULLS_PATH}:{line_no}: merged before it was created")
        candidates = _validate_milestones(pull, valid_milestones)
        if pull["merged_at"] is None or pull["base"] != "main":
            excluded_not_merged.append(pull["pull_request"])
            continue
        delivered, origin = _attribute_milestone(pull, manifest, listed, candidates)
        if delivered is None:
            unresolved_prs.append(pull["pull_request"])
        created = datetime.fromisoformat(pull["created_at"])
        merged = datetime.fromisoformat(pull["merged_at"])
        merge, head = MERGE_HEADS.get(pull["pull_request"], (None, None))
        merged_rows.append(
            {
                "pull_request": pull["pull_request"],
                "final_head_sha": head if pull["merge_commit"] == merge else None,
                "milestone": delivered,
                "carried_over": delivered is not None and origin != delivered,
                "policy_id": _policy_for(delivered, pull["pull_request"]),
                "bot": pull["bot"],
                "docs_only": _is_docs_only(pull["files"]),
                "dependency_only": _is_dependency_only(pull["files"]),
                "archive_only": _record_folder(pull) is not None,
                "m4_code": _is_m4_code(pull),
                "merged_at": pull["merged_at"],
                "elapsed_seconds": (merged - created).total_seconds(),
            }
        )
    schema = {
        "pull_request": pl.Int64,
        "final_head_sha": pl.String,
        "milestone": pl.Int64,
        "carried_over": pl.Boolean,
        "policy_id": pl.String,
        "bot": pl.Boolean,
        "docs_only": pl.Boolean,
        "dependency_only": pl.Boolean,
        "archive_only": pl.Boolean,
        "m4_code": pl.Boolean,
        "merged_at": pl.String,
        "elapsed_seconds": pl.Float64,
    }
    return (
        pl.DataFrame(merged_rows, schema=schema),
        sorted(excluded_not_merged),
        sorted(unresolved_prs),
    )


def _delivery_quantiles(
    frame: pl.DataFrame, *, excluded_count: int, exclusions: dict[str, int]
) -> dict[str, Any]:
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
    return type(value) is str and value != "" and value == value.strip() and not _has_bad_unicode(value)


def _is_reviewer_name(value: Any) -> bool:
    return _is_review_text(value) and not any(ch in REVIEWER_FORBIDDEN_CHARS for ch in value)


REVIEW_FIELDS: dict[str, Any] = {
    "id": _is_review_text,
    "reviewer": _is_reviewer_name,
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


def _group_sort_key(gid: str) -> tuple[int, int, str]:
    if gid.startswith("pr") and "-" in gid:
        head, tail = gid[2:].split("-", 1)
        if (
            head.isascii()
            and head.isdigit()
            and tail.isascii()
            and tail.isdigit()
            and len(head) <= MAX_INT_DIGITS
            and len(tail) <= MAX_INT_DIGITS
        ):
            return (int(head), int(tail), gid)
    return (0, 0, gid)


def _resolve_groups(rows: list[dict[str, Any]], rel: str) -> list[str]:
    by_id: dict[str, dict[str, Any]] = {}
    for row in rows:
        rid = row["id"]
        if rid in by_id:
            raise ReviewReportError(f"{rel!r}: duplicate finding id {rid!r}")
        by_id[rid] = row
    root_of: dict[str, str] = {}
    resolved: list[str] = []
    for row in rows:
        chain: list[str] = []
        current = row["id"]
        seen: set[str] = set()
        while current not in root_of:
            if current in seen:
                raise ReviewReportError(f"{rel!r}: {row['id']!r}: same_as cycle at {current!r}")
            seen.add(current)
            chain.append(current)
            parent = by_id[current]["same_as"]
            if parent is None:
                root_of[current] = current
                chain.pop()
                break
            if parent not in by_id:
                raise ReviewReportError(
                    f"{rel!r}: {row['id']!r}: same_as target {parent!r} not found"
                )
            current = parent
        root = root_of[current]
        for node in chain:
            root_of[node] = root
        resolved.append(root)
    return resolved


def _parse_pr_filename(rel: str, name: str, suffix: str) -> int | None:
    if not (name.startswith("pr-") and name.endswith(suffix)):
        return None
    pr_str = name[3 : -len(suffix)]
    if ASCII_PR_RE.fullmatch(pr_str) is None:
        raise ReviewReportError(f"{rel!r}: unrecognized record filename")
    return int(pr_str)


def _load_review_files(verified: dict[str, bytes]) -> tuple[dict[int, str], pl.DataFrame]:
    """Load all PR finding files into one Polars DataFrame and validate closing review files."""
    pr_files: dict[int, str] = {}
    finding_rows: list[dict[str, Any]] = []
    record_dirs = set(RECORD_DIRS.values())

    for rel in sorted(verified):
        posix = PurePosixPath(rel)
        if posix.parent.as_posix() not in record_dirs:
            continue
        name = posix.name
        if name.endswith(".attempts.jsonl"):
            continue
        if name in ("signoff.jsonl", "audit.jsonl"):
            rows = _parse_jsonl(verified[rel], rel, REVIEW_FIELDS)
            _resolve_groups(rows, rel)
            continue
        pr_num = _parse_pr_filename(rel, name, ".jsonl")
        if pr_num is None:
            continue
        if pr_num in pr_files:
            raise ReviewReportError(f"{rel!r}: duplicate finding file for PR {pr_num}")
        pr_files[pr_num] = rel
        rows = _parse_jsonl(verified[rel], rel, REVIEW_FIELDS)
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
                    "verdict": row["verdict"],
                    "verdict_by": row["verdict_by"],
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
        "verdict": pl.String,
        "verdict_by": pl.String,
        "is_real": pl.Boolean,
    }
    return pr_files, pl.DataFrame(finding_rows, schema=schema)


def _count_owner_confirmed(
    groups_df: pl.DataFrame,
) -> tuple[int, dict[str, int], list[str]]:
    confirmed_buckets = {key: 0 for key in BUCKET_ORDER}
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
    return confirmed_total, confirmed_buckets, sorted(disputed_owner, key=_group_sort_key)


def _summarize_findings_subset(frame: pl.DataFrame, *, file_count: int) -> dict[str, Any]:
    """Compute distinct/unique/shared real findings and confirmed defects via Polars."""
    zero_buckets = {key: 0 for key in BUCKET_ORDER}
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
            "owner_disputed_or_overruled_groups": 0,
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
        (pl.col("verdict_by") == "owner").any().alias("has_owner_verdict"),
        ((pl.col("stage") == "post-pr").any() & (~(pl.col("stage") == "self-review").any())).alias(
            "post_pr_only"
        ),
    )

    real_groups = groups_df.filter(pl.col("first_verdict").is_in(list(REAL_VERDICTS)))
    hist_buckets = {
        key: int(real_groups.filter(pl.col("first_verdict") == verdict).height)
        for verdict, key in BUCKET_KEYS.items()
    }
    post_real_groups = real_groups.filter(pl.col("post_pr_only"))
    hist_post_buckets = {
        key: int(post_real_groups.filter(pl.col("first_verdict") == verdict).height)
        for verdict, key in BUCKET_KEYS.items()
    }

    conflicting = sorted(
        groups_df.filter(pl.col("verdict_count") > 1)["group_id"].to_list(),
        key=_group_sort_key,
    )

    confirmed_total, confirmed_buckets, disputed_owner = _count_owner_confirmed(groups_df)
    real_owner_confirmed, _, _ = _count_owner_confirmed(real_groups)
    agent_assessed = int(real_groups.filter(~pl.col("has_owner_verdict")).height)
    owner_disputed_or_overruled = real_groups.height - real_owner_confirmed - agent_assessed
    confirmed_post_total, confirmed_post_buckets, _ = _count_owner_confirmed(
        groups_df.filter(pl.col("post_pr_only"))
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
            "distinct_buckets": {key: int(row[f"distinct_{key}"]) for key in BUCKET_ORDER},
            "unique_buckets": {key: int(row[f"unique_{key}"]) for key in BUCKET_ORDER},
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
        "agent_assessed_real_groups": agent_assessed,
        "owner_confirmed_real_groups": real_owner_confirmed,
        "owner_disputed_or_overruled_groups": owner_disputed_or_overruled,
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


def _scope_findings(
    scope_df: pl.DataFrame, pr_files: dict[int, str], findings_df: pl.DataFrame
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    pr_numbers = scope_df["pull_request"].to_list()
    observed_prs = sorted(pr for pr in pr_numbers if pr in pr_files)
    owed_prs = sorted(
        row["pull_request"]
        for row in scope_df.iter_rows(named=True)
        if row["pull_request"] >= FIRST_RECORDED_PR and not row["bot"] and not row["archive_only"]
    )
    owed_set = set(owed_prs)
    extra_exempt = sorted(pr for pr in observed_prs if pr not in owed_set)
    missing_prs = [pr for pr in owed_prs if pr not in pr_files]
    owed_observed = len(owed_prs) - len(missing_prs)
    if not observed_prs:
        return (
            {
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
            },
            None,
        )

    sub = findings_df.filter(pl.col("pull_request").is_in(observed_prs))
    non_empty_prs = set(sub["pull_request"].unique().to_list()) if not sub.is_empty() else set()
    empty_prs = sorted(pr for pr in observed_prs if pr not in non_empty_prs)
    summary = _summarize_findings_subset(sub, file_count=len(observed_prs))
    return (
        {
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
        },
        summary,
    )


def _matches(pattern: re.Pattern[str]) -> Callable[[Any], bool]:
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
SESSION_RE = re.compile(
    r"session_[A-Za-z0-9]{8,64}"
    r"|[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
)
MODEL_RE = re.compile(
    r"((claude|gpt|gemini|codex)-[a-z0-9.-]{1,40}|o[1-9](-[a-z0-9.-]{1,40})?)(\[1m\])?"
)
PROVENANCE_METHODS = frozenset({"github_api", "provider_receipt", "owner_attestation"})
PROVENANCE_ASSURANCES = frozenset({"verified", "declared", "disputed", "unknown"})
ATTEMPT_FIELDS: dict[str, Any] = {
    "schema_version": lambda v: type(v) is int and v == 1,
    "event_id": _is_uuid4,
    "event_type": lambda v: type(v) is str and v == "review_attempt",
    "captured_at": _is_utc_any,
    "classification": lambda v: type(v) is str and v in ("operational_metadata", "sanitized_history"),
    "expires_at": lambda v: v is None or _is_utc_any(v),
    "repository": lambda v: type(v) is str and v == "kuangche-james/uncharted-xo",
    "milestone": lambda v: v is None or _is_pos_int(v),
    "issue": lambda v: v is None or _is_pos_int(v),
    "pull_request": _is_pos_int,
    "head_sha": lambda v: v is None or _matches(SHA40_RE)(v),
    "assignment_id": _is_uuid4,
    "reviewer": lambda v: v is None or (type(v) is str and v in AGENTS),
    "primary_author": lambda v: v is None or (type(v) is str and v in (*AGENTS, "human")),
    "reviewer_contributed": lambda v: v is None or type(v) is bool,
    "attempt_id": _is_uuid4,
    "attempt_number": lambda v: v is None or _is_pos_int(v),
    "retry_of": lambda v: v is None or _is_uuid4(v),
    "trigger": lambda v: type(v) is str and v in ("automatic", "owner_started"),
    "execution_ref": lambda v: v is None or _matches(REFERENCE_RE)(v),
    "session_id": lambda v: v is None or _matches(SESSION_RE)(v),
    "environment": lambda v: v is None
    or (type(v) is str and v in ("github_actions", "cloud_session", "local")),
    "operator_id": lambda v: v is None or _is_uuid4(v),
    "model": lambda v: v is None or _matches(MODEL_RE)(v),
    "subscription_basis": lambda v: v is None
    or (type(v) is str and v in ("included", "not_included")),
    "started_at": lambda v: v is None or _is_utc_any(v),
    "ended_at": lambda v: v is None or _is_utc_any(v),
    "status": lambda v: type(v) is str and v in ATTEMPT_STATUSES,
    "major_findings": lambda v: v is None or _is_nonneg_int(v),
    "minor_findings": lambda v: v is None or _is_nonneg_int(v),
    "trivial_findings": lambda v: v is None or _is_nonneg_int(v),
    "input_tokens": lambda v: v is None or _is_nonneg_int(v),
    "cached_tokens": lambda v: v is None or _is_nonneg_int(v),
    "output_tokens": lambda v: v is None or _is_nonneg_int(v),
    "requests": lambda v: v is None or _is_nonneg_int(v),
    "quota_resets_at": lambda v: v is None or _is_utc_any(v),
    "provenance": lambda v: type(v) is dict and v.keys() == ATTEMPT_CLAIMS,
}


def _deadline_holds(row: dict[str, Any]) -> bool:
    expires = row["expires_at"]
    if row["classification"] == "sanitized_history":
        return expires is None
    if expires is None:
        return False
    lifetime = datetime.fromisoformat(expires) - datetime.fromisoformat(row["captured_at"])
    return timedelta(0) < lifetime <= timedelta(days=30)


def _provenance_is_disputed(row: dict[str, Any], field: str) -> bool:
    prov = row.get("provenance")
    if type(prov) is not dict:
        return False
    claim = prov.get(field)
    return type(claim) is dict and claim.get("assurance") == "disputed"


def _provenance_holds(field: str, value: Any, claim: Any) -> bool:
    if type(claim) is not dict or claim.keys() != ATTEMPT_PROVENANCE_KEYS:
        return False
    assurance = claim["assurance"]
    if type(assurance) is not str or assurance not in PROVENANCE_ASSURANCES:
        return False
    method = claim["method"]
    if method is not None and (type(method) is not str or method not in PROVENANCE_METHODS):
        return False
    ref = claim["reference"]
    if ref is not None and not _matches(REFERENCE_RE)(ref):
        return False
    verified_at = claim["verified_at"]
    if verified_at is not None and not _is_utc_any(verified_at):
        return False
    declared = claim["declared"]
    if declared is not None and not ATTEMPT_FIELDS[field](declared):
        return False
    evidence = [claim[key] is not None for key in ("method", "reference", "verified_at")]
    if assurance == "verified":
        return value is not None and declared in (None, value) and all(evidence)
    if assurance == "declared":
        return value is not None and declared == value and not any(evidence)
    if assurance == "disputed":
        return declared is not None and declared != value and all(evidence)
    return value is None and declared is None and not any(evidence)


def _check_attempt_rows(rows: list[dict[str, Any]], rel: str, pr_num: int) -> None:
    events: set[str] = set()
    settled: dict[tuple[str, str, str], Any] = {}
    attempts_by_id: dict[str, dict[str, Any]] = {}
    for line_no, row in enumerate(rows, 1):
        if row["pull_request"] != pr_num:
            raise ReviewReportError(f"{rel!r}:{line_no}: pull_request does not match filename")
        eid = row["event_id"]
        if eid in events:
            raise ReviewReportError(f"{rel!r}:{line_no}: repeated event_id")
        events.add(eid)
        for field, claim in row["provenance"].items():
            if (
                field in ("head_sha", "reviewer")
                and row[field] is None
                and not _provenance_is_disputed(row, field)
            ):
                raise ReviewReportError(f"{rel!r}:{line_no}: invalid {field}")
            if not _provenance_holds(field, row[field], claim):
                raise ReviewReportError(f"{rel!r}:{line_no}: invalid provenance of {field}")
        if not _deadline_holds(row):
            raise ReviewReportError(f"{rel!r}:{line_no}: invalid expires_at")
        started_at, ended_at = row["started_at"], row["ended_at"]
        if ended_at is not None and (
            row["status"] == "pending"
            or (
                started_at is not None
                and datetime.fromisoformat(ended_at) < datetime.fromisoformat(started_at)
            )
        ):
            raise ReviewReportError(f"{rel!r}:{line_no}: invalid ended_at")
        if row["reviewer"] is not None and row["reviewer"] == row["primary_author"]:
            if not (
                _provenance_is_disputed(row, "primary_author")
                or _provenance_is_disputed(row, "reviewer")
            ):
                raise ReviewReportError(f"{rel!r}:{line_no}: invalid reviewer")
            if row["reviewer_contributed"] is False:
                raise ReviewReportError(f"{rel!r}:{line_no}: invalid reviewer_contributed")
        attempts_by_id[row["attempt_id"]] = row
        for key, fields in (
            ("assignment_id", ("pull_request", "head_sha", "reviewer")),
            ("attempt_id", ("assignment_id", "attempt_number", "retry_of")),
        ):
            for field in fields:
                if field in ("head_sha", "reviewer") and _provenance_is_disputed(row, field):
                    continue
                known = settled.setdefault((key, row[key], field), row[field])
                if known != row[field]:
                    raise ReviewReportError(f"{rel!r}:{line_no}: conflicting {key}")
        attempt_num, retry_of = row["attempt_number"], row["retry_of"]
        if attempt_num is None:
            if row["status"] != "ambiguous" or retry_of is not None:
                raise ReviewReportError(f"{rel!r}:{line_no}: invalid attempt_number/retry_of")
        elif (attempt_num > 1) != (retry_of is not None):
            raise ReviewReportError(f"{rel!r}:{line_no}: invalid attempt_number/retry_of")
    for line_no, row in enumerate(rows, 1):
        retry_of = row["retry_of"]
        if retry_of is None:
            continue
        earlier = attempts_by_id.get(retry_of)
        if earlier is not None and (
            earlier["assignment_id"] != row["assignment_id"]
            or earlier["attempt_number"] not in (None, row["attempt_number"] - 1)
        ):
            raise ReviewReportError(f"{rel!r}:{line_no}: invalid retry_of target")


def _load_attempt_files(verified: dict[str, bytes]) -> tuple[dict[int, str], pl.DataFrame]:
    attempt_files: dict[int, str] = {}
    event_rows: list[dict[str, Any]] = []
    record_dirs = set(RECORD_DIRS.values())
    seen_events: set[str] = set()
    attempt_pr: dict[str, int] = {}
    assignment_pr: dict[str, int] = {}

    for rel in sorted(verified):
        posix = PurePosixPath(rel)
        if posix.parent.as_posix() not in record_dirs:
            continue
        pr_num = _parse_pr_filename(rel, posix.name, ".attempts.jsonl")
        if pr_num is None:
            continue
        if pr_num in attempt_files:
            raise ReviewReportError(f"{rel!r}: duplicate attempts file for PR {pr_num}")
        attempt_files[pr_num] = rel
        rows = _parse_jsonl(
            verified[rel],
            rel,
            ATTEMPT_FIELDS,
            require_trailing_newline=True,
            allow_extra=False,
        )
        _check_attempt_rows(rows, rel, pr_num)
        for row_index, row in enumerate(rows):
            eid = row["event_id"]
            if eid in seen_events:
                raise ReviewReportError(f"{rel!r}: cross-file duplicate event_id {eid!r}")
            seen_events.add(eid)
            aid = row["attempt_id"]
            if aid in attempt_pr and attempt_pr[aid] != pr_num:
                raise ReviewReportError(
                    f"{rel!r}: cross-file duplicate attempt_id {aid!r} (PR {attempt_pr[aid]} vs {pr_num})"
                )
            attempt_pr[aid] = pr_num
            asg = row["assignment_id"]
            if asg in assignment_pr and assignment_pr[asg] != pr_num:
                raise ReviewReportError(
                    f"{rel!r}: cross-file duplicate assignment_id {asg!r} (PR {assignment_pr[asg]} vs {pr_num})"
                )
            assignment_pr[asg] = pr_num
            status_disputed = _provenance_is_disputed(row, "status")
            event_rows.append(
                {
                    "pull_request": pr_num,
                    "source_file": rel,
                    "row_index": row_index,
                    "assignment_id": asg,
                    "attempt_id": aid,
                    "attempt_number": row["attempt_number"],
                    "retry_of": row["retry_of"],
                    "head_sha": row["head_sha"],
                    "head_sha_disputed": _provenance_is_disputed(row, "head_sha"),
                    "reviewer": row["reviewer"],
                    "reviewer_disputed": _provenance_is_disputed(row, "reviewer"),
                    "captured_at_dt": datetime.fromisoformat(row["captured_at"]),
                    "status": row["status"],
                    "status_disputed": status_disputed,
                    "status_rank": 2 if status_disputed else (0 if row["status"] == "pending" else 1),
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
        "head_sha_disputed": pl.Boolean,
        "reviewer": pl.String,
        "reviewer_disputed": pl.Boolean,
        "captured_at_dt": pl.Datetime(time_unit="us", time_zone="UTC"),
        "status": pl.String,
        "status_disputed": pl.Boolean,
        "status_rank": pl.Int64,
    }
    return attempt_files, pl.DataFrame(event_rows, schema=schema)


def _reduce_attempts_df(events_df: pl.DataFrame, final_heads: pl.DataFrame) -> pl.DataFrame:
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
        "status_disputed": pl.Boolean,
        "final_head_sha": pl.String,
        "is_retry": pl.Boolean,
        "on_final_head": pl.Boolean,
        "stale_kind": pl.String,
    }
    if events_df.is_empty():
        return pl.DataFrame([], schema=schema)

    ordered = events_df.sort(["pull_request", "captured_at_dt", "status_rank", "row_index"])
    reduced = (
        ordered.group_by("attempt_id", maintain_order=True)
        .agg(
            pl.col("pull_request").last(),
            pl.col("source_file").last(),
            pl.col("assignment_id").last(),
            pl.col("reviewer").filter(~pl.col("reviewer_disputed")).drop_nulls().last().alias("reviewer"),
            pl.col("head_sha").filter(~pl.col("head_sha_disputed")).drop_nulls().last().alias("head_sha"),
            pl.col("retry_of").last(),
            pl.when(pl.col("status_disputed").last())
            .then(pl.lit(None, dtype=pl.String))
            .otherwise(pl.col("status").last())
            .alias("final_status"),
            pl.col("status_disputed").last().alias("status_disputed"),
        )
        .join(final_heads, on="pull_request", how="left")
        .with_columns(
            pl.col("retry_of").is_not_null().alias("is_retry"),
            (pl.col("head_sha") == pl.col("final_head_sha")).fill_null(False).alias("on_final_head"),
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
    # A partial denominator could show 100% even with an unverifiable merge.
    heads_known = attempts_df["final_head_sha"].null_count() == 0
    completed_final_rows = attempts_df.filter(
        (pl.col("final_status") == "completed") & pl.col("on_final_head")
    )
    completed_final = int(completed_final_rows.height)
    completed_assignments_final = (
        int(completed_final_rows["assignment_id"].n_unique()) if completed_final else 0
    )
    timed_out = int(attempts_df.filter(pl.col("final_status") == "timed_out").height)
    disputed_status = int(attempts_df.filter(pl.col("status_disputed")).height)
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
        for status in NON_TERMINAL_OR_FAILED_STATUSES
    }
    return {
        "started": started,
        "retries": retries,
        "completed": completed,
        "completed_on_final_head": completed_final if heads_known else None,
        "timed_out": timed_out,
        "made_stale": made_stale if heads_known else None,
        "made_stale_superseded": superseded,
        "made_stale_invalidated_after_completion": invalidated if heads_known else None,
        "assignments_total": assignments_total,
        "assignments_final_head": assignments_final if heads_known else None,
        "disputed_status_attempts": disputed_status,
        "other_statuses": other,
        "final_head_completion_rate": (
            _rate(completed_assignments_final, assignments_final) if heads_known else _rate(None, None)
        ),
        "attempt_completion_rate": _rate(completed, started),
        "timeout_rate": _rate(timed_out, started),
        "stale_rate": _rate(made_stale, started) if heads_known else _rate(None, None),
    }


def _summarize_attempts(attempts_df: pl.DataFrame) -> dict[str, Any]:
    totals = _summarize_attempt_counts(attempts_df)
    unattributed = int(attempts_df.filter(pl.col("reviewer").is_null()).height)
    by_reviewer: list[dict[str, Any]] = []
    if not attempts_df.is_empty():
        reviewers = sorted(
            {rev for rev in attempts_df["reviewer"].to_list() if rev is not None}
        )
        for rev in reviewers:
            sub = attempts_df.filter(pl.col("reviewer") == rev)
            by_reviewer.append({"reviewer": rev, **_summarize_attempt_counts(sub)})
    return {**totals, "unattributed_reviewer_attempts": unattributed, "by_reviewer": by_reviewer}


def _scope_attempts(
    scope_df: pl.DataFrame, attempt_files: dict[int, str], attempts_df: pl.DataFrame
) -> dict[str, Any]:
    pr_numbers = scope_df["pull_request"].to_list()
    observed_prs = sorted(pr for pr in pr_numbers if pr in attempt_files)
    owed_prs = sorted(
        row["pull_request"]
        for row in scope_df.iter_rows(named=True)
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
            "unattributed_reviewer_attempts": None,
            "disputed_status_attempts": None,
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


def _split_defect_counts(
    detail: dict[str, Any] | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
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
                "owner_disputed_or_overruled_groups": None,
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
        "owner_disputed_or_overruled_groups": detail["owner_disputed_or_overruled_groups"],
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
    findings_block, detail = _scope_findings(frame, pr_files, findings_df)
    confirmed, historical = _split_defect_counts(detail)
    attempts_block = _scope_attempts(frame, attempt_files, attempts_df)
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


def _pub17_frame(pulls_df: pl.DataFrame) -> pl.DataFrame:
    return pulls_df.filter(
        pl.col("pull_request").is_in(list(M4_CODE_PRS)) & pl.col("m4_code")
    ).sort("elapsed_seconds", "pull_request")


def _m4_reference_cohorts(
    pub17: pl.DataFrame,
    pulls_df: pl.DataFrame,
    pr_files: dict[int, str],
    findings_df: pl.DataFrame,
) -> dict[str, Any]:
    std18 = pulls_df.filter(
        pl.col("pull_request").is_in(list(M4_STANDARDIZED_PRS)) & pl.col("m4_code")
    ).sort("elapsed_seconds", "pull_request")
    pub_stats = _delivery_quantiles(pub17, excluded_count=0, exclusions={})
    std_stats = _delivery_quantiles(std18, excluded_count=0, exclusions={})
    pub17_prs = pub17["pull_request"].to_list()
    if any(pr in pr_files for pr in pub17_prs):
        pub17_findings = _summarize_findings_subset(
            findings_df.filter(pl.col("pull_request").is_in(pub17_prs)),
            file_count=sum(1 for pr in pub17_prs if pr in pr_files),
        )
        coderabbit_pub17: int | None = next(
            (
                row["unique_buckets"]["real_code_bug"]
                for row in pub17_findings["by_review"]
                if row["reviewer"] == "coderabbit"
            ),
            0,
        )
    else:
        coderabbit_pub17 = None
    retro_df = findings_df.filter(pl.col("pull_request").is_in(list(M4_LEDGERS)))
    retro_summary = _summarize_findings_subset(retro_df, file_count=len(M4_LEDGERS))
    return {
        "published_17_code_prs": {
            "definition": "M4 code PRs in #147-#181 excluding bots, docs/, .agents/, .coderabbit.yaml",
            "count": pub_stats["population"],
            "pull_requests": pub17_prs,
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


def _build_trace(
    pub17: pl.DataFrame,
    pulls_df: pl.DataFrame,
    findings_df: pl.DataFrame,
    attempts_df: pl.DataFrame,
) -> dict[str, Any]:
    m4_prs = pulls_df.filter(pl.col("milestone") == 4)["pull_request"].to_list()
    m5_prs = pulls_df.filter(pl.col("milestone") == 5)["pull_request"].to_list()

    m5_attempts = attempts_df.filter(pl.col("pull_request").is_in(m5_prs))
    stale_df = m5_attempts.filter(pl.col("stale_kind").is_not_null()).sort(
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
    m4_findings = findings_df.filter(pl.col("pull_request").is_in(m4_prs))
    if not m4_findings.is_empty():
        ordered = m4_findings.sort("pull_request", "row_index")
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
        "m5_attempts_made_stale": {
            "count": None if m5_attempts["final_head_sha"].null_count() else len(stale_items),
            "items": stale_items,
        },
        "m4_owner_confirmed_defects": {"count": len(confirmed_items), "items": confirmed_items},
        "m4_published_17_code_median": {
            "count": len(sorted_prs),
            "median_seconds": med_s,
            "median_pr": mid_pr,
            "source_file": PULLS_PATH,
            "sorted_prs": sorted_prs,
        },
    }


def _collect_optional_gap_warnings(
    report: dict[str, Any], unresolved_prs: list[int] | None = None
) -> list[str]:
    warnings: list[str] = []
    unresolved_count = report["population"]["unresolved_milestones"]
    if unresolved_count > 0:
        detail = f": PR {_fmt_prs(unresolved_prs)}" if unresolved_prs else ""
        warnings.append(f"unresolved milestone PRs ({unresolved_count}){detail}")
    for ms in report["milestones"]:
        tag = f"M{ms['milestone']}"
        f_blk = ms["findings"]
        a_blk = ms["attempts"]
        if f_blk["missing_record_prs"]:
            warnings.append(f"{tag} missing finding records: PR {_fmt_prs(f_blk['missing_record_prs'])}")
        if f_blk["empty_record_prs"]:
            warnings.append(f"{tag} empty finding records: PR {_fmt_prs(f_blk['empty_record_prs'])}")
        if f_blk["extra_exempt_observed_prs"]:
            warnings.append(
                f"{tag} extra-exempt finding records: PR {_fmt_prs(f_blk['extra_exempt_observed_prs'])}"
            )
        if f_blk["conflicting_groups"]:
            warnings.append(
                f"{tag} conflicting finding groups: {','.join(f_blk['conflicting_groups'])}"
            )
        if f_blk["disputed_owner_groups"]:
            warnings.append(
                f"{tag} disputed owner groups: {','.join(f_blk['disputed_owner_groups'])}"
            )
        if a_blk["missing_record_prs"]:
            warnings.append(f"{tag} missing attempt records: PR {_fmt_prs(a_blk['missing_record_prs'])}")
        if a_blk["empty_record_prs"]:
            warnings.append(f"{tag} empty attempt records: PR {_fmt_prs(a_blk['empty_record_prs'])}")
        if a_blk["extra_exempt_observed_prs"]:
            warnings.append(
                f"{tag} extra-exempt attempt records: PR {_fmt_prs(a_blk['extra_exempt_observed_prs'])}"
            )
        if a_blk["unattributed_reviewer_attempts"]:
            warnings.append(
                f"{tag} attempts with unattributed reviewer: {a_blk['unattributed_reviewer_attempts']}"
            )
        if a_blk["disputed_status_attempts"]:
            warnings.append(
                f"{tag} attempts with disputed status: {a_blk['disputed_status_attempts']}"
            )
    for item in report["pending_cohorts"]:
        warnings.append(f"pending cohort {item['cohort_id']}: {item['coverage']}")
    warnings.extend(note for note in report["offline_pilot"] if " unavailable " in note)
    return warnings


# Receipts are optional, frozen observations, never inputs to the Polars metrics.
# Pin both separately. A missing or altered receipt must not discard native results.
PILOT_RECEIPTS = {
    "history": "943f6385899344107512e2b38610221a3a0cf04594a5ab5580e4dec666b3eaf9",
    "m6": "8544104e548feb0b503b75735915b9bd71615648b5fbd0d07ce8611979a2e7c8",
}


def _pilot_notes(root_fd: int, manifest_sha: str) -> list[str]:
    notes = []
    for cohort, digest in PILOT_RECEIPTS.items():
        name = f"promptfoo-{cohort}.json"
        try:
            data = _read_rel_bytes(root_fd, f"{EVIDENCE_DIR}/{name}")
            if hashlib.sha256(data).hexdigest() != digest:
                raise ReviewReportError("unverified receipt")
            receipt = json.loads(data)
            if cohort == "history" and receipt["snapshot"]["sha256"] != manifest_sha:
                raise ReviewReportError("different freeze")
        except ReviewReportError:
            notes.append(f"{cohort} unavailable (missing or mismatched receipt or snapshot).")
            continue
        summary = receipt["summary"]
        if cohort == "history":
            detail = (
                f"Known discrepancies in {', '.join(receipt['discrepancies'])}. "
                "No new detection beyond native checks and independent labels. "
                "Keep this [replay](promptfoo.md) advisory."
            )
        else:
            detail = (
                f"{summary['assigned']} of {summary['intake']} enrolled PRs assigned. "
                "Follow-up outcomes pending. The effect of hints remains unknown."
            )
        notes.append(
            f"[{cohort} v{receipt['snapshot']['version']}]({name}) with "
            f"{len(receipt['cases'])} comparisons and {len(receipt['controls'])} "
            f"separate controls. {detail}"
        )
    return notes


# Reference rows for the #256 freeze, captured with calculation 1.0.0 (#266).
# A correction to the evidence gets its own manifest and reference values.
FROZEN_MANIFEST_SHA = "02381a8421f0bcddea1b68bf4286207d941c544c6acc4f8d6cf106e70c924355"
ROW_REFERENCE = f"{EVIDENCE_DIR}/normalized.sha256"


def _check_rows(reference: bytes, **tables: pl.DataFrame) -> None:
    """Check every row, including duplicates, independently of Polars group order."""
    lines = reference.splitlines()
    if len(lines) != len(tables):
        raise ReviewReportError(f"{ROW_REFERENCE}: expected {len(tables)} tables")
    for line, (name, frame) in zip(lines, tables.items(), strict=True):
        rows = sorted(
            json.dumps(row, sort_keys=True, allow_nan=False, default=datetime.isoformat)
            for row in frame.iter_rows(named=True)
        )
        digest = hashlib.sha256("\n".join(rows).encode()).hexdigest()
        if line != f"{digest}  {name}".encode():
            raise ReviewReportError(f"{ROW_REFERENCE}: normalized {name} differ")


def build_report(root: Path) -> dict[str, Any]:
    """Validate #256's frozen evidence under root and compute the M6 report with Polars."""
    root_fd = _open_dir_nofollow(root, allow_root_symlink=True)
    try:
        manifest, manifest_sha = _load_manifest(root_fd)
        verified = _verify_manifest_files(root_fd, manifest)
        reference = (
            _read_rel_bytes(root_fd, ROW_REFERENCE, max_bytes=1024)
            if manifest_sha == FROZEN_MANIFEST_SHA else None
        )
        pilot = _pilot_notes(root_fd, manifest_sha)
    finally:
        os.close(root_fd)

    pulls_df, excluded_not_merged, unresolved_prs = _load_pulls_df(verified, manifest)
    pr_files, findings_df = _load_review_files(verified)
    attempt_files, events_df = _load_attempt_files(verified)
    attempts_df = _reduce_attempts_df(events_df, pulls_df.select("pull_request", "final_head_sha"))

    if reference is not None:
        _check_rows(
            reference,
            merges=pulls_df.drop("final_head_sha"),  # The frozen merges predate the head pins.
            findings=findings_df,
            events=events_df,
            attempts=attempts_df,
        )

    milestones_out: list[dict[str, Any]] = []
    for window in manifest["milestones"]:
        ms = window["milestone"]
        ms_df = pulls_df.filter(pl.col("milestone") == ms)
        findings_block, _ = _scope_findings(ms_df, pr_files, findings_df)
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
                "attempts": _scope_attempts(ms_df, attempt_files, attempts_df),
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
    m6_df = pulls_df.filter(pl.col("policy_id") == "m6_one_reviewer")
    if not m6_df.is_empty():
        policies_out.append(
            {
                "policy_id": "m6_one_reviewer",
                "description": "M6+ PRs under ADR-0007 one-reviewer policy",
                **_build_policy_or_cohort_entry(
                    m6_df, pr_files, findings_df, attempt_files, attempts_df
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

    pub17 = _pub17_frame(pulls_df)
    github = manifest["github"]
    report: dict[str, Any] = {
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
            "unresolved_milestones": len(unresolved_prs),
            "excluded_not_merged_to_main": excluded_not_merged,
        },
        "milestones": milestones_out,
        "policies": policies_out,
        "cohorts": cohorts_out,
        "offline_pilot": pilot,
        "pending_cohorts": [dict(item) for item in PENDING_COHORTS],
        "m4_reference_cohorts": _m4_reference_cohorts(pub17, pulls_df, pr_files, findings_df),
        "trace": _build_trace(pub17, pulls_df, findings_df, attempts_df),
        "warnings": [],
    }
    report["warnings"] = _collect_optional_gap_warnings(report, unresolved_prs)
    unknown_heads = attempts_df.filter(pl.col("final_head_sha").is_null())
    for pr in sorted(unknown_heads["pull_request"].unique()):
        report["warnings"].append(f"unknown merge head for PR {pr}")
    return report


def _fmt_val(value: Any) -> str:
    return "null" if value is None else str(value)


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


def _fmt_ids(ids: list[str]) -> str:
    return ",".join(ids) if ids else "none"


def _fmt_buckets(buckets: dict[str, int] | None) -> str:
    if buckets is None:
        return "null"
    return "/".join(str(buckets[key]) for key in BUCKET_ORDER)


def _md_row(cells: Sequence[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def _md_sep(count: int) -> str:
    return _md_row(["---"] * count)


def _fpr_scopes(report: dict[str, Any]) -> list[tuple[str, list[dict[str, Any]]]]:
    retro = report["m4_reference_cohorts"]["retro_27_ledgers"]
    return [
        ("M4_retro_27", retro["by_review"]),
        *[
            (f"M{ms['milestone']}", ms["findings"]["by_review"])
            for ms in report["milestones"]
            if ms["findings"]["by_review"]
        ],
    ]


def _attempt_reviewer_rows(report: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    rows: list[tuple[str, dict[str, Any]]] = []
    for ms in report["milestones"]:
        for rev in ms["attempts"]["by_reviewer"]:
            rows.append((f"M{ms['milestone']}", rev))
    return rows


def _worked_trace_bullets(trace: dict[str, Any]) -> list[str]:
    med = trace["m4_published_17_code_median"]
    conf = trace["m4_owner_confirmed_defects"]
    stale = trace["m5_attempts_made_stale"]
    return [
        (
            f"- m4_published_17_code_median: count={med['count']}, "
            f"median_seconds={_fmt_num(med['median_seconds'], 1)}, "
            f"median_pr={_fmt_num(med['median_pr'])}, source={med['source_file']}"
        ),
        f"- m4_owner_confirmed_defects: count={conf['count']}",
        f"- m5_attempts_made_stale: count={_fmt_num(stale['count'])}",
    ]


def _metadata_pairs(report: dict[str, Any]) -> list[tuple[str, str]]:
    manifest = report["manifest"]
    pop = report["population"]
    tol = report["tolerances"]
    return [
        ("schema_version", _fmt_val(report["schema_version"])),
        ("calculation_version", _fmt_val(report["calculation_version"])),
        ("quantile_method", _fmt_val(report["quantile_method"])),
        ("manifest_version", _fmt_val(manifest["version"])),
        ("manifest_file_count", _fmt_val(manifest["file_count"])),
        ("manifest_last_pull_request", _fmt_val(manifest["last_pull_request"])),
        ("manifest_main_at", _fmt_val(manifest["main_at"])),
        ("manifest_extracted_from", _fmt_val(manifest["extracted_from"])),
        ("manifest_extracted_to", _fmt_val(manifest["extracted_to"])),
        ("manifest_api_version", _fmt_val(manifest["api_version"])),
        ("manifest_sha256", _fmt_val(manifest["sha256"])),
        ("merged_to_main", _fmt_val(pop["merged_to_main"])),
        ("unresolved_milestones", _fmt_val(pop["unresolved_milestones"])),
        ("excluded_not_merged_to_main", _fmt_prs(pop["excluded_not_merged_to_main"])),
        ("tol_json_float_abs", _fmt_val(tol["json_float_abs"])),
        ("tol_markdown_seconds_abs", _fmt_val(tol["markdown_seconds_abs"])),
        ("tol_markdown_minutes_abs", _fmt_val(tol["markdown_minutes_abs"])),
        ("tol_markdown_rate_abs", _fmt_val(tol["markdown_rate_abs"])),
    ]


def _retro_pairs(retro: dict[str, Any]) -> list[tuple[str, str]]:
    return [
        ("retro_files", str(retro["files"])),
        ("retro_rows", str(retro["rows"])),
        ("retro_groups", str(retro["groups"])),
        ("retro_distinct_real", str(retro["distinct_historical_real_findings"])),
        ("retro_real_code_bugs", str(retro["historical_buckets"]["real_code_bug"])),
        ("retro_real_doc_errors", str(retro["historical_buckets"]["real_doc_error"])),
        ("retro_real_test_gaps", str(retro["historical_buckets"]["real_test_gap"])),
        ("retro_shared_real", str(retro["shared_real_groups"])),
        ("retro_conflicts", str(len(retro["conflicting_groups"]))),
        ("retro_conflicting_groups", _fmt_ids(retro["conflicting_groups"])),
        ("retro_disputed_owner_groups", _fmt_ids(retro["disputed_owner_groups"])),
        ("retro_confirmed_defects", str(retro["distinct_confirmed_defects"])),
        ("retro_raw_real_total", str(retro["raw_real_rows"]["total"])),
        ("retro_raw_real_agent", str(retro["raw_real_rows"]["agent"])),
        ("retro_raw_real_owner", str(retro["raw_real_rows"]["owner"])),
    ]


def render_markdown(report: dict[str, Any]) -> str:
    """Render the single Polars report object deterministically as Markdown."""
    lines: list[str] = [
        "# M6 Review & Delivery Report",
        "",
        "Generated from one Polars calculation (`analytics.review_report`) over the frozen M1–M5 evidence (#256).",
        "",
        "## Metadata",
        "",
        _md_row(HDR_METADATA),
        _md_sep(len(HDR_METADATA)),
        *[_md_row([k, v]) for k, v in _metadata_pairs(report)],
        "",
        "## Milestones",
        "",
        _md_row(HDR_MILESTONES),
        _md_sep(len(HDR_MILESTONES)),
    ]
    for row in report["milestones"]:
        all_m = row["delivery_time"]["all_merged"]
        f_blk = row["findings"]
        lines.append(
            _md_row(
                [
                    f"M{row['milestone']}",
                    str(row["population"]["merged_prs"]),
                    str(row["population"]["carried_over"]),
                    _fmt_num(all_m["median_seconds"], 1),
                    _fmt_num(all_m["median_minutes"], 2),
                    _fmt_num(all_m["p90_seconds"], 1),
                    _fmt_num(all_m["p90_minutes"], 2),
                    _fmt_rate(f_blk["completeness"]),
                    _fmt_num(f_blk["distinct_historical_real_findings"]),
                    _fmt_num(f_blk["distinct_confirmed_defects"]),
                    _fmt_prs(f_blk["missing_record_prs"]),
                    _fmt_prs(f_blk["empty_record_prs"]),
                    _fmt_prs(f_blk["extra_exempt_observed_prs"]),
                ]
            )
        )

    lines += ["", "## Milestone Population & Non-Docs Delivery", "", _md_row(HDR_MS_POP_NDNB), _md_sep(len(HDR_MS_POP_NDNB))]
    for row in report["milestones"]:
        pop = row["population"]
        ndnb = row["delivery_time"]["non_docs_non_bot"]
        lines.append(
            _md_row(
                [
                    f"M{row['milestone']}",
                    str(pop["bot"]),
                    str(pop["docs_only"]),
                    str(pop["archive_only"]),
                    str(pop["code_prs_m4_rule"]),
                    str(ndnb["population"]),
                    str(ndnb["excluded_count"]),
                    str(ndnb["exclusions"]["bot"]),
                    str(ndnb["exclusions"]["docs_only"]),
                    _fmt_num(ndnb["median_seconds"], 1),
                    _fmt_num(ndnb["median_minutes"], 2),
                    _fmt_num(ndnb["p90_seconds"], 1),
                    _fmt_num(ndnb["p90_minutes"], 2),
                ]
            )
        )

    lines += ["", "## Milestone Attempts & Rates", "", _md_row(HDR_MS_ATTEMPTS), _md_sep(len(HDR_MS_ATTEMPTS))]
    for row in report["milestones"]:
        att = row["attempts"]
        lines.append(
            _md_row(
                [
                    f"M{row['milestone']}",
                    _fmt_rate(att["completeness"]),
                    _fmt_prs(att["missing_record_prs"]),
                    _fmt_prs(att["empty_record_prs"]),
                    _fmt_prs(att["extra_exempt_observed_prs"]),
                    _fmt_num(att["started"]),
                    _fmt_num(att["retries"]),
                    _fmt_num(att["completed"]),
                    _fmt_num(att["completed_on_final_head"]),
                    _fmt_num(att["timed_out"]),
                    _fmt_num(att["made_stale"]),
                    _fmt_num(att["made_stale_superseded"]),
                    _fmt_num(att["made_stale_invalidated_after_completion"]),
                    _fmt_num(att["assignments_total"]),
                    _fmt_num(att["assignments_final_head"]),
                    _fmt_num(att["unattributed_reviewer_attempts"]),
                    _fmt_num(att["disputed_status_attempts"]),
                    _fmt_rate(att["final_head_completion_rate"]),
                    _fmt_rate(att["attempt_completion_rate"]),
                    _fmt_rate(att["timeout_rate"]),
                    _fmt_rate(att["stale_rate"]),
                ]
            )
        )

    m4_ref = report["m4_reference_cohorts"]
    pub17 = m4_ref["published_17_code_prs"]
    std18 = m4_ref["standardized_18_code_prs"]
    retro = m4_ref["retro_27_ledgers"]
    lines += [
        "",
        "## M4 Reference Cohorts",
        "",
        _md_row(HDR_M4_COHORTS),
        _md_sep(len(HDR_M4_COHORTS)),
        _md_row(
            [
                "published_17_code_prs",
                str(pub17["count"]),
                _fmt_num(pub17["median_seconds"], 1),
                _fmt_num(pub17["median_minutes"], 2),
                _fmt_num(pub17["p90_seconds"], 1),
                _fmt_num(pub17["p90_minutes"], 2),
                _fmt_num(pub17["published_median_minutes"]),
                _fmt_num(pub17["coderabbit_exclusive_bugs"]),
            ]
        ),
        _md_row(
            [
                "standardized_18_code_prs",
                str(std18["count"]),
                _fmt_num(std18["median_seconds"], 1),
                _fmt_num(std18["median_minutes"], 2),
                _fmt_num(std18["p90_seconds"], 1),
                _fmt_num(std18["p90_minutes"], 2),
                "null",
                "null",
            ]
        ),
        "",
        _md_row(HDR_M4_RETRO),
        _md_sep(len(HDR_M4_RETRO)),
        *[_md_row([k, v]) for k, v in _retro_pairs(retro)],
        "",
        "## Findings per Review",
        "",
        _md_row(HDR_FPR),
        _md_sep(len(HDR_FPR)),
    ]
    for scope, rows in _fpr_scopes(report):
        for rev in rows:
            ub = rev["unique_buckets"]
            lines.append(
                _md_row(
                    [
                        scope,
                        rev["reviewer"],
                        str(rev["distinct_real"]),
                        str(rev["unique_real"]),
                        str(rev["shared_real"]),
                        str(ub["real_code_bug"]),
                        str(ub["real_doc_error"]),
                        str(ub["real_test_gap"]),
                    ]
                )
            )

    lines += ["", "## Policies (never pooled)", "", _md_row(HDR_POLICIES), _md_sep(len(HDR_POLICIES))]
    for pol in report["policies"]:
        conf = pol["distinct_confirmed_defects"]
        hist = pol["distinct_historical_real_findings"]
        all_m = pol["delivery_time"]["all_merged"]
        lines.append(
            _md_row(
                [
                    pol["policy_id"],
                    str(pol["merged_prs"]),
                    _fmt_num(conf["all_stages"]),
                    _fmt_num(conf["post_pr_only"]),
                    _fmt_buckets(conf["buckets"]),
                    _fmt_buckets(conf["post_pr_buckets"]),
                    _fmt_num(hist["all_stages"]),
                    _fmt_num(hist["post_pr_only"]),
                    _fmt_buckets(hist["buckets"]),
                    _fmt_buckets(hist["post_pr_buckets"]),
                    _fmt_num(hist["agent_assessed_groups"]),
                    _fmt_num(hist["owner_confirmed_groups"]),
                    _fmt_num(hist["owner_disputed_or_overruled_groups"]),
                    _fmt_num(all_m["median_minutes"], 2),
                    _fmt_num(all_m["p90_minutes"], 2),
                    _fmt_rate(pol["findings"]["completeness"]),
                    _fmt_rate(pol["attempts"]["completeness"]),
                ]
            )
        )

    lines += ["", "## M5 Cohorts (#241)", "", _md_row(HDR_COHORTS), _md_sep(len(HDR_COHORTS))]
    for cohort in report["cohorts"]:
        conf = cohort["distinct_confirmed_defects"]
        hist = cohort["distinct_historical_real_findings"]
        att = cohort["attempts"]
        lines.append(
            _md_row(
                [
                    cohort["cohort_id"],
                    cohort["policy_id"],
                    _fmt_prs(cohort["pull_requests"]),
                    _fmt_num(conf["all_stages"]),
                    _fmt_num(conf["post_pr_only"]),
                    _fmt_num(hist["all_stages"]),
                    _fmt_num(hist["post_pr_only"]),
                    _fmt_rate(cohort["findings"]["completeness"]),
                    _fmt_rate(att["completeness"]),
                    _fmt_num(att["started"]),
                    _fmt_num(att["retries"]),
                    _fmt_num(att["completed"]),
                    _fmt_num(att["completed_on_final_head"]),
                    _fmt_num(att["timed_out"]),
                    _fmt_num(att["made_stale"]),
                    _fmt_rate(att["final_head_completion_rate"]),
                    _fmt_rate(att["timeout_rate"]),
                    _fmt_rate(att["stale_rate"]),
                ]
            )
        )

    lines += ["", "## Attempts by Reviewer", "", _md_row(HDR_ATT_BY_REV), _md_sep(len(HDR_ATT_BY_REV))]
    for scope, rev in _attempt_reviewer_rows(report):
        lines.append(
            _md_row(
                [
                    scope,
                    rev["reviewer"],
                    str(rev["started"]),
                    str(rev["retries"]),
                    str(rev["completed"]),
                    _fmt_num(rev["completed_on_final_head"]),
                    str(rev["timed_out"]),
                    _fmt_num(rev["made_stale"]),
                    str(rev["made_stale_superseded"]),
                    _fmt_num(rev["made_stale_invalidated_after_completion"]),
                    str(rev["disputed_status_attempts"]),
                    _fmt_rate(rev["final_head_completion_rate"]),
                    _fmt_rate(rev["timeout_rate"]),
                    _fmt_rate(rev["stale_rate"]),
                ]
            )
        )

    lines += ["", "## Pending Cohorts", "", _md_row(HDR_PENDING), _md_sep(len(HDR_PENDING))]
    for item in report["pending_cohorts"]:
        lines.append(
            _md_row(
                [
                    item["cohort_id"],
                    item["status"],
                    item["coverage"],
                    _fmt_num(item["distinct_confirmed_defects"]),
                    _fmt_num(item["distinct_historical_real_findings"]),
                ]
            )
        )

    lines += ["", "## Offline Promptfoo pilot (#355)", ""]
    lines.extend(f"- {note}" for note in report["offline_pilot"])

    trace = report["trace"]
    lines += ["", "## Worked Trace", "", *_worked_trace_bullets(trace), ""]
    lines += [_md_row(HDR_TRACE_CONF), _md_sep(len(HDR_TRACE_CONF))]
    for item in trace["m4_owner_confirmed_defects"]["items"]:
        lines.append(
            _md_row(
                [
                    str(item["pull_request"]),
                    item["group_id"],
                    item["verdict"],
                    _fmt_ids(item["owner_rows"]),
                    _fmt_ids(item["reviewers"]),
                    item["source_file"],
                ]
            )
        )
    lines += ["", _md_row(HDR_TRACE_STALE), _md_sep(len(HDR_TRACE_STALE))]
    for item in trace["m5_attempts_made_stale"]["items"]:
        lines.append(
            _md_row(
                [
                    str(item["pull_request"]),
                    _fmt_val(item["reviewer"]),
                    item["attempt_id"],
                    item["stale_kind"],
                    item["source_file"],
                ]
            )
        )

    lines += ["", "## Warnings & Optional Gaps", ""]
    if report["warnings"]:
        lines.extend(f"- {warning}" for warning in report["warnings"])
    else:
        lines.append("- none")

    return "\n".join(lines) + "\n"


def _parse_md_tables(md_text: str) -> tuple[dict[str, list[list[list[str]]]], list[str]]:
    """Parse Markdown `## Heading` sections into separate tables and ordered heading list."""
    sections: dict[str, list[list[list[str]]]] = {}
    headings: list[str] = []
    current: str | None = None
    in_table = False
    for raw_line in md_text.splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            current = line[3:].strip()
            headings.append(current)
            sections.setdefault(current, [])
            in_table = False
            continue
        if current is None:
            continue
        if line.startswith("|") and line.endswith("|"):
            cells = [cell.strip() for cell in line[1:-1].split("|")]
            if all(set(cell) <= {"-", ":", " "} and cell for cell in cells):
                continue
            if not in_table:
                sections[current].append([])
                in_table = True
            sections[current][-1].append(cells)
        else:
            in_table = False
    return sections, headings


def _section_bullets(md_text: str, heading: str) -> list[str]:
    bullets: list[str] = []
    in_section = False
    for raw_line in md_text.splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            in_section = line[3:].strip() == heading
            continue
        if in_section and line.startswith("- "):
            bullets.append(line)
    return bullets


def _check_table_header(
    mismatches: list[str],
    label: str,
    tables: list[list[list[str]]],
    index: int,
    expected_header: list[str],
) -> list[list[str]]:
    if index >= len(tables) or not tables[index]:
        mismatches.append(f"{label}: missing table in markdown")
        return []
    table = tables[index]
    if table[0] != expected_header:
        mismatches.append(f"{label}: header mismatch md={table[0]!r}")
    return table[1:]


def _index_rows(
    mismatches: list[str],
    label: str,
    rows: list[list[str]],
    expected_len: int,
    key_fn: Callable[[list[str]], Any],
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
    for key in sorted((key for key in indexed if key not in expected_keys), key=str):
        mismatches.append(f"{label}: unexpected extra row {key!r}")
    return indexed


def _check_ascii_int(
    mismatches: list[str], label: str, expected: int | None, actual: str
) -> None:
    if expected is None:
        if actual != "null":
            mismatches.append(f"{label}: json=null md={actual!r}")
        return
    if type(expected) is not int:
        mismatches.append(f"{label}: json={expected!r} is not an integer")
        return
    if ASCII_INT_RE.fullmatch(actual) is None:
        mismatches.append(f"{label}: json={expected} md={actual!r}")
        return
    parsed = int(actual)
    if parsed != expected:
        mismatches.append(f"{label}: json={expected} md={parsed}")


def _check_ascii_float(
    mismatches: list[str], label: str, expected: float | None, actual: str, tol: float
) -> None:
    if expected is None:
        if actual != "null":
            mismatches.append(f"{label}: json=null md={actual!r}")
        return
    if type(expected) not in (int, float) or not math.isfinite(expected):
        mismatches.append(f"{label}: json={expected!r} is not a finite number")
        return
    if ASCII_FLOAT_RE.fullmatch(actual) is None:
        mismatches.append(f"{label}: json={expected} md={actual!r}")
        return
    parsed = float(actual)
    if not math.isfinite(parsed) or abs(parsed - expected) > tol:
        mismatches.append(f"{label}: json={expected} md={parsed} (tol={tol})")


def _check_rate(
    mismatches: list[str], label: str, rate_obj: dict[str, Any], actual: str, tol: float
) -> None:
    num = rate_obj["numerator"]
    den = rate_obj["denominator"]
    rate = rate_obj["rate"]
    if num is None or den is None:
        if actual != "null":
            mismatches.append(f"{label}: json=null md={actual!r}")
        return
    if type(num) is not int or type(den) is not int:
        mismatches.append(f"{label}: json={num!r}/{den!r} are not integers")
        return
    match = ASCII_RATE_RE.fullmatch(actual)
    if not match:
        mismatches.append(f"{label}: json={num}/{den} ({rate}) md={actual!r}")
        return
    md_num, md_den, md_rate = int(match.group(1)), int(match.group(2)), match.group(3)
    if (md_num, md_den) != (num, den):
        mismatches.append(f"{label}: json={num}/{den} md={md_num}/{md_den}")
    _check_ascii_float(mismatches, f"{label}.rate", rate, md_rate, tol)


def _check_str(mismatches: list[str], label: str, expected: str, actual: str) -> None:
    if actual != expected:
        mismatches.append(f"{label}: json={expected!r} md={actual!r}")


def _check_exact_bullets(
    mismatches: list[str], label: str, expected: list[str], actual: list[str]
) -> None:
    if actual != expected:
        mismatches.append(f"{label}: bullet list differs (json={expected!r} md={actual!r})")


def _validated_tolerances(report: dict[str, Any]) -> tuple[float, float, float]:
    tol = report["tolerances"]
    if type(tol) is not dict or set(tol.keys()) != set(TOLERANCES.keys()):
        raise ValueError("tolerances keys do not match versioned TOLERANCES")
    for key, versioned in TOLERANCES.items():
        value = tol[key]
        if type(value) is int:
            if abs(value) >= 2**63:
                raise ValueError(f"invalid tolerance {key!r}")
            fval = float(value)
        elif type(value) is float:
            fval = value
        else:
            raise ValueError(f"invalid tolerance {key!r}")
        if not math.isfinite(fval) or fval < 0:
            raise ValueError(f"invalid tolerance {key!r}")
        if fval != versioned:
            raise ValueError(f"tolerance {key!r}={value!r} differs from versioned {versioned!r}")
    return (
        float(tol["markdown_seconds_abs"]),
        float(tol["markdown_minutes_abs"]),
        float(tol["markdown_rate_abs"]),
    )


def verify_report_agreement(json_text: str, md_text: str) -> list[str]:
    """Independently parse both JSON and Markdown outputs and return any mismatches."""
    try:
        report = _loads_strict(json_text)
    except (ValueError, RecursionError) as error:
        return [f"invalid report.json: {error}"]
    if type(report) is not dict:
        return ["invalid report.json: not an object"]
    try:
        tol_s, tol_m, tol_r = _validated_tolerances(report)
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        return [f"invalid report tolerances: {error}"]

    mismatches: list[str] = []
    try:
        tables_by_section, headings = _parse_md_tables(md_text)
        if headings != list(EXPECTED_SECTIONS):
            mismatches.append(
                f"Sections: expected {list(EXPECTED_SECTIONS)!r} md={headings!r}"
            )
        expected_table_counts = {
            "M4 Reference Cohorts": 2,
            "Worked Trace": 2,
            "Offline Promptfoo pilot (#355)": 0,
            "Warnings & Optional Gaps": 0,
        }
        for heading in EXPECTED_SECTIONS:
            want = expected_table_counts.get(heading, 1)
            got = len(tables_by_section.get(heading, []))
            if got != want:
                mismatches.append(f"Section {heading!r}: expected {want} table(s), found {got}")

        ms_nums = [ms["milestone"] for ms in report["milestones"]]
        if len(ms_nums) != len(set(ms_nums)):
            mismatches.append(f"Milestones: duplicate milestone numbers in JSON {ms_nums!r}")
        pol_ids = [pol["policy_id"] for pol in report["policies"]]
        if len(pol_ids) != len(set(pol_ids)):
            mismatches.append(f"Policies: duplicate policy_id in JSON {pol_ids!r}")
        coh_ids = [coh["cohort_id"] for coh in report["cohorts"]]
        if len(coh_ids) != len(set(coh_ids)):
            mismatches.append(f"Cohorts: duplicate cohort_id in JSON {coh_ids!r}")
        pend_ids = [item["cohort_id"] for item in report["pending_cohorts"]]
        if len(pend_ids) != len(set(pend_ids)):
            mismatches.append(f"Pending: duplicate cohort_id in JSON {pend_ids!r}")

        # Metadata (built inline so bugs in render helpers cannot pass self-check)
        manifest = report["manifest"]
        pop_root = report["population"]
        tol_json = report["tolerances"]
        meta_expected = [
            ("schema_version", _fmt_val(report["schema_version"])),
            ("calculation_version", _fmt_val(report["calculation_version"])),
            ("quantile_method", _fmt_val(report["quantile_method"])),
            ("manifest_version", _fmt_val(manifest["version"])),
            ("manifest_file_count", _fmt_val(manifest["file_count"])),
            ("manifest_last_pull_request", _fmt_val(manifest["last_pull_request"])),
            ("manifest_main_at", _fmt_val(manifest["main_at"])),
            ("manifest_extracted_from", _fmt_val(manifest["extracted_from"])),
            ("manifest_extracted_to", _fmt_val(manifest["extracted_to"])),
            ("manifest_api_version", _fmt_val(manifest["api_version"])),
            ("manifest_sha256", _fmt_val(manifest["sha256"])),
            ("merged_to_main", _fmt_val(pop_root["merged_to_main"])),
            ("unresolved_milestones", _fmt_val(pop_root["unresolved_milestones"])),
            ("excluded_not_merged_to_main", _fmt_prs(pop_root["excluded_not_merged_to_main"])),
            ("tol_json_float_abs", _fmt_val(tol_json["json_float_abs"])),
            ("tol_markdown_seconds_abs", _fmt_val(tol_json["markdown_seconds_abs"])),
            ("tol_markdown_minutes_abs", _fmt_val(tol_json["markdown_minutes_abs"])),
            ("tol_markdown_rate_abs", _fmt_val(tol_json["markdown_rate_abs"])),
        ]
        meta_data = _check_table_header(
            mismatches, "Metadata", tables_by_section.get("Metadata", []), 0, HDR_METADATA
        )
        meta = _index_rows(
            mismatches, "Metadata", meta_data, 2, lambda r: r[0], {k for k, _ in meta_expected}
        )
        for key, expected in meta_expected:
            row = meta.get(key)
            if row is None:
                mismatches.append(f"Metadata.{key}: missing row in markdown")
            else:
                _check_str(mismatches, f"Metadata.{key}", expected, row[1])

        # Milestones
        ms_keys = {f"M{ms['milestone']}" for ms in report["milestones"]}
        ms_data = _check_table_header(
            mismatches, "Milestones", tables_by_section.get("Milestones", []), 0, HDR_MILESTONES
        )
        ms_rows = _index_rows(mismatches, "Milestones", ms_data, len(HDR_MILESTONES), lambda r: r[0], ms_keys)
        for ms in report["milestones"]:
            key = f"M{ms['milestone']}"
            row = ms_rows.get(key)
            if row is None:
                mismatches.append(f"Milestones.{key}: missing row in markdown")
                continue
            all_m = ms["delivery_time"]["all_merged"]
            f_blk = ms["findings"]
            _check_ascii_int(mismatches, f"Milestones.{key}.merged", ms["population"]["merged_prs"], row[1])
            _check_ascii_int(mismatches, f"Milestones.{key}.carried", ms["population"]["carried_over"], row[2])
            _check_ascii_float(mismatches, f"Milestones.{key}.median_s", all_m["median_seconds"], row[3], tol_s)
            _check_ascii_float(mismatches, f"Milestones.{key}.median_m", all_m["median_minutes"], row[4], tol_m)
            _check_ascii_float(mismatches, f"Milestones.{key}.p90_s", all_m["p90_seconds"], row[5], tol_s)
            _check_ascii_float(mismatches, f"Milestones.{key}.p90_m", all_m["p90_minutes"], row[6], tol_m)
            _check_rate(mismatches, f"Milestones.{key}.finding_comp", f_blk["completeness"], row[7], tol_r)
            _check_ascii_int(mismatches, f"Milestones.{key}.hist_real", f_blk["distinct_historical_real_findings"], row[8])
            _check_ascii_int(mismatches, f"Milestones.{key}.confirmed", f_blk["distinct_confirmed_defects"], row[9])
            _check_str(mismatches, f"Milestones.{key}.missing_f", _fmt_prs(f_blk["missing_record_prs"]), row[10])
            _check_str(mismatches, f"Milestones.{key}.empty_f", _fmt_prs(f_blk["empty_record_prs"]), row[11])
            _check_str(mismatches, f"Milestones.{key}.extra_f", _fmt_prs(f_blk["extra_exempt_observed_prs"]), row[12])

        # Milestone Population & Non-Docs Delivery
        pop_data = _check_table_header(
            mismatches,
            "MilestonePopNDNB",
            tables_by_section.get("Milestone Population & Non-Docs Delivery", []),
            0,
            HDR_MS_POP_NDNB,
        )
        pop_rows = _index_rows(mismatches, "MilestonePopNDNB", pop_data, len(HDR_MS_POP_NDNB), lambda r: r[0], ms_keys)
        for ms in report["milestones"]:
            key = f"M{ms['milestone']}"
            row = pop_rows.get(key)
            if row is None:
                mismatches.append(f"MilestonePopNDNB.{key}: missing row in markdown")
                continue
            pop = ms["population"]
            ndnb = ms["delivery_time"]["non_docs_non_bot"]
            _check_ascii_int(mismatches, f"MilestonePopNDNB.{key}.bot", pop["bot"], row[1])
            _check_ascii_int(mismatches, f"MilestonePopNDNB.{key}.docs_only", pop["docs_only"], row[2])
            _check_ascii_int(mismatches, f"MilestonePopNDNB.{key}.archive_only", pop["archive_only"], row[3])
            _check_ascii_int(mismatches, f"MilestonePopNDNB.{key}.code_m4", pop["code_prs_m4_rule"], row[4])
            _check_ascii_int(mismatches, f"MilestonePopNDNB.{key}.ndnb_pop", ndnb["population"], row[5])
            _check_ascii_int(mismatches, f"MilestonePopNDNB.{key}.ndnb_excl", ndnb["excluded_count"], row[6])
            _check_ascii_int(mismatches, f"MilestonePopNDNB.{key}.bot_excl", ndnb["exclusions"]["bot"], row[7])
            _check_ascii_int(mismatches, f"MilestonePopNDNB.{key}.docs_excl", ndnb["exclusions"]["docs_only"], row[8])
            _check_ascii_float(mismatches, f"MilestonePopNDNB.{key}.median_s", ndnb["median_seconds"], row[9], tol_s)
            _check_ascii_float(mismatches, f"MilestonePopNDNB.{key}.median_m", ndnb["median_minutes"], row[10], tol_m)
            _check_ascii_float(mismatches, f"MilestonePopNDNB.{key}.p90_s", ndnb["p90_seconds"], row[11], tol_s)
            _check_ascii_float(mismatches, f"MilestonePopNDNB.{key}.p90_m", ndnb["p90_minutes"], row[12], tol_m)

        # Milestone Attempts & Rates
        att_data = _check_table_header(
            mismatches,
            "MilestoneAttempts",
            tables_by_section.get("Milestone Attempts & Rates", []),
            0,
            HDR_MS_ATTEMPTS,
        )
        att_rows = _index_rows(mismatches, "MilestoneAttempts", att_data, len(HDR_MS_ATTEMPTS), lambda r: r[0], ms_keys)
        for ms in report["milestones"]:
            key = f"M{ms['milestone']}"
            row = att_rows.get(key)
            if row is None:
                mismatches.append(f"MilestoneAttempts.{key}: missing row in markdown")
                continue
            att = ms["attempts"]
            _check_rate(mismatches, f"MilestoneAttempts.{key}.comp", att["completeness"], row[1], tol_r)
            _check_str(mismatches, f"MilestoneAttempts.{key}.missing", _fmt_prs(att["missing_record_prs"]), row[2])
            _check_str(mismatches, f"MilestoneAttempts.{key}.empty", _fmt_prs(att["empty_record_prs"]), row[3])
            _check_str(mismatches, f"MilestoneAttempts.{key}.extra", _fmt_prs(att["extra_exempt_observed_prs"]), row[4])
            _check_ascii_int(mismatches, f"MilestoneAttempts.{key}.started", att["started"], row[5])
            _check_ascii_int(mismatches, f"MilestoneAttempts.{key}.retries", att["retries"], row[6])
            _check_ascii_int(mismatches, f"MilestoneAttempts.{key}.completed", att["completed"], row[7])
            _check_ascii_int(mismatches, f"MilestoneAttempts.{key}.completed_final", att["completed_on_final_head"], row[8])
            _check_ascii_int(mismatches, f"MilestoneAttempts.{key}.timed_out", att["timed_out"], row[9])
            _check_ascii_int(mismatches, f"MilestoneAttempts.{key}.made_stale", att["made_stale"], row[10])
            _check_ascii_int(mismatches, f"MilestoneAttempts.{key}.superseded", att["made_stale_superseded"], row[11])
            _check_ascii_int(mismatches, f"MilestoneAttempts.{key}.invalidated", att["made_stale_invalidated_after_completion"], row[12])
            _check_ascii_int(mismatches, f"MilestoneAttempts.{key}.asg_total", att["assignments_total"], row[13])
            _check_ascii_int(mismatches, f"MilestoneAttempts.{key}.asg_final", att["assignments_final_head"], row[14])
            _check_ascii_int(mismatches, f"MilestoneAttempts.{key}.unattr", att["unattributed_reviewer_attempts"], row[15])
            _check_ascii_int(mismatches, f"MilestoneAttempts.{key}.disputed_status", att["disputed_status_attempts"], row[16])
            _check_rate(mismatches, f"MilestoneAttempts.{key}.final_rate", att["final_head_completion_rate"], row[17], tol_r)
            _check_rate(mismatches, f"MilestoneAttempts.{key}.att_rate", att["attempt_completion_rate"], row[18], tol_r)
            _check_rate(mismatches, f"MilestoneAttempts.{key}.to_rate", att["timeout_rate"], row[19], tol_r)
            _check_rate(mismatches, f"MilestoneAttempts.{key}.stale_rate", att["stale_rate"], row[20], tol_r)

        # M4 Reference Cohorts (2 tables)
        m4_tables = tables_by_section.get("M4 Reference Cohorts", [])
        if len(m4_tables) != 2:
            mismatches.append(f"M4: expected 2 tables, found {len(m4_tables)}")
        m4_ref = report["m4_reference_cohorts"]
        m4_t1_data = _check_table_header(mismatches, "M4.cohorts", m4_tables, 0, HDR_M4_COHORTS)
        m4_t1 = _index_rows(
            mismatches,
            "M4.cohorts",
            m4_t1_data,
            len(HDR_M4_COHORTS),
            lambda r: r[0],
            {"published_17_code_prs", "standardized_18_code_prs"},
        )
        for name, pub_min, cr_bugs in (
            (
                "published_17_code_prs",
                m4_ref["published_17_code_prs"]["published_median_minutes"],
                m4_ref["published_17_code_prs"]["coderabbit_exclusive_bugs"],
            ),
            ("standardized_18_code_prs", None, None),
        ):
            obj = m4_ref[name]
            row = m4_t1.get(name)
            if row is None:
                mismatches.append(f"M4.{name}: missing row in markdown")
                continue
            _check_ascii_int(mismatches, f"M4.{name}.count", obj["count"], row[1])
            _check_ascii_float(mismatches, f"M4.{name}.median_s", obj["median_seconds"], row[2], tol_s)
            _check_ascii_float(mismatches, f"M4.{name}.median_m", obj["median_minutes"], row[3], tol_m)
            _check_ascii_float(mismatches, f"M4.{name}.p90_s", obj["p90_seconds"], row[4], tol_s)
            _check_ascii_float(mismatches, f"M4.{name}.p90_m", obj["p90_minutes"], row[5], tol_m)
            _check_ascii_int(mismatches, f"M4.{name}.published_m", pub_min, row[6])
            _check_ascii_int(mismatches, f"M4.{name}.cr_bugs", cr_bugs, row[7])

        retro_json = m4_ref["retro_27_ledgers"]
        retro_expected = [
            ("retro_files", str(retro_json["files"])),
            ("retro_rows", str(retro_json["rows"])),
            ("retro_groups", str(retro_json["groups"])),
            ("retro_distinct_real", str(retro_json["distinct_historical_real_findings"])),
            ("retro_real_code_bugs", str(retro_json["historical_buckets"]["real_code_bug"])),
            ("retro_real_doc_errors", str(retro_json["historical_buckets"]["real_doc_error"])),
            ("retro_real_test_gaps", str(retro_json["historical_buckets"]["real_test_gap"])),
            ("retro_shared_real", str(retro_json["shared_real_groups"])),
            ("retro_conflicts", str(len(retro_json["conflicting_groups"]))),
            ("retro_conflicting_groups", _fmt_ids(retro_json["conflicting_groups"])),
            ("retro_disputed_owner_groups", _fmt_ids(retro_json["disputed_owner_groups"])),
            ("retro_confirmed_defects", str(retro_json["distinct_confirmed_defects"])),
            ("retro_raw_real_total", str(retro_json["raw_real_rows"]["total"])),
            ("retro_raw_real_agent", str(retro_json["raw_real_rows"]["agent"])),
            ("retro_raw_real_owner", str(retro_json["raw_real_rows"]["owner"])),
        ]
        m4_kv_data = _check_table_header(mismatches, "M4.retro", m4_tables, 1, HDR_M4_RETRO)
        m4_kv = _index_rows(
            mismatches, "M4.retro", m4_kv_data, 2, lambda r: r[0], {k for k, _ in retro_expected}
        )
        for key, expected in retro_expected:
            row = m4_kv.get(key)
            if row is None:
                mismatches.append(f"M4.{key}: missing row in markdown")
            else:
                _check_str(mismatches, f"M4.{key}", expected, row[1])

        # Findings per Review
        expected_fpr = [
            ("M4_retro_27", rev)
            for rev in report["m4_reference_cohorts"]["retro_27_ledgers"]["by_review"]
        ] + [
            (f"M{ms['milestone']}", rev)
            for ms in report["milestones"]
            for rev in ms["findings"]["by_review"]
        ]
        fpr_data = _check_table_header(
            mismatches, "FindingsPerReview", tables_by_section.get("Findings per Review", []), 0, HDR_FPR
        )
        fpr_rows = _index_rows(
            mismatches,
            "FindingsPerReview",
            fpr_data,
            len(HDR_FPR),
            lambda r: (r[0], r[1]),
            {(scope, rev["reviewer"]) for scope, rev in expected_fpr},
        )
        for scope, rev in expected_fpr:
            row = fpr_rows.get((scope, rev["reviewer"]))
            label = f"FindingsPerReview.{scope}.{rev['reviewer']}"
            if row is None:
                mismatches.append(f"{label}: missing row in markdown")
                continue
            ub = rev["unique_buckets"]
            _check_ascii_int(mismatches, f"{label}.distinct_real", rev["distinct_real"], row[2])
            _check_ascii_int(mismatches, f"{label}.unique_real", rev["unique_real"], row[3])
            _check_ascii_int(mismatches, f"{label}.shared_real", rev["shared_real"], row[4])
            _check_ascii_int(mismatches, f"{label}.unique_code", ub["real_code_bug"], row[5])
            _check_ascii_int(mismatches, f"{label}.unique_doc", ub["real_doc_error"], row[6])
            _check_ascii_int(mismatches, f"{label}.unique_test", ub["real_test_gap"], row[7])

        # Policies
        pol_data = _check_table_header(
            mismatches, "Policies", tables_by_section.get("Policies (never pooled)", []), 0, HDR_POLICIES
        )
        pol_rows = _index_rows(
            mismatches,
            "Policies",
            pol_data,
            len(HDR_POLICIES),
            lambda r: r[0],
            {pol["policy_id"] for pol in report["policies"]},
        )
        for pol in report["policies"]:
            pid = pol["policy_id"]
            row = pol_rows.get(pid)
            if row is None:
                mismatches.append(f"Policies.{pid}: missing row in markdown")
                continue
            conf = pol["distinct_confirmed_defects"]
            hist = pol["distinct_historical_real_findings"]
            all_m = pol["delivery_time"]["all_merged"]
            _check_ascii_int(mismatches, f"Policies.{pid}.merged", pol["merged_prs"], row[1])
            _check_ascii_int(mismatches, f"Policies.{pid}.conf_all", conf["all_stages"], row[2])
            _check_ascii_int(mismatches, f"Policies.{pid}.conf_post", conf["post_pr_only"], row[3])
            _check_str(mismatches, f"Policies.{pid}.conf_buckets", _fmt_buckets(conf["buckets"]), row[4])
            _check_str(mismatches, f"Policies.{pid}.conf_post_buckets", _fmt_buckets(conf["post_pr_buckets"]), row[5])
            _check_ascii_int(mismatches, f"Policies.{pid}.hist_all", hist["all_stages"], row[6])
            _check_ascii_int(mismatches, f"Policies.{pid}.hist_post", hist["post_pr_only"], row[7])
            _check_str(mismatches, f"Policies.{pid}.hist_buckets", _fmt_buckets(hist["buckets"]), row[8])
            _check_str(mismatches, f"Policies.{pid}.hist_post_buckets", _fmt_buckets(hist["post_pr_buckets"]), row[9])
            _check_ascii_int(mismatches, f"Policies.{pid}.agent_groups", hist["agent_assessed_groups"], row[10])
            _check_ascii_int(mismatches, f"Policies.{pid}.owner_groups", hist["owner_confirmed_groups"], row[11])
            _check_ascii_int(
                mismatches,
                f"Policies.{pid}.owner_disputed_overruled",
                hist["owner_disputed_or_overruled_groups"],
                row[12],
            )
            _check_ascii_float(mismatches, f"Policies.{pid}.median_m", all_m["median_minutes"], row[13], tol_m)
            _check_ascii_float(mismatches, f"Policies.{pid}.p90_m", all_m["p90_minutes"], row[14], tol_m)
            _check_rate(mismatches, f"Policies.{pid}.finding_comp", pol["findings"]["completeness"], row[15], tol_r)
            _check_rate(mismatches, f"Policies.{pid}.attempt_comp", pol["attempts"]["completeness"], row[16], tol_r)

        # Cohorts
        coh_data = _check_table_header(
            mismatches, "Cohorts", tables_by_section.get("M5 Cohorts (#241)", []), 0, HDR_COHORTS
        )
        coh_rows = _index_rows(
            mismatches,
            "Cohorts",
            coh_data,
            len(HDR_COHORTS),
            lambda r: r[0],
            {cohort["cohort_id"] for cohort in report["cohorts"]},
        )
        for cohort in report["cohorts"]:
            cid = cohort["cohort_id"]
            row = coh_rows.get(cid)
            if row is None:
                mismatches.append(f"Cohorts.{cid}: missing row in markdown")
                continue
            conf = cohort["distinct_confirmed_defects"]
            hist = cohort["distinct_historical_real_findings"]
            att = cohort["attempts"]
            _check_str(mismatches, f"Cohorts.{cid}.policy_id", cohort["policy_id"], row[1])
            _check_str(mismatches, f"Cohorts.{cid}.prs", _fmt_prs(cohort["pull_requests"]), row[2])
            _check_ascii_int(mismatches, f"Cohorts.{cid}.conf_all", conf["all_stages"], row[3])
            _check_ascii_int(mismatches, f"Cohorts.{cid}.conf_post", conf["post_pr_only"], row[4])
            _check_ascii_int(mismatches, f"Cohorts.{cid}.hist_all", hist["all_stages"], row[5])
            _check_ascii_int(mismatches, f"Cohorts.{cid}.hist_post", hist["post_pr_only"], row[6])
            _check_rate(mismatches, f"Cohorts.{cid}.finding_comp", cohort["findings"]["completeness"], row[7], tol_r)
            _check_rate(mismatches, f"Cohorts.{cid}.attempt_comp", att["completeness"], row[8], tol_r)
            _check_ascii_int(mismatches, f"Cohorts.{cid}.started", att["started"], row[9])
            _check_ascii_int(mismatches, f"Cohorts.{cid}.retries", att["retries"], row[10])
            _check_ascii_int(mismatches, f"Cohorts.{cid}.completed", att["completed"], row[11])
            _check_ascii_int(mismatches, f"Cohorts.{cid}.completed_final", att["completed_on_final_head"], row[12])
            _check_ascii_int(mismatches, f"Cohorts.{cid}.timed_out", att["timed_out"], row[13])
            _check_ascii_int(mismatches, f"Cohorts.{cid}.made_stale", att["made_stale"], row[14])
            _check_rate(mismatches, f"Cohorts.{cid}.final_rate", att["final_head_completion_rate"], row[15], tol_r)
            _check_rate(mismatches, f"Cohorts.{cid}.to_rate", att["timeout_rate"], row[16], tol_r)
            _check_rate(mismatches, f"Cohorts.{cid}.stale_rate", att["stale_rate"], row[17], tol_r)

        # Attempts by Reviewer (all milestones with attempts)
        expected_att_rev = [
            (f"M{ms['milestone']}", rev)
            for ms in report["milestones"]
            for rev in ms["attempts"]["by_reviewer"]
        ]
        att_rev_data = _check_table_header(
            mismatches,
            "AttemptsByReviewer",
            tables_by_section.get("Attempts by Reviewer", []),
            0,
            HDR_ATT_BY_REV,
        )
        att_rev_rows = _index_rows(
            mismatches,
            "AttemptsByReviewer",
            att_rev_data,
            len(HDR_ATT_BY_REV),
            lambda r: (r[0], r[1]),
            {(scope, rev["reviewer"]) for scope, rev in expected_att_rev},
        )
        for scope, rev in expected_att_rev:
            label = f"AttemptsByReviewer.{scope}.{rev['reviewer']}"
            row = att_rev_rows.get((scope, rev["reviewer"]))
            if row is None:
                mismatches.append(f"{label}: missing row in markdown")
                continue
            _check_ascii_int(mismatches, f"{label}.started", rev["started"], row[2])
            _check_ascii_int(mismatches, f"{label}.retries", rev["retries"], row[3])
            _check_ascii_int(mismatches, f"{label}.completed", rev["completed"], row[4])
            _check_ascii_int(mismatches, f"{label}.completed_final", rev["completed_on_final_head"], row[5])
            _check_ascii_int(mismatches, f"{label}.timed_out", rev["timed_out"], row[6])
            _check_ascii_int(mismatches, f"{label}.made_stale", rev["made_stale"], row[7])
            _check_ascii_int(mismatches, f"{label}.superseded", rev["made_stale_superseded"], row[8])
            _check_ascii_int(
                mismatches, f"{label}.invalidated", rev["made_stale_invalidated_after_completion"], row[9]
            )
            _check_ascii_int(mismatches, f"{label}.disputed_status", rev["disputed_status_attempts"], row[10])
            _check_rate(mismatches, f"{label}.final_rate", rev["final_head_completion_rate"], row[11], tol_r)
            _check_rate(mismatches, f"{label}.to_rate", rev["timeout_rate"], row[12], tol_r)
            _check_rate(mismatches, f"{label}.stale_rate", rev["stale_rate"], row[13], tol_r)

        # Pending Cohorts
        pend_data = _check_table_header(
            mismatches, "Pending", tables_by_section.get("Pending Cohorts", []), 0, HDR_PENDING
        )
        pend_rows = _index_rows(
            mismatches,
            "Pending",
            pend_data,
            len(HDR_PENDING),
            lambda r: r[0],
            {item["cohort_id"] for item in report["pending_cohorts"]},
        )
        for item in report["pending_cohorts"]:
            cid = item["cohort_id"]
            row = pend_rows.get(cid)
            if row is None:
                mismatches.append(f"Pending.{cid}: missing row in markdown")
                continue
            _check_str(mismatches, f"Pending.{cid}.status", item["status"], row[1])
            _check_str(mismatches, f"Pending.{cid}.coverage", item["coverage"], row[2])
            _check_ascii_int(mismatches, f"Pending.{cid}.confirmed", item["distinct_confirmed_defects"], row[3])
            _check_ascii_int(
                mismatches, f"Pending.{cid}.hist", item["distinct_historical_real_findings"], row[4]
            )

        _check_exact_bullets(
            mismatches, "Offline pilot", ["- " + row for row in report["offline_pilot"]],
            _section_bullets(md_text, "Offline Promptfoo pilot (#355)"),
        )
        # Worked Trace (inline bullets + count==len checks + confirmed table + stale table)
        trace = report["trace"]
        med_tr = trace["m4_published_17_code_median"]
        conf_tr = trace["m4_owner_confirmed_defects"]
        stale_tr = trace["m5_attempts_made_stale"]
        conf_items = conf_tr["items"]
        stale_items = stale_tr["items"]
        if conf_tr["count"] != len(conf_items):
            mismatches.append(
                f"WorkedTrace.confirmed.count: count={conf_tr['count']} len={len(conf_items)}"
            )
        # With no M5 records the trace is empty. With an unverified merge
        # it lists known stale attempts but cannot give a complete total.
        m5_total = next(
            (m["attempts"]["made_stale"] for m in report["milestones"]
             if m["milestone"] == 5 and m["attempts"]["observed_files"]),
            0,
        )
        if stale_tr["count"] != m5_total or (m5_total is not None and m5_total != len(stale_items)):
            mismatches.append(
                f"WorkedTrace.stale.count: count={stale_tr['count']} M5={m5_total} len={len(stale_items)}"
            )
        if med_tr["count"] != len(med_tr["sorted_prs"]):
            mismatches.append(
                f"WorkedTrace.median.count: count={med_tr['count']} len={len(med_tr['sorted_prs'])}"
            )
        expected_trace_bullets = [
            (
                f"- m4_published_17_code_median: count={med_tr['count']}, "
                f"median_seconds={_fmt_num(med_tr['median_seconds'], 1)}, "
                f"median_pr={_fmt_num(med_tr['median_pr'])}, source={med_tr['source_file']}"
            ),
            f"- m4_owner_confirmed_defects: count={conf_tr['count']}",
            f"- m5_attempts_made_stale: count={_fmt_num(stale_tr['count'])}",
        ]
        _check_exact_bullets(
            mismatches,
            "WorkedTrace.bullets",
            expected_trace_bullets,
            _section_bullets(md_text, "Worked Trace"),
        )
        trace_tables = tables_by_section.get("Worked Trace", [])
        if len(trace_tables) != 2:
            mismatches.append(f"WorkedTrace: expected 2 tables, found {len(trace_tables)}")

        conf_data = _check_table_header(mismatches, "WorkedTrace.confirmed", trace_tables, 0, HDR_TRACE_CONF)
        by_pr_group = _index_rows(
            mismatches,
            "WorkedTrace.confirmed",
            conf_data,
            len(HDR_TRACE_CONF),
            lambda r: (r[0], r[1]),
            {(str(item["pull_request"]), item["group_id"]) for item in conf_items},
        )
        for item in conf_items:
            row_key = (str(item["pull_request"]), item["group_id"])
            row = by_pr_group.get(row_key)
            label = f"WorkedTrace.confirmed.{item['pull_request']}.{item['group_id']}"
            if row is None:
                mismatches.append(f"{label}: missing row in markdown")
                continue
            _check_ascii_int(mismatches, f"{label}.pr", item["pull_request"], row[0])
            _check_str(mismatches, f"{label}.verdict", item["verdict"], row[2])
            _check_str(mismatches, f"{label}.owner_rows", _fmt_ids(item["owner_rows"]), row[3])
            _check_str(mismatches, f"{label}.reviewers", _fmt_ids(item["reviewers"]), row[4])
            _check_str(mismatches, f"{label}.source", item["source_file"], row[5])

        stale_data = _check_table_header(mismatches, "WorkedTrace.stale", trace_tables, 1, HDR_TRACE_STALE)
        by_attempt = _index_rows(
            mismatches,
            "WorkedTrace.stale",
            stale_data,
            len(HDR_TRACE_STALE),
            lambda r: r[2],
            {item["attempt_id"] for item in stale_items},
        )
        for item in stale_items:
            row = by_attempt.get(item["attempt_id"])
            if row is None:
                mismatches.append(f"WorkedTrace.stale.{item['attempt_id']}: missing row in markdown")
                continue
            _check_ascii_int(mismatches, f"WorkedTrace.stale.{item['attempt_id']}.pr", item["pull_request"], row[0])
            _check_str(mismatches, f"WorkedTrace.stale.{item['attempt_id']}.reviewer", _fmt_val(item["reviewer"]), row[1])
            _check_str(mismatches, f"WorkedTrace.stale.{item['attempt_id']}.stale_kind", item["stale_kind"], row[3])
            _check_str(mismatches, f"WorkedTrace.stale.{item['attempt_id']}.source", item["source_file"], row[4])

        # Warnings & Optional Gaps
        expected_warnings = [f"- {w}" for w in report["warnings"]] if report["warnings"] else ["- none"]
        _check_exact_bullets(
            mismatches,
            "Warnings",
            expected_warnings,
            _section_bullets(md_text, "Warnings & Optional Gaps"),
        )
    except (KeyError, IndexError, TypeError, ValueError, OverflowError) as error:
        mismatches.append(f"invalid report structure: {error}")

    return mismatches


def _ensure_dir_no_symlink(out_dir: Path) -> None:
    abs_out = out_dir if out_dir.is_absolute() else Path.cwd() / out_dir
    missing: list[Path] = []
    probe = abs_out
    while True:
        try:
            st = os.lstat(probe)
        except FileNotFoundError:
            missing.append(probe)
            if probe.parent == probe:
                break
            probe = probe.parent
            continue
        if stat.S_ISLNK(st.st_mode):
            raise ReviewReportError(f"{str(probe)!r}: symlink output directory not allowed")
        if not stat.S_ISDIR(st.st_mode):
            raise ReviewReportError(f"{str(probe)!r}: not a directory")
        break
    # Walk and verify every existing ancestor BEFORE creating any missing directory.
    parent_fd = _open_dir_nofollow(probe)
    try:
        if not missing:
            return
        flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
        for child in reversed(missing):
            name = child.name
            try:
                os.mkdir(name, 0o755, dir_fd=parent_fd)
            except FileExistsError:
                pass
            os.fsync(parent_fd)
            try:
                next_fd = os.open(name, flags, dir_fd=parent_fd)
            except OSError as error:
                if _is_symlink_errno(error, name, dir_fd=parent_fd):
                    raise ReviewReportError(
                        f"{str(child)!r}: symlink output directory not allowed"
                    ) from None
                raise ReviewReportError(
                    f"{str(child)!r}: unable to open directory ({error.strerror or error})"
                ) from None
            os.close(parent_fd)
            parent_fd = next_fd
        os.fsync(parent_fd)
    finally:
        os.close(parent_fd)


def _preflight_output_target(dir_fd: int, out_dir: Path, name: str) -> None:
    try:
        st = os.lstat(name, dir_fd=dir_fd)
    except FileNotFoundError:
        return
    if stat.S_ISLNK(st.st_mode):
        raise ReviewReportError(f"{str(out_dir / name)!r}: symlink target not allowed")
    if not stat.S_ISREG(st.st_mode):
        raise ReviewReportError(f"{str(out_dir / name)!r}: not a regular file")


def _stage_temp_file(dir_fd: int, name: str, text: str) -> str:
    data = text.encode("utf-8")
    tmp_name = f".{name}.{secrets.token_hex(8)}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(tmp_name, flags, 0o644, dir_fd=dir_fd)
    try:
        os.fchmod(fd, 0o644)
        with os.fdopen(fd, "wb") as handle:
            fd = -1
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        if fd >= 0:
            os.close(fd)
        try:
            os.unlink(tmp_name, dir_fd=dir_fd)
            os.fsync(dir_fd)
        except OSError:
            pass
        raise
    return tmp_name


def write_reports(root: Path, out_dir: Path) -> dict[str, Any]:
    """Compute once, verify JSON/Markdown agreement, preflight both targets, and write safely."""
    report = build_report(root)
    json_text = _dump_report_json(report)
    md_text = render_markdown(report)
    mismatches = verify_report_agreement(json_text, md_text)
    if mismatches:
        raise ReviewReportError("report agreement failed:\n" + "\n".join(mismatches))
    _ensure_dir_no_symlink(out_dir)
    dir_fd = _open_dir_nofollow(out_dir)
    staged: list[tuple[str, str]] = []
    moved: set[str] = set()
    try:
        try:
            try:
                fcntl.flock(dir_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ReviewReportError(f"another run holds the lock on {str(out_dir)!r}") from error
            # Preflight and stage both temp files before replacing either target.
            for name in ("report.json", "report.md"):
                _preflight_output_target(dir_fd, out_dir, name)
            staged.append(("report.json", _stage_temp_file(dir_fd, "report.json", json_text)))
            staged.append(("report.md", _stage_temp_file(dir_fd, "report.md", md_text)))
            for target_name, tmp_name in staged:
                os.replace(tmp_name, target_name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
                moved.add(tmp_name)
            os.fsync(dir_fd)
        finally:
            unlinked = False
            for _, tmp_name in staged:
                if tmp_name in moved:
                    continue
                try:
                    os.unlink(tmp_name, dir_fd=dir_fd)
                    unlinked = True
                except OSError:
                    pass
            if unlinked:
                try:
                    os.fsync(dir_fd)
                except OSError:
                    pass
    finally:
        os.close(dir_fd)
    return report


def _check_existing_reports(root: Path, out_dir: Path) -> dict[str, Any]:
    report = build_report(root)
    expected_json = _dump_report_json(report)
    expected_md = render_markdown(report)
    problems: list[str] = []

    dir_fd = _open_dir_nofollow(out_dir)
    try:
        try:
            fcntl.flock(dir_fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ReviewReportError(f"another run holds the lock on {str(out_dir)!r}") from error
        actual_json: str | None = None
        actual_md: str | None = None
        for name in ("report.json", "report.md"):
            try:
                text = _read_fd_regular_bytes(dir_fd, name, str(out_dir / name)).decode("utf-8")
            except (ReviewReportError, UnicodeDecodeError) as error:
                problems.append(
                    f"{str(out_dir / name)!r}: {error}" if isinstance(error, UnicodeDecodeError) else str(error)
                )
                continue
            if name == "report.json":
                actual_json = text
            else:
                actual_md = text
    finally:
        os.close(dir_fd)

    if actual_json is not None and actual_md is not None:
        problems.extend(verify_report_agreement(actual_json, actual_md))
    if actual_json is not None and actual_json != expected_json:
        problems.append(f"{str(out_dir / 'report.json')!r}: differs from frozen calculation")
    if actual_md is not None and actual_md != expected_md:
        problems.append(f"{str(out_dir / 'report.md')!r}: differs from frozen calculation")
    if problems:
        raise ReviewReportError("\n".join(problems))
    return report


def _emit_warnings(report: dict[str, Any]) -> None:
    for warning in report.get("warnings", []):
        print(f"WARNING: {warning}", file=sys.stderr)


def _silence_streams_on_broken_pipe() -> None:
    try:
        devnull_fd = os.open(os.devnull, os.O_WRONLY)
        try:
            for stream in (sys.stdout, sys.stderr):
                try:
                    os.dup2(devnull_fd, stream.fileno())
                except (OSError, ValueError):
                    pass
        finally:
            os.close(devnull_fd)
    except OSError:
        pass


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
            report = _check_existing_reports(args.root, out_dir)
            _emit_warnings(report)
            print(f"OK {out_dir / 'report.json'} and {out_dir / 'report.md'}")
        else:
            report = write_reports(args.root, out_dir)
            _emit_warnings(report)
            print(
                f"Wrote {out_dir / 'report.json'} and {out_dir / 'report.md'} "
                f"({report['population']['merged_to_main']} merged PRs)"
            )
        sys.stdout.flush()
        sys.stderr.flush()
    except BrokenPipeError:
        return 141
    except (ReviewReportError, OSError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    exit_code = main()
    if exit_code == 141:
        _silence_streams_on_broken_pipe()
    sys.exit(exit_code)
