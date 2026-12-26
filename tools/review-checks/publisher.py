"""Start owner-requested reviews and publish their results (#237).

This is the trusted half: it runs only code from `main`, holds the token that can write,
and treats a review's result as untrusted text. README.md has the rules.
"""

import hashlib
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path
from typing import NamedTuple

from assign import ASSIGNMENT, MARK, Held, authorship, fork_authorization, select
from attempts import SEALED, closed, notes_of, opened, output, record_of, stamp, supersede
from client import GitHub

# What one finding may hold. A result with anything else is not used at all.
FINDING = {
    "priority": lambda value: value in ("P0", "P1", "P2", "P3"),
    "path": lambda value: type(value) is str,
    "line": lambda value: value is None or (type(value) is int and value > 0),
    "title": lambda value: type(value) is str,
    "body": lambda value: type(value) is str,
}
COMMAND = re.compile(r"@(?P<reviewer>claude|codex) review\b")
ROUTES = {"claude": "claude_action", "codex": "codex_github"}
MAX_RESULT = 1_000_000  # characters
MAX_COMMENT = 60_000  # GitHub allows 65,536


class Refused(Exception):
    """Why nothing was started or published."""


class Sealed(NamedTuple):
    artifact: str
    text: str


def _from_owner(comment: dict) -> bool:
    """Whether the owner typed this. An agent can post in the owner's name through an app."""
    return (
        comment["author_association"] == "OWNER"
        and comment["user"]["type"] == "User"
        and not comment.get("performed_via_github_app")
    )


def _allowed(github, number: int) -> dict:
    """The PR, if its current head may be reviewed and published."""
    pull = github.pull_request(number)
    if pull["state"] != "open" or pull["draft"]:
        raise Refused("The PR is not open and ready.")
    words = fork_authorization(pull)
    if words and not any(
        comment["body"].strip() == words
        and _from_owner(comment)
        and comment["created_at"] == comment["updated_at"]
        for comment in github.issue_comments(number)
    ):
        raise Refused(f"This head is from a fork. The owner has to comment: {words}")
    return pull


def _assigned(github, head_sha: str) -> dict[str, dict]:
    """The newest check of each assigned reviewer, by reviewer."""
    newest = {}
    for run in sorted(github.check_runs(head_sha), key=lambda run: run["id"]):
        external_id = run["external_id"] or ""
        if external_id.startswith(MARK) and run["conclusion"] not in ("cancelled", "stale"):
            newest[run["name"]] = run
    held = newest.pop(ASSIGNMENT, None)
    if held and held["conclusion"] == "failure":
        raise Refused("The reviewer assignment is held for the owner.")
    return {run["external_id"].removeprefix(MARK).split("/")[0]: run for run in newest.values()}


def start(github, event: dict) -> dict:
    """Open one attempt for the owner's request, or raise Refused and write nothing."""
    comment = event["comment"]
    command = COMMAND.match(comment["body"])
    if (
        event["action"] != "created"
        or "pull_request" not in event["issue"]
        or not _from_owner(comment)
        or not command
    ):
        raise Refused("Only the owner's own new comment on a PR starts a review.")
    reviewer = command["reviewer"]
    number = event["issue"]["number"]
    pull = _allowed(github, number)
    head_sha = pull["head"]["sha"]
    run = _assigned(github, head_sha).get(reviewer)
    if run is None:
        raise Refused(f"{reviewer.capitalize()} is not assigned to this head.")
    if run["status"] == "in_progress":
        raise Refused("This review has already started.")
    try:
        roles = authorship(pull, github.pull_request_commits(number))
    except Held as reason:
        raise Refused(f"Authorship is unclear: {reason}") from None
    if reviewer not in select(roles[0], number):
        raise Refused(f"{reviewer.capitalize()} can't review this author's PR.")
    earlier = [
        record
        for other in github.check_runs(head_sha)
        if other["external_id"] == run["external_id"] and (record := record_of(other))
    ]
    record = opened(github, pull, run, reviewer, roles, earlier)
    record["started_at"] = comment["created_at"]
    fields = {
        "status": "in_progress",
        "output": output(
            "Review in progress",
            "The owner started this review.",
            record,
            f"- Route: `{ROUTES[reviewer]}`",
        ),
    }
    if run["status"] == "completed":  # a retry, so keep the earlier outcome
        run = github.create_check_run(
            name=run["name"], head_sha=head_sha, external_id=run["external_id"], **fields
        )
    else:
        run = github.update_check_run(run["id"], **fields)
    # A push before this line may have retired the check before it was written here.
    if github.pull_request(number)["head"]["sha"] != head_sha:
        supersede(github, run, "Superseded", "The PR has a newer commit.")
        raise Refused("The PR has a newer commit.")
    return {
        "attempt": record["attempt_id"],
        "check_run": run["id"],
        "head_sha": head_sha,
        "base_sha": pull["base"]["sha"],
    }


