"""Audit the ten expected review slots behind the M6 production sample (#260)."""

import argparse
import hashlib
import json
import os
import stat
import sys
from datetime import datetime
from pathlib import Path

from frozen import BOOTSTRAP, EVIDENCE, PULL_URL, PULLS
from production_sample import select_sample
from review_attempts import read_jsonl

# Bind this one-off audit to #256. Partial inputs could change either the five or the verdict.
MANIFEST_SHA = "02381a8421f0bcddea1b68bf4286207d941c544c6acc4f8d6cf106e70c924355"


# GET /pulls/{n} head.sha, cross-checked against /commits/{sha}/check-runs.
# The merge SHA in pulls.jsonl was never sent to reviewers. The last receipt
# could belong to an older head. Neither tells us which revision was merged.
HEADS = {
    307: "5505b8dd0e21f48482bac62a19d2c0c03aafffce",
    308: "8fd7236809f4ef77db6baebea30561e00caa8010",
    313: "733949eede6492060484fd381b372aebeb562418",
    310: "f9e909ffb42cdc1f196af7d8617b832fe7c34e01",
    314: "6da9d8787858360f363bdb9310d96367dc58ceee",
}
AGENTS = ("antigravity", "claude", "codex")


def _verified(root: Path, path: str, digest: str) -> str:
    fd = os.open(root / path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"{path}: expected a regular file")
        data = stream.read(1024 * 1024)  # largest pinned input is under 100 KB
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"{path}: changed since the freeze")
    return data.decode()


def _status(row: dict) -> str:
    for field in ("head_sha", "reviewer", "status", "primary_author"):
        if row["provenance"][field]["assurance"] in ("unknown", "disputed"):
            return "unknown"
    # audit.py requires an assessment of Majors, even if the result wasn't clean.
    if row["status"] == "completed" and row["major_findings"] is None:
        return "unknown"
    return row["status"]


def review_slot(reviewer: str, head: str, events: list[dict], *, required=True) -> dict:
    """Keep retries and older heads, but count the slot once."""
    latest = {}
    for row in sorted(events, key=lambda event: datetime.fromisoformat(event["captured_at"])):
        if row["reviewer"] == reviewer:
            latest[row["attempt_id"]] = row
    attempts = [
        {"id": row["attempt_id"], "sha": row["head_sha"], "status": _status(row)}
        for row in latest.values()
    ]
    final = [a for a in attempts if a["sha"] == head]
    outcome = "missing"
    if not required:
        outcome = "unassigned"
    elif any(a["status"] == "completed" for a in final):
        outcome = "completed"
    elif final:
        outcome = final[-1]["status"]
    return {"reviewer": reviewer, "required": required, "outcome": outcome, "attempts": attempts}


def coverage(cases: list[dict]) -> dict:
    """Decide at five. A shortfall needs an owner decision before extending."""
    planned = {183: "codex", 192: "claude", 193: "antigravity"}
    slots = [s for case in cases for s in case["slots"]]
    done = [s for s in slots if s["outcome"] == "completed"]
    paired = [
        case["issue"]
        for case in cases
        if sum(s["outcome"] == "completed" for s in case["slots"]) == 2
    ]
    by_reviewer = {r: sum(s["reviewer"] == r for s in done) for r in AGENTS}
    fixes = {c["issue"]: c["author"] for c in cases if c["issue"] in planned}
    rules = {
        "eight completions": len(done) >= 8,
        "four pairs": len(paired) >= 4,
        "first two fixes": {183, 192}.issubset(paired),
        "two per reviewer": min(by_reviewer.values()) >= 2,
        "three authors": {c["author"] for c in cases} == set(AGENTS),
        "planned fixes": fixes.keys() == planned.keys(),
    }
    return {
        "rules": rules,
        "completed": len(done),
        "paired": len(paired),
        "required": sum(s["required"] for s in slots),
        "by_reviewer": by_reviewer,
        "planned_rotation": list(fixes.items()) == list(planned.items()),
        "target": len(done) == 10 and all(3 <= n <= 4 for n in by_reviewer.values()),
        "ask_owner": not all(rules.values()),
    }


