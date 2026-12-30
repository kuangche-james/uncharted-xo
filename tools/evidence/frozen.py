"""frozen.py [ROOT]: check the frozen M1-M5 evidence and print its inventory (#256).

Offline. README.md says what is frozen. Exits 1 and prints no inventory if a file differs from
the manifest, since every number is built on these files.
"""

import hashlib
import json
import math
import sys
import unicodedata
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import NamedTuple

from docs_only import docs_only
from production_sample import _is_time
from review_attempts import _unique_keys

EVIDENCE = "docs/evidence/m6"
PULLS = f"{EVIDENCE}/pulls.jsonl"
RECORDS = {4: "docs/reviews/m4", 5: "docs/reviews/m5"}  # by milestone
HEADER = (
    "Printed by [`tools/evidence/frozen.py`](../../../tools/evidence/README.md#frozen-m1m5-evidence)"
    " from the files in [manifest.json](manifest.json). Don't edit it by hand."
)
REAL = ("real code bug", "real doc error", "real test gap")

FIRST_RECORDED = 141  # the first PR with a finding record (#128)
BOOTSTRAP = 304  # the PR that brought attempt records (#150)
PULL_URL = "https://github.com/kuangche-james/uncharted-xo/pull"
# In the order they are tried (#210). The first one that names a milestone decides.
RULES = ("Decision", "PR milestone", "Linked issue", "Committed record", "Date window")

# The 27 files the M4 retro counted. The folder has gained files since.
M4_LEDGERS = (
    141, 142, 145, 146, 147, 151, 152, 153, 155, 156, 157, 160, 161, 163,
    164, 165, 166, 171, 172, 174, 176, 177, 178, 181, 188, 190, 196,
)  # fmt: skip
# docs/retros/m4.md, and for the rows and groups the owner's decision on #210.
M4_PUBLISHED = {
    "Record files": 27,
    "Rows": 687,
    "Distinct findings (groups)": 598,
    "Judged real": 330,
    "Real code bugs": 159,
    "Real doc errors": 136,
    "Real test gaps": 35,
    "Code PRs": 17,
    "Median minutes from opening to merge": 100,
}
M4_CODE_PRS = range(147, 182)  # the retro's "17 code PRs (#147-#181)"


class BadRecord(ValueError):
    """Names the record by its file and line."""


class Claim(NamedTuple):
    rule: str
    milestone: int
    evidence: str
    confidence: str


def _is_number(value) -> bool:
    return type(value) is int and 0 < value < 10**6


def _is_text(value) -> bool:
    return type(value) is str and value != ""


def _is_history(value) -> bool:
    """Every change of a milestone, oldest first. None takes it off."""
    return (
        type(value) is list
        and all(
            type(change) is dict
            and _is_time(change.get("at"))
            and (change.get("milestone", 0) is None or _is_number(change.get("milestone")))
            for change in value
        )
        and value == sorted(value, key=lambda change: change["at"])
    )


def _is_note(*texts: str):
    """None, or a milestone entered by hand with these texts."""
    return lambda value: value is None or (
        type(value) is dict
        and _is_number(value.get("milestone"))
        and all(_is_text(value.get(text)) for text in texts)
    )


# What the inventory reads of a PR. A wrong value could give a wrong count instead of an error.
PULL_FIELDS = {
    "pull_request": _is_number,
    "title": _is_text,
    "bot": lambda value: type(value) is bool,
    "base": _is_text,
    "created_at": _is_time,
    "merged_at": lambda value: value is None or _is_time(value),
    "milestones": _is_history,
    "issues": lambda value: (
        type(value) is list
        and all(
            type(issue) is dict
            and _is_number(issue.get("number"))
            and _is_text(issue.get("relation"))
            and _is_history(issue.get("milestones"))
            for issue in value
        )
    ),
    "named_in": _is_note("path"),
    "carried_from": _is_note("path"),
    "decision": _is_note("by", "reason"),
    "files": lambda value: type(value) is list and value != [] and all(map(_is_text, value)),
}


