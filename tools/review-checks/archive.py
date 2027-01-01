"""Copy a merged pull request's reviews into two JSONL files (#239).

It only reads GitHub. The owner's archive PR commits the files, so nothing is ever pushed
to the reviewed branch.
"""

import json
import os
import re
import sys
from collections import Counter
from pathlib import Path
from typing import NamedTuple

from assign import MARK, checks_of
from attempts import ROUTE, SEALED, attempt_name, record_of
from client import GitHub
from publisher import COMMANDS, SEVERITY, STOP, STOPS, Refused, inert, matching, sealed_name
from receipts import direct_owner, from_owner, public_findings
from review_attempts import InvalidRecord, read_jsonl, write_jsonl

REVIEWED = r"review-(?:attempt-)?{number}-([0-9a-f]{{40}})-.*"
FIXED = (
    "pull_request", "assignment_id", "attempt_id", "attempt_number", "retry_of",
    "reviewer", "head_sha", "started_at",
)


class Files(NamedTuple):
    attempts: str
    findings: str
    problems: list[str]
    clean_sources: set[str]


def reviewed_commits(github, number: int) -> tuple[list[str], list[str]]:
    """The PR's commits, and other ones that were reviewed before a force push."""
    commits = [commit["sha"] for commit in github.pull_request_commits(number)]
    # Any workflow can upload an artifact, so its name can be anything.
    form = re.compile(REVIEWED.format(number=number))
    names = map(form.fullmatch, github.artifact_names("review-"))
    return commits, sorted({name[1] for name in names if name} - set(commits))


def matches_start(first, record):
    return (
        first["status"] == "pending"
        and first["classification"] == "sanitized_history"
        and all(first[field] == record[field] for field in FIXED)
    )


def _starts(github, record: dict, events: dict):
    """Any workflow can upload, so check each proposed start against its outcome."""
    for text in github.artifact_texts(attempt_name(record)):
        try:
            [first] = read_jsonl(text)
        except (InvalidRecord, ValueError):
            continue
        if first["event_id"] not in events and matches_start(first, record):
            yield first


def _matching_starts(github, outcomes, events):
    # A check always owns its ID. Two different uploads claiming the same
    # remaining ID cannot settle which one is genuine, even across attempts.
    candidates = {}
    for record, _ in outcomes:
        for start in _starts(github, record, events):
            key = start["event_id"]
            if candidates.setdefault(key, start) != start:
                candidates[key] = None
    starts = {}
    for candidate in candidates.values():
        if candidate:
            starts.setdefault(candidate["attempt_id"], []).append(candidate)
    return starts


def _readable_comment(c):
    if not isinstance(c, dict) or not isinstance(c.get("user"), dict):
        return False
    if type(c.get("id")) is not int or not 0 < c["id"] < 2**63:
        return False
    login = c["user"].get("login")
    body = c.get("body")
    if not isinstance(login, str) or not login.strip() or not isinstance(body, str):
        return False
    if login == "github-actions[bot]" and not isinstance(c.get("html_url"), str):
        return False
    if COMMANDS["session"].match(body) or STOP.match(body):
        fields = (
            c["user"].get("type"), c.get("author_association"),
            c.get("created_at"), c.get("updated_at"),
        )
        return all(isinstance(value, str) and value for value in fields)
    return True


def readable_comments(github, number):
    """Keep usable receipts and commands, reporting gaps by original position."""
    comments, bad = [], []
    for i, comment in enumerate(github.issue_comments(number), 1):
        if _readable_comment(comment):
            comments.append(comment)
        else:
            bad.append(str(i))
    problem = "unreadable comments at positions " + ", ".join(bad) if bad else None
    return comments, problem


def stopped_waiting(event, summary, comments):
    """publisher._stop can end a waiting assignment before a start event exists."""
    proof = event["provenance"]["status"]
    if proof["method"] != "owner_attestation" or event["subscription_basis"] is not None:
        return False
    # Waiting stops have a synthetic session route. A running review can
    # start in the same second, and "unclear" clears its subscription too.
    if not isinstance(summary, str) or ROUTE.findall(summary) != ["session"]:
        return False
    if any(
        (start := COMMANDS["session"].match(c["body"]))
        and c["created_at"] == event["started_at"]
        and start[1] == event["reviewer"]
        and from_owner(c)
        for c in comments
    ):
        return False
    return any(
        # Only quota also changes execution_ref from the workflow to the comment.
        proof["reference"] == f"issue_comment/{c['id']}"
        and (stop := STOP.match(c["body"]))
        and event["started_at"] == c["created_at"]
        and direct_owner(c)
        and stop[1] == event["reviewer"]
        and STOPS.get(stop[2], "failed") == event["status"]
        and (stop[2] != "quota" or event["execution_ref"] == proof["reference"])
        for c in comments
    )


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


def _same_receipt(record, result, released):
    """A retry can release a native review that the earlier check could not."""
    return (
        record["reviewer"] == released["reviewer"]
        and record["head_sha"] == released["head_sha"]
        and result.get("reference") == released["result"].get("reference")
        and result["findings"] == released["result"]["findings"]
    )