def build_report(root: Path) -> dict:
    """Use the full #241 selector before consulting any review evidence."""
    manifest = json.loads(_verified(root, f"{EVIDENCE}/manifest.json", MANIFEST_SHA))
    digests = {row["path"]: row["sha256"] for row in manifest["files"]}
    pulls = {
        row["pull_request"]: row
        for row in map(json.loads, _verified(root, PULLS, digests[PULLS]).splitlines())
    }
    unmerged = [n for n, p in pulls.items() if not p["merged_at"] or p["base"] != "main"]
    selected = select_sample(
        [
            {key: p[key] for key in ("pull_request", "merged_at", "files")}
            for n, p in pulls.items()
            if n not in unmerged
        ],
        BOOTSTRAP,
    )
    cases = []
    for pr in selected["sample"]:
        path = f"docs/reviews/m5/pr-{pr}.attempts.jsonl"
        events = read_jsonl(_verified(root, path, digests[path]))
        (author,) = {row["primary_author"] for row in events}
        (issue,) = (i["number"] for i in pulls[pr]["issues"] if i["relation"] == "closes")
        head = HEADS[pr]
        cases.append(
            {
                "pr": pr,
                "issue": issue,
                "merged_at": pulls[pr]["merged_at"],
                "head": head,
                "author": author,
                "policy": "m5_two_reviewers",
                "slots": [review_slot(r, head, events) for r in AGENTS if r != author],
            }
        )
    return {
        "manifest_sha256": MANIFEST_SHA,
        "bootstrap": BOOTSTRAP,
        "cases": cases,
        "coverage": coverage(cases),
        "later": selected["later"],
        "excluded": {str(pr): reason for pr, reason in selected["excluded"].items()},
        "unmerged": unmerged,
    }


def render_markdown(report: dict) -> str:
    counts = report["coverage"]
    completed = counts["completed"]
    verdict = "Stop and ask the owner." if counts["ask_owner"] else "No extension needed."
    lines = [
        "# M6 · The first five eligible merges",
        "",
        (
            f"**{completed}/10** baseline slots completed. "
            f"Reviewers completed {completed}/{counts['required']} required slots. {verdict}"
        ),
        "",
        (
            "[Verification and limits](production-verification.md) · "
            "[All attempts and exclusions](production-sample.json) · "
            "[M6 report](report.md)"
        ),
        "",
        (
            "Both non-authors were required on all five PRs under "
            "[M5 policy](https://github.com/kuangche-james/uncharted-xo/tree/3e027e8a88fe4ed3ed5f33febe93eec177dc7552/tools/review-checks). "
            "Each row links to the original attempts in order. An earlier head earns no credit."
        ),
        "",
        "| PR | Issue | Merged (UTC) | Author | Reviewer | Attempts by head | Final slot |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for case in report["cases"]:
        pr = case["pr"]
        for slot in case["slots"]:
            attempts = ", ".join(
                f"`{a['sha'][:7]}` {a['status']}" + (" (stale)" if a["sha"] != case["head"] else "")
                for a in slot["attempts"]
            )
            lines.append(
                f"| [#{pr}]({PULL_URL}/{pr}) | #{case['issue']} | {case['merged_at']} "
                f"| {case['author']} | {slot['reviewer']} "
                f"| [{attempts or 'none'}](../../reviews/m5/pr-{pr}.attempts.jsonl) "
                f"| {slot['outcome']} |"
            )
    lines += [
        "",
        f"Both reviews completed on {counts['paired']}/5 PRs. Completions by reviewer were "
        + ", ".join(f"{n} for {r}" for r, n in counts["by_reviewer"].items())
        + ".",
        "",
        "The target was 10/10, both reviewers on 5/5 PRs and 3–4 completions per reviewer. "
        + (
            "The sample met the target."
            if counts["target"]
            else "The sample fell short of the target."
        ),
        "",
        "| Minimum coverage | Result |",
        "| --- | --- |",
        *(f"| {name} | {'pass' if met else 'fail'} |" for name, met in counts["rules"].items()),
        "",
        (
            "Five merges cannot establish whether one reviewer finds as much as two "
            "or as much as CodeRabbit did."
        ),
    ]
    return "\n".join(lines) + "\n"


def render_json(report: dict) -> str:
    return json.dumps(report, indent=2) + "\n"


def main(root: Path) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json", action="store_true", help="include full attempt IDs and exclusions"
    )
    args = parser.parse_args()
    try:
        report = build_report(root)
    except (OSError, ValueError, KeyError) as error:
        print(error, file=sys.stderr)
        return 1
    if args.json:
        print(render_json(report), end="")
    else:
        print(render_markdown(report), end="")
    return int(report["coverage"]["ask_owner"])


if __name__ == "__main__":
    sys.exit(main(Path(__file__).resolve().parents[2]))