VERDICTS = (*REAL, "design note or accepted risk", "nit", "speculative", "hallucinated")
BAD_CATEGORIES = ("Cc", "Cf", "Cs", "Zl", "Zp")


def _is_review_text(value) -> bool:
    return (
        type(value) is str
        and value != ""
        and value == value.strip()
        and all(unicodedata.category(ch) not in BAD_CATEGORIES for ch in value)
    )


REVIEW_FIELDS = {
    "id": _is_review_text,
    "same_as": lambda value: value is None or _is_review_text(value),
    "verdict": lambda value: type(value) is str and value in VERDICTS,
    "verdict_by": lambda value: type(value) is str and value in ("agent", "owner"),
}


def _file_problems(root: Path, manifest: dict) -> list[str]:
    listed = Counter(entry["path"] for entry in manifest["files"])
    needed = {PULLS} | {f"{RECORDS[4]}/pr-{number}.jsonl" for number in M4_LEDGERS}
    for folder in RECORDS.values():
        if not (root / folder).is_dir():
            return [f"{folder}: missing or unreadable directory"]
    present = needed | {
        path.relative_to(root).as_posix()
        for folder in RECORDS.values()
        for path in (root / folder).iterdir()
    }
    problems = [f"{path}: not in the manifest" for path in sorted(present - listed.keys())]
    problems += [f"{path}: listed twice" for path, times in listed.items() if times > 1]
    for entry in manifest["files"]:
        try:
            content = (root / entry["path"]).read_bytes()
        except OSError as error:
            problems.append(f"{entry['path']}: missing or unreadable ({error.strerror})")
            continue
        found = (len(content), hashlib.sha256(content).hexdigest())
        if found != (entry["size"], entry["sha256"]):
            problems.append(f"{entry['path']}: changed since the freeze")
    return problems


def _no_constant(token: str):
    raise ValueError(f"nonstandard JSON constant {token}")


def _finite_float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        shown = token if len(token) <= 64 else f"{token[:64]}..."
        raise ValueError(f"non-finite JSON number {shown}")
    return value


def _loads(text: str):
    return json.loads(
        text,
        object_pairs_hook=_unique_keys,
        parse_constant=_no_constant,
        parse_float=_finite_float,
    )


def _read(root: Path, path: str, needed: tuple[str, ...] = ()) -> list[dict]:
    """The records of a file. One bad record refuses it: a count without it would look complete."""
    records = []
    try:
        lines = (root / path).read_text(encoding="utf-8").split("\n")
    except OSError as error:
        reason = error.strerror or "unreadable"
        raise BadRecord(f"{path}: missing or unreadable ({reason})") from None
    except UnicodeDecodeError as error:
        raise BadRecord(f"{path}: {error}") from None
    if lines[-1] == "":
        lines.pop()
    for place, line in enumerate(lines, 1):
        try:
            record = _loads(line)
        except (ValueError, RecursionError) as error:
            raise BadRecord(f"{path}:{place}: {error}") from None
        if type(record) is not dict:
            raise BadRecord(f"{path}:{place}: not an object")
        if lacks := [field for field in needed if field not in record]:
            raise BadRecord(f"{path}:{place}: no {', '.join(lacks)}")
        records.append(record)
    return records


def _read_checked(root: Path, path: str, fields: dict) -> list[dict]:
    rows = _read(root, path, tuple(fields))
    for place, row in enumerate(rows, 1):
        if wrong := [field for field, valid in fields.items() if not valid(row[field])]:
            raise BadRecord(f"{path}:{place}: invalid {', '.join(wrong)}")
    return rows


def _read_pulls(root: Path) -> list[dict]:
    pulls = _read_checked(root, PULLS, PULL_FIELDS)
    for place, pull in enumerate(pulls, 1):
        if pull["merged_at"] and pull["merged_at"] < pull["created_at"]:
            raise BadRecord(f"{PULLS}:{place}: merged before it was created")
    return pulls


