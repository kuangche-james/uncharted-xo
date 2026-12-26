"""Copy a merged pull request's reviews into two JSONL files (#239).

It only reads GitHub. The owner's archive PR commits the files, so nothing is ever pushed
to the reviewed branch.
"""

import json
import sys
from pathlib import Path
from typing import NamedTuple

from assign import MARK
from attempts import SEALED, attempt_name, record_of
from client import GitHub
from publisher import Refused, inert, matching, sealed_name
from review_attempts import InvalidRecord, read_jsonl, write_jsonl

SEVERITY = {"P0": "major", "P1": "major", "P2": "minor", "P3": "trivial"}
FIXED = ("assignment_id", "attempt_number", "reviewer", "head_sha", "started_at")


class Files(NamedTuple):
    attempts: str
    findings: str
    problems: list[str]


def _heads(github, number: int) -> list[str]:
    """Every commit that was reviewed, a force-pushed one included."""
    names = github.artifact_names(f"review-attempt-{number}-")
    names += github.artifact_names(f"review-{number}-")
    found = [name.removeprefix("review-attempt-").removeprefix("review-") for name in names]
    commits = [commit["sha"] for commit in github.pull_request_commits(number)]
    return list(dict.fromkeys([*commits, *(name.split("-")[1] for name in found)]))


def _started(github, record: dict) -> dict | None:
    """The first event of this attempt. Any workflow can upload, so it has to match."""
    for text in github.artifact_texts(attempt_name(record)):
        try:
            [first] = read_jsonl(text)
        except (InvalidRecord, ValueError):
            continue
        if first["attempt_id"] == record["attempt_id"] and all(
            first[field] == record[field] for field in FIXED
        ):
            return first
    return None


def _rows(number: int, submission: dict, link: str | None, turn: int) -> list[dict]:
    """One review finding record (docs/reviews/README.md) per finding, still to be judged."""
    return [
        {
            "base_sha": submission["base_sha"][:7],
            "reviewed_sha": submission["head_sha"][:7],
            "reviewer": submission["reviewer"],
            "stage": "post-pr",
            "round": turn,
            "location": " ".join(inert(finding["path"]).split())
            + (f":{finding['line']}" if finding["line"] else ""),
            "summary": " ".join(inert(finding["title"]).split()),
            "link": link,
            "severity_raw": finding["priority"],
            "severity": SEVERITY[finding["priority"]],
            "verdict": None,
            "verdict_by": "agent",
            "resolution": "open",
            "same_as": None,
            "introduced": "unknown",
            "fixed_in": None,
        }
        for finding in submission["result"]["findings"]
    ]


def archive(github, number: int) -> Files:
    """Every attempt and every finding of this PR, and what could not be found."""
    if not github.pull_request(number)["merged"]:
        raise Refused("The PR is not merged yet.")
    links = {
        comment["body"].split(" -->")[0]: comment["html_url"]
        for comment in github.issue_comments(number)
        if comment["user"]["login"] == "github-actions[bot]"
    }
    events, submissions, problems = {}, [], []
    for head_sha in _heads(github, number):
        for run in github.check_runs(head_sha):
            record = record_of(run) if (run["external_id"] or "").startswith(MARK) else None
            if not record:
                continue
            for event in (_started(github, record), record):
                if event:
                    events[event["event_id"]] = event
            sealed = SEALED.search(run["output"]["summary"] or "")
            if sealed:
                name = sealed_name(number, head_sha, record["reviewer"])
                submission = matching(github.artifact_texts(name), sealed[1])
                if submission:
                    submissions.append(submission)
                else:
                    problems.append(f"The findings of attempt {record['attempt_id']} are gone.")
    rows, turns = [], {}
    for submission in sorted(submissions, key=lambda item: item["ended_at"]):
        reviewer = submission["reviewer"]
        turns[reviewer] = turns.get(reviewer, 0) + 1
        link = submission["result"].get("link")
        link = link or links.get(f"<!-- {MARK}{submission['attempt']}")
        rows += _rows(number, submission, link, turns[reviewer])
    ordered = sorted(events.values(), key=lambda event: (event["captured_at"], event["event_id"]))
    return Files(
        write_jsonl(ordered) if ordered else "",
        "".join(
            json.dumps({"id": f"pr{number}-{place}", **row}, separators=(",", ":")) + "\n"
            for place, row in enumerate(rows, 1)
        ),
        problems,
    )


if __name__ == "__main__":
    number, folder = int(sys.argv[1]), Path(sys.argv[2])
    targets = [folder / f"pr-{number}.{suffix}" for suffix in ("attempts.jsonl", "jsonl")]
    # An archive already there can hold verdicts, so it is never replaced.
    if any(target.exists() for target in targets):
        sys.exit(f"PR {number} already has an archive in {folder}.")
    try:
        files = archive(GitHub.from_env(), number)
    except Refused as reason:
        sys.exit(str(reason))
    for target, text in zip(targets, files, strict=False):
        target.write_text(text)
    if files.problems:
        sys.exit("\n".join(files.problems))