def _unique_keys(pairs: list[tuple]) -> dict:
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("repeated key")
    return found


def _findings(text: str | None) -> list[dict] | None:
    """The findings of an untrusted result, or None if it breaks the contract."""
    if text is None or len(text) > MAX_RESULT:
        return None
    try:
        found = json.loads(text, object_pairs_hook=_unique_keys)
    except (ValueError, RecursionError):
        return None
    if type(found) is not dict or found.keys() != {"findings"}:
        return None
    findings = found["findings"]
    if type(findings) is not list or not all(
        type(item) is dict
        and item.keys() == FINDING.keys()
        and all(valid(item[field]) for field, valid in FINDING.items())
        for item in findings
    ):
        return None
    return findings


def _artifact(number: int, head_sha: str, reviewer: str) -> str:
    return f"review-{number}-{head_sha}-{reviewer}"


def _finish(github, run: dict, status: str, conclusion: str, title: str, why: str, **changes):
    """End the attempt of this check, and record how."""
    record = closed(github, record_of(run), status, **changes)
    github.update_check_run(
        run["id"],
        status="completed",
        conclusion=conclusion,
        output=output(title, why, record, *notes_of(run)),
    )


def _open_check(github, reviewer: str, attempt: dict) -> dict:
    """The check of this attempt, or raise Refused if it no longer waits for a result."""
    runs = github.check_runs(attempt["head_sha"])
    run = next((run for run in runs if run["id"] == attempt["check_run"]), None)
    if (
        run is None
        or run["status"] != "in_progress"
        or not (run["external_id"] or "").startswith(f"{MARK}{reviewer}/")
        or (record_of(run) or {}).get("attempt_id") != attempt["attempt"]
        or SEALED.search(run["output"]["summary"])
    ):
        raise Refused("This attempt is not open.")
    return run


def seal(github, number: int, reviewer: str, attempt: dict, text: str | None) -> Sealed | None:
    """Check one attempt's untrusted result and close it off, without showing it.

    Return what has to be kept as an artifact before release() is called, or None when the
    attempt ended without a usable result. Raise Refused if this attempt isn't open.
    """
    head_sha = attempt["head_sha"]
    run = _open_check(github, reviewer, attempt)
    if github.pull_request(number)["head"]["sha"] != head_sha:
        supersede(github, run, "Superseded", "The PR has a newer commit.")
        return None
    try:
        pull = _allowed(github, number)
    except Refused as reason:
        _finish(github, run, "failed", "failure", "Not published", str(reason))
        return None
    findings = _findings(text)
    if findings is None:
        why = "The review ended without a result in the agreed form."
        _finish(github, run, "failed", "failure", "No usable result", why)
        return None
    sealed = json.dumps(
        {
            "pull_request": number,
            "head_sha": head_sha,
            "base_sha": pull["base"]["sha"],
            "reviewer": reviewer,
            "attempt": attempt["attempt"],
            "ended_at": stamp(github.now()),
            "findings": findings,
        }
    )
    digest = hashlib.sha256(sealed.encode()).hexdigest()
    github.update_check_run(
        run["id"],
        output=output(
            "Sealed until the other review is in",
            "The result is in. It stays hidden until both reviews are sealed, so "
            "neither reviewer can see the other's.",
            record_of(run),
            *notes_of(run),
            f"- Sealed: `sha256:{digest}`",
        ),
    )
    return Sealed(_artifact(number, head_sha, reviewer), sealed)