def _reached_main(pull: dict) -> bool:
    return pull["merged_at"] is not None and pull["base"] == "main"


def _is_code(pull: dict) -> bool:
    """M4's rule for a code PR (#210), which is wider than docs_only.py's docs."""
    return not pull["bot"] and any(
        not (path.endswith(".md") or path.startswith(("docs/", ".agents/")))
        and path != ".coderabbit.yaml"
        for path in pull["files"]
    )


def _minutes_to_merge(pull: dict) -> float:
    opened, merged = (datetime.fromisoformat(pull[key]) for key in ("created_at", "merged_at"))
    return (merged - opened).total_seconds() / 60


def _record_folder(pull: dict) -> int | None:
    """The milestone of a PR that only archives review records of one milestone."""
    for milestone, folder in RECORDS.items():
        if all(path.startswith(f"{folder}/") for path in pull["files"]):
            return milestone
    return None


def _milestone_at(history: list[dict], time: str) -> int | None:
    """The milestone after the last change up to this time."""
    changes = [change["milestone"] for change in history if change["at"] <= time]
    return changes[-1] if changes else None


def _claims(pull: dict, manifest: dict) -> list[Claim]:
    """What each kind of evidence says, in the order of RULES."""
    claims = []
    merged_at = pull["merged_at"]
    if decision := pull["decision"]:
        evidence = f"Decided by an {decision['by']}: {decision['reason']}"
        claims.append(Claim("Decision", decision["milestone"], evidence, "medium"))
    if milestone := _milestone_at(pull["milestones"], merged_at):
        claims.append(Claim("PR milestone", milestone, "set on the PR before the merge", "high"))
    for issue in pull["issues"]:
        if milestone := _milestone_at(issue["milestones"], merged_at):
            evidence = f"{issue['relation']} #{issue['number']}"
            confidence = "high" if issue["relation"] in ("closes", "part of") else "medium"
            claims.append(Claim("Linked issue", milestone, evidence, confidence))
    listed = {entry["path"] for entry in manifest["files"]}
    for milestone, folder in RECORDS.items():
        path = f"{folder}/pr-{pull['pull_request']}.jsonl"
        if path in listed:
            claims.append(Claim("Committed record", milestone, path, "medium"))
    if milestone := _record_folder(pull):
        evidence = f"only changes {RECORDS[milestone]}/"
        claims.append(Claim("Committed record", milestone, evidence, "medium"))
    if named := pull["named_in"]:
        claims.append(Claim("Committed record", named["milestone"], named["path"], "medium"))
    for window in manifest["milestones"]:
        if merged_at <= window["closed_at"]:
            evidence = f"merged before M{window['milestone']} closed"
            claims.append(Claim("Date window", window["milestone"], evidence, "low"))
            break
    return claims


def _origin_milestones(pull: dict) -> list[int]:
    """Every milestone origin considers: pre-merge issue history and carried_from."""
    started = (
        [
            change["milestone"]
            for issue in pull["issues"]
            for change in issue["milestones"]
            if change["milestone"] is not None and change["at"] <= pull["merged_at"]
        ]
        if pull["merged_at"] is not None
        else []
    )
    if pull["carried_from"]:
        started.append(pull["carried_from"]["milestone"])
    return started


def _conflict(claims: list[Claim], last: int) -> str | None:
    """What the evidence says, if it disagrees or the PR merged after the last milestone closed."""
    said = [f"{claim.rule} says M{claim.milestone} ({claim.evidence})" for claim in claims]
    if claims[-1].rule != "Date window":
        said.append(f"merged after M{last} closed")
    elif len({claim.milestone for claim in claims}) == 1:
        return None
    return "; ".join(said)