def archive(github, number: int) -> Files:
    """Every attempt and every finding of this PR, and what could not be found."""
    if not github.pull_request(number)["merged"]:
        raise Refused("The PR is not merged yet.")
    comments, problem = readable_comments(github, number)
    problems = [problem] if problem else []
    links = {
        comment["body"].split(" -->")[0]: comment["html_url"]
        for comment in comments
        if comment["user"]["login"] == "github-actions[bot]"
    }
    events, submissions = {}, []
    need_starts = []
    interrupted, clean_sources = [], set()
    attempts = set()
    requests, unsealed = Counter(), set()
    commits, replaced = reviewed_commits(github, number)
    for head_sha in [*commits, *replaced]:
        runs = checks_of(github, number, head_sha)
        if head_sha in replaced and not runs:
            problems.append(f"An artifact names commit {head_sha}, which has no checks.")
        for run in runs:
            record = record_of(run)
            if not record:
                if (run.get("output") or {}).get("text"):
                    problems.append(f"Unreadable attempt on {head_sha}, check {run['id']}.")
                continue
            attempt = record["attempt_id"]
            if attempt in attempts:
                problems.append(f"duplicate attempt {attempt}.")
                continue
            attempts.add(attempt)
            if record["pull_request"] != number or record["head_sha"] != head_sha:
                problems.append(f"Wrong PR or revision for attempt {attempt}.")
                continue
            summary = run["output"].get("summary") or ""
            if events.setdefault(record["event_id"], record) != record:
                problems.append(f"Conflicting event for attempt {attempt}.")
            elif record["status"] != "pending":
                need_starts.append((record, summary))
            completed = record["status"] == "completed"
            sealed = SEALED.search(summary)
            if record["reviewer"] == "codex" and ROUTE.findall(summary) == ["codex_github"]:
                requests[head_sha] += 1
                if not sealed:
                    unsealed.add(attempt)
            if not sealed:
                if completed:
                    problems.append(f"Missing seal for attempt {attempt}.")
                elif record["reviewer"] == "codex" and record["status"] != "pending":
                    for result in public_findings(github, number, record, summary, problems):
                        interrupted.append((record, result, None))
                continue
            # Claude in Actions can publish only through the bot comment.
            comment = links.get(f"<!-- {MARK}{attempt}")
            route = ROUTE.search(summary)
            if not completed and not comment and route and route[1] == "claude_action":
                continue
            name = sealed_name(number, head_sha, record["reviewer"])
            submission = matching(github.artifact_texts(name), sealed[1])
            if not submission:
                if comment and not completed:
                    problems.append(f"Missing sealed result for attempt {attempt}. See {comment}.")
                else:
                    problems.append(f"The findings of attempt {attempt} are gone.")
            elif completed:
                # Only released reviews advance the round, including clean ones.
                submissions.append(submission)
            else:
                result = submission["result"]
                if (
                    record["reviewer"] == "antigravity"
                    and record["started_at"] is None
                    and ROUTE.findall(summary) != [f"submitted {result.get('reference')}"]
                ):
                    problems.append(
                        f"Submission route disagrees with sealed result for attempt {attempt}."
                    )
                interrupted.append((record, result, comment))

    starts = _matching_starts(github, need_starts, events)
    for record, summary in need_starts:
        matches = starts.get(record["attempt_id"], [])
        if len(matches) > 1:
            problems.append(f"ambiguous start for {record['attempt_id']}")
        elif matches:
            [first] = matches
            events[first["event_id"]] = first
        elif not stopped_waiting(record, summary, comments):
            problems.append(f"missing start artifact for {record['attempt_id']}")

    # Public receipts can precede the final check update. Account for clean
    # comments without assigning a round. A retry can release the same receipt.
    for prior, result, comment in interrupted:
        reference = result.get("reference")
        if not (reference or comment):
            continue
        attempt = prior["attempt_id"]
        if result["findings"] == []:
            clean_sources.add(reference or f"<!-- {MARK}{attempt} -->")
        elif not reference or not any(_same_receipt(prior, result, done) for done in submissions):
            # A native reply has no attempt ID. During a retry it could still
            # be answering a previous request for this revision.
            target = f"incomplete attempt {attempt}"
            if attempt in unsealed and requests[prior["head_sha"]] > 1:
                target = f"multiple requests on {prior['head_sha']}"
            problems.append(f"Reconcile findings at {reference or comment} for {target}.")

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
        clean_sources,
    )


def save(target: Path, text: str) -> None:
    """Write a file that is either whole or not there, also after a power cut."""
    partial = target.with_name(target.name + ".partial")
    with partial.open("w") as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    partial.rename(target)
    folder = os.open(target.parent, os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


def main(github, number: int, folder: Path) -> None:
    targets = [folder / f"pr-{number}.{suffix}" for suffix in ("attempts.jsonl", "jsonl")]
    try:
        files = archive(github, number)
    except Refused as reason:
        sys.exit(str(reason))
    texts = dict(zip(targets, (files.attempts, files.findings), strict=True))
    # An archive already there can hold verdicts, so it is never replaced. One that a run
    # left half done is completed.
    if any(target.exists() and target.read_text() != text for target, text in texts.items()):
        sys.exit(f"PR {number} already has an archive in {folder}.")
    for target, text in texts.items():
        save(target, text)
    if files.problems:
        sys.exit("\n".join(files.problems))


if __name__ == "__main__":
    main(GitHub.from_env(), int(sys.argv[1]), Path(sys.argv[2]))