def release(github, number: int, head_sha: str) -> None:
    """Publish the sealed reviews of this head, if both assigned reviewers have one."""
    runs = _assigned(github, head_sha)
    seals = {
        reviewer: SEALED.search((run["output"] or {}).get("summary") or "")
        for reviewer, run in runs.items()
    }
    if len(seals) != 2 or not all(seals.values()):
        return
    waiting = []
    for reviewer, run in runs.items():
        if run["status"] != "completed":
            texts = github.artifact_texts(_artifact(number, head_sha, reviewer))
            waiting.append((reviewer, run, _matching(texts, seals[reviewer][1])))
    for reviewer, run, submission in waiting:
        # Again for each, because a push can arrive between the two.
        if _allowed(github, number)["head"]["sha"] != head_sha:
            raise Refused("The PR has a newer commit.")
        if submission is None:
            why = "No kept result matches the sealed one."
            _finish(github, run, "failed", "failure", "The sealed result is missing", why)
            continue
        findings = submission["findings"]
        _comment_once(
            github, number, submission["attempt"], _render(reviewer, submission, findings)
        )
        priorities = Counter(finding["priority"] for finding in findings)
        major, minor, trivial = (
            sum(priorities[p] for p in level) for level in (("P0", "P1"), ("P2",), ("P3",))
        )
        if major:
            conclusion, title = "failure", "Major findings"
        elif findings:
            conclusion, title = "neutral", "Minor or Trivial findings only"
        else:
            conclusion, title = "success", "No findings"
        _finish(
            github,
            run,
            "completed",
            conclusion,
            title,
            f"{len(findings)} findings, in a comment on the PR.",
            ended_at=submission["ended_at"],
            major_findings=major,
            minor_findings=minor,
            trivial_findings=trivial,
        )


def _matching(texts: list[str], digest: str) -> dict | None:
    """The kept submission with this digest. Anything else by that name is ignored."""
    for text in texts:
        if hashlib.sha256(text.encode()).hexdigest() == digest:
            return json.loads(text)
    return None


def _comment_once(github, number: int, attempt: str, text: str) -> None:
    """Post the review, unless a run that died later already did."""
    marker = f"<!-- {MARK}{attempt} -->"
    if not any(
        comment["body"].startswith(marker) and comment["user"]["login"] == "github-actions[bot]"
        for comment in github.issue_comments(number)
    ):
        github.create_comment(number, f"{marker}\n{text}")


def _render(reviewer: str, submission: dict, findings: list[dict]) -> str:
    """The review as Markdown, with the reviewer's own words as inert text."""
    parts = [
        f"### {reviewer.capitalize()} review\n\n- Revision: `{submission['head_sha']}`\n"
        f"- Attempt: `{submission['attempt']}`\n- Findings: {len(findings)}\n"
    ]
    size = len(parts[0])
    for shown, finding in enumerate(findings):
        where = finding["path"] + (f":{finding['line']}" if finding["line"] else "")
        words = _inert(f"{where}\n{finding['title']}\n\n{finding['body']}")
        # A fence longer than any run of backticks inside can't be closed from inside.
        fence = "`" * max(3, 1 + max(map(len, re.findall("`+", words)), default=0))
        part = f"\n**{finding['priority']}**\n\n{fence}text\n{words}\n{fence}\n"
        size += len(part)
        if size > MAX_COMMENT:
            parts.append(
                f"\n{len(findings) - shown} more findings are only in the run's artifact.\n"
            )
            break
        parts.append(part)
    return "".join(parts)


def _inert(text: str) -> str:
    """Drop control and formatting characters, and break mentions: a bot reads raw text."""
    kept = "".join(char for char in text if char == "\n" or char.isprintable())
    return kept.replace("@", "@\N{ZERO WIDTH SPACE}")


def _main(command: str, *args: str) -> None:
    github = GitHub.from_env()
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    number = event["issue"]["number"]
    outputs = {}
    if command == "start":
        outputs = start(github, event)
    elif command == "seal":
        reviewer, result, kept = args
        attempt = {
            "attempt": os.environ["ATTEMPT"],
            "check_run": int(os.environ["CHECK_RUN"]),
            "head_sha": os.environ["HEAD_SHA"],
        }
        try:
            text = Path(result).read_text()
        except (OSError, UnicodeDecodeError):
            text = None
        if sealed := seal(github, number, reviewer, attempt, text):
            Path(kept).write_text(sealed.text)
            outputs = {"artifact": sealed.artifact}
    elif command == "release":
        release(github, number, os.environ["HEAD_SHA"])
    else:
        sys.exit(f"unknown command: {command}")
    with open(os.environ["GITHUB_OUTPUT"], "a") as file:
        file.writelines(f"{name}={value}\n" for name, value in outputs.items())


if __name__ == "__main__":
    try:
        _main(*sys.argv[1:])
    except Refused as reason:
        sys.exit(f"::error::{reason}")