def _inventory(pulls: list[dict], manifest: dict) -> list[str]:
    milestones = [window["milestone"] for window in manifest["milestones"]]
    rows, conflicts, unresolved, excluded = [], [], [], []
    delivered, carried, decided = Counter(), Counter(), Counter()
    for place, pull in enumerate(pulls, 1):
        number = pull["pull_request"]
        candidates = _origin_milestones(pull)
        for candidate in candidates:
            if candidate not in milestones:
                raise BadRecord(
                    f"{PULLS}:{place}: PR {number}: M{candidate} is not in the manifest"
                )
        if not _reached_main(pull):
            excluded.append(pull)
            continue
        start = f"| [#{number}]({PULL_URL}/{number}) | {pull['title']} | {pull['merged_at']} |"
        claims = _claims(pull, manifest)
        if not claims:
            unresolved.append(f"#{number}")
            rows.append(f"{start} ? | ? | | | |")
            continue
        for claim in claims:
            if claim.milestone not in milestones:
                raise BadRecord(
                    f"{PULLS}:{place}: PR {number}: M{claim.milestone} is not in the manifest"
                )
        rule, milestone, evidence, confidence = claims[0]
        origin = min([*candidates, milestone])
        delivered[milestone] += 1
        carried[milestone] += origin != milestone
        decided[rule] += 1
        rows.append(f"{start} M{milestone} | M{origin} | {rule} | {evidence} | {confidence} |")
        if conflict := _conflict(claims, milestones[-1]):
            conflicts.append(f"- **#{number}**, counted under M{milestone}: {conflict}.")
    total = f"{len(rows) - len(unresolved)} of {len(rows)} PRs merged to `main` have a milestone."
    if unresolved:
        total += f" Unresolved: {', '.join(unresolved)}."
    return [
        "## Merged PRs",
        "",
        total,
        "",
        "| Milestone | Merged PRs | Carried over from an earlier one |",
        "| --- | ---: | ---: |",
        *(f"| M{key} | {delivered[key]} | {carried[key]} |" for key in milestones),
        "",
        "| Evidence that decided | PRs |",
        "| --- | ---: |",
        *(f"| {rule} | {decided[rule]} |" for rule in RULES),
        "",
        "### Conflicts",
        "",
        *conflicts,
        "",
        "### Excluded",
        "",
        *(
            f"- #{pull['pull_request']}, closed without a merge to `main`: {pull['title']}"
            for pull in excluded
        ),
        "",
        "### Every PR",
        "",
        "| PR | Title | Merged | Delivered | Origin | Rule | Evidence | Confidence |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
        *rows,
        "",
    ]


def _gaps(root: Path, pulls: list[dict], manifest: dict) -> list[str]:
    """Records that should exist and don't, and the fields that are empty."""
    kinds, recorded = {}, set()
    for entry in manifest["files"]:
        path = Path(entry["path"])
        if path.parent.as_posix() not in RECORDS.values():
            continue
        kind = "attempts" if path.name.endswith(".attempts.jsonl") else "findings"
        recorded.add((path.name.split(".")[0], kind))
        files, rows = kinds.setdefault(f"{path.parent.name.upper()} {kind}", ([], []))
        files.append(path)
        if kind == "findings":
            rows += _read_checked(root, entry["path"], REVIEW_FIELDS)
        else:
            rows += _read(root, entry["path"])
    # docs/reviews/README.md: every PR from #141 on, but Dependabot's and archive PRs.
    owed = [
        pull
        for pull in pulls
        if _reached_main(pull)
        and pull["pull_request"] >= FIRST_RECORDED
        and not pull["bot"]
        and not _record_folder(pull)
    ]
    reviewed = [
        pull for pull in owed if pull["pull_request"] > BOOTSTRAP and not docs_only(pull["files"])
    ]
    lines = ["## Missing records and fields", ""]
    for kind, expected in (("finding", owed), ("attempt", reviewed)):
        missing = [
            f"#{pull['pull_request']}"
            for pull in expected
            if (f"pr-{pull['pull_request']}", f"{kind}s") not in recorded
        ]
        lines += [f"No {kind} record: {', '.join(missing) or 'none'}.", ""]
    lines += ["| Records | Files | Rows | Empty fields |", "| --- | ---: | ---: | --- |"]
    for kind, (files, rows) in sorted(kinds.items()):
        empty = []
        for field in sorted({field for row in rows for field in row}):
            if absent := sum(field not in row for row in rows):
                empty.append(f"`{field}` absent {absent}")
            if null := sum(field in row and row[field] is None for row in rows):
                empty.append(f"`{field}` {null}")
        lines.append(f"| {kind} | {len(files)} | {len(rows)} | {', '.join(empty)} |")
    return [*lines, ""]


def _m4(root: Path, pulls: list[dict]) -> tuple[list[str], list[str]]:
    """M4's published numbers next to the same ones counted again, and which of them differ."""
    ledgers = [f"pr-{number}.jsonl" for number in M4_LEDGERS]
    rows = [
        row for name in ledgers for row in _read_checked(root, f"{RECORDS[4]}/{name}", REVIEW_FIELDS)
    ]
    groups = {}
    for row in rows:
        groups.setdefault(row["same_as"] or row["id"], []).append(row["verdict"])
    # The retro counted each group once, by its first row's verdict.
    first = [verdicts[0] for verdicts in groups.values()]
    code = [
        _minutes_to_merge(pull)
        for pull in pulls
        if _reached_main(pull) and pull["pull_request"] in M4_CODE_PRS and _is_code(pull)
    ]
    counted = {
        "Record files": len(ledgers),
        "Rows": len(rows),
        "Distinct findings (groups)": len(groups),
        "Judged real": sum(verdict in REAL for verdict in first),
        "Real code bugs": first.count("real code bug"),
        "Real doc errors": first.count("real doc error"),
        "Real test gaps": first.count("real test gap"),
        "Code PRs": len(code),
        "Median minutes from opening to merge": round(median(code)) if code else None,
    }
    differ = [
        f"M4: {name} is {counted[name]}, published {published}"
        for name, published in M4_PUBLISHED.items()
        if counted[name] != published
    ]
    real = [row["verdict_by"] for row in rows if row["verdict"] in REAL]
    disputed = [key for key, verdicts in groups.items() if len(set(verdicts)) > 1]
    return [
        "## M4's published numbers",
        "",
        "| Number | Published | Counted again |",
        "| --- | ---: | ---: |",
        *(f"| {name} | {M4_PUBLISHED[name]} | {counted[name]} |" for name in M4_PUBLISHED),
        "",
        f"The {len(ledgers)} files: {', '.join(ledgers)}. The code PRs and their times come from"
        " pulls.jsonl.",
        "",
        f"{len(real)} rows are marked real: {real.count('agent')} by an agent,"
        f" {real.count('owner')} by the owner.",
        "",
        f"{len(disputed)} groups have verdicts that disagree: {', '.join(disputed)}."
        " Each is counted by its first verdict, as the retro did.",
    ], differ


def main(root: Path) -> int:
    path = f"{EVIDENCE}/manifest.json"
    try:
        text = (root / path).read_text(encoding="utf-8")
        manifest = _loads(text)
    except OSError as error:
        print(f"{path}: missing or unreadable ({error.strerror or 'unreadable'})", file=sys.stderr)
        return 1
    except (ValueError, RecursionError) as error:
        print(f"{path}: {error}", file=sys.stderr)
        return 1
    problems = _file_problems(root, manifest)
    if problems:
        print(*problems, sep="\n", file=sys.stderr)
        return 1
    try:
        pulls = _read_pulls(root)
        m4, differ = _m4(root, pulls)
        page = [*_inventory(pulls, manifest), *_gaps(root, pulls, manifest), *m4]
    except BadRecord as error:
        print(error, file=sys.stderr)
        return 1
    numbers = Counter(pull["pull_request"] for pull in pulls)
    twice = [f"PR {number} is listed twice" for number, times in numbers.items() if times > 1]
    if twice or differ:
        print(*twice, *differ, sep="\n", file=sys.stderr)
        return 1
    print("# The frozen M1–M5 evidence", "", HEADER, "", sep="\n")
    print(*page, sep="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]) if sys.argv[1:] else Path(__file__).resolve().parents[2]))
