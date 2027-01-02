"""Start owner-requested reviews and publish their results (#237).

This is the trusted half: it runs only code from `main`, holds the token that can write,
and treats a review's result as untrusted text. README.md has the rules.
"""

import hashlib
import json
import os
import re
import signal
import sys
import time
from collections import Counter
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from typing import NamedTuple

from assign import (
    ADD,
    ASSIGNMENT,
    MARK,
    Assignment,
    DocsOnly,
    NoReviewer,
    Unassigned,
    assign,
    assignment,
    checks_of,
    current_checks,
    fork_authorization,
)
from attempts import (
    LIMIT,
    SEALED,
    attempt_name,
    cancel_run_of,
    closed,
    deadline,
    declared,
    elapsed,
    ended_now,
    instant,
    notes_of,
    opened,
    output,
    record_of,
    supersede,
    verified,
)
from client import GitHub
from receipts import (
    MALFORMED,
    PRIORITIES,
    issue_comments,
    levels_problem,
    readable_comment,
    route_of,
    unedited_from_owner,
    unique_keys,
)
from receipts import collect as find_result
from review_attempts import FIELDS, write_jsonl

# What one finding may hold. A result with anything else is not used at all.
FINDING = {
    "priority": lambda value: value in PRIORITIES,
    "path": lambda value: type(value) is str,
    "line": lambda value: value is None or (type(value) is int and value > 0),
    "title": lambda value: type(value) is str,
    "body": lambda value: type(value) is str,
}
COMMANDS = {
    "claude_action": re.compile(r"@(claude) review\b"),
    "codex_github": re.compile(r"@(codex) review\b"),
    "session": re.compile(r"/start-review (codex|claude|antigravity)\s*\Z"),
    "accepted": re.compile(
        r"/accept-review (codex) ((?:issue_comment|pull_request_review)/[1-9][0-9]{0,18})\s*\Z"
    ),
    # A finished review, handed in without a start (#346).
    "submitted": re.compile(r"/submit-review (antigravity)\s"),
}
STOP = re.compile(
    r"/stop-review (codex|claude|antigravity) (quota|outage|error|unclear)"
    r"(?: (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ))?\s*\Z"
)
STOPS = {"quota": "quota_exhausted", "outage": "unavailable", "error": "failed"}
# The publish job may need this long after the deadline, before an attempt counts as dead.
GRACE = timedelta(minutes=10)
# Seconds between two looks at the PR.
POLL = 30
LOOKUP_BUDGET = (LIMIT + timedelta(minutes=2)).total_seconds()
# GitHub's check list can miss a seal that was just written (#319). How many seconds to keep
# looking for it, and to wait between two looks.
SEAL_LIMIT, SEAL_POLL = 60, 5
# The levels of docs/reviews/README.md.
SEVERITY = {"P0": "major", "P1": "major", "P2": "minor", "P3": "trivial"}
# Whose word a route's result is.
METHODS = {
    "claude_action": "github_api",
    "codex_github": "provider_receipt",
    "session": "owner_attestation",
    "accepted": "owner_attestation",
    "submitted": "owner_attestation",
}
# What a result can say about its session. Each value has the form of the #235 record.
ABOUT = (
    "model",
    "session_id",
    "environment",
    "subscription_basis",
    "input_tokens",
    "cached_tokens",
    "output_tokens",
)
# What only receipts.py may add.
FOUND = {"reference", "link", "left_out", "via_antigravity"}
# What only the Claude workflow's own step may add (claude_result.py).
TIMED = {"ended_at"}
# How an attempt without a usable result ends: conclusion, title and explanation.
FAILURES = {
    "timed_out": ("failure", "Timed out", "No result came within 15 minutes."),
    "quota_exhausted": (
        "neutral",
        "Quota exhausted: review incomplete",
        "The included quota is used up. Only the owner starts another attempt.",
    ),
    "unavailable": ("failure", "Provider outage", "The provider could not run the review."),
    "failed": (
        "failure",
        "No usable result",
        "The review ended without a result in the agreed form.",
    ),
    "ambiguous": (
        "failure",
        "Held for the owner: unclear evidence",
        "The owner accepts one Codex receipt below with `/accept-review codex <reference>`.",
    ),
}
MAX_RESULT = 1_000_000  # characters
MAX_COMMENT = 60_000  # GitHub allows 65,536


class Refused(Exception):
    """Why nothing was started or published."""


class Sealed(NamedTuple):
    artifact: str
    text: str
    kept: bool = False  # an earlier run of this job uploaded it already


def _ready(github, number: int) -> dict:
    pull = github.pull_request(number)
    if pull["state"] != "open" or pull["draft"]:
        raise Refused("The PR is not open and ready.")
    return pull


def _assignment(github, pull: dict) -> Assignment:
    try:
        return assignment(github, pull)
    except Unassigned as reason:
        raise Refused(f"{reason.title}. {reason}") from None


def _allowed(github, number: int) -> dict:
    """The PR, if its current head may be reviewed and published."""
    pull = _ready(github, number)
    words = fork_authorization(pull)
    if words and not any(
        comment["body"].strip() == words and unedited_from_owner(comment)
        for comment in issue_comments(github, number)
    ):
        raise Refused(f"This head is from a fork. The owner has to comment: {words}")
    return pull


def _assigned(github, number: int, head_sha: str) -> dict[str, dict]:
    """The newest check of each assigned reviewer, by reviewer."""
    newest = current_checks(github, number, head_sha)
    held = newest.pop(ASSIGNMENT, None)
    if held and held["conclusion"] == "failure":
        raise Refused("The reviewer assignment is held for the owner.")
    return {run["external_id"].split("/")[-2]: run for run in newest.values()}


def start(github, event: dict) -> dict:
    """Open one attempt for the owner's request, or raise Refused and write nothing.

    Return what the workflow needs next: nothing when the owner only stopped a review or
    added a reviewer.
    """
    comment = event.get("comment")
    if not readable_comment(comment):
        raise Refused("The review command comment is unreadable.")
    route, command = next(
        ((name, m) for name, form in COMMANDS.items() if (m := form.match(comment["body"]))),
        (None, None),
    )
    stopping = STOP.match(comment["body"])
    adding = ADD.match(comment["body"])
    if (
        event["action"] != "created"
        or "pull_request" not in event["issue"]
        or not unedited_from_owner(comment)
        or not (command or stopping or adding)
    ):
        raise Refused("Only the owner's own new comment on a PR is a review command.")
    reviewer = (command or stopping or adding)[1]
    number = event["issue"]["number"]
    if adding:
        _add(github, number, reviewer)
        return {}
    pull = _allowed(github, number)
    head_sha = pull["head"]["sha"]
    run = _assigned(github, number, head_sha).get(reviewer)
    if run is None:
        raise Refused(f"{reviewer.capitalize()} is not assigned to this head.")
    if stopping:
        _stop(github, pull, run, reviewer, comment, *stopping.groups()[1:])
        return {}
    dead = record_of(run) if run["status"] == "in_progress" else None
    replaced = None
    if route == "submitted" and dead and not _sealed(run):
        # The run of that review judges the comment by when it was posted, so this does too.
        on_time = instant(comment["created_at"]) <= deadline(dead)
        if route_of(run) == "session" and on_time and elapsed(github, dead) < LIMIT + GRACE:
            print("This answers the review that the owner started. Its own run picks it up.")
            return {}
        if route_of(run).startswith("submitted"):
            if comment["id"] < int(route_of(run).rpartition("/")[2]):
                raise Refused("A newer result is in already.")
            replaced = run
    if dead and not replaced and (_sealed(run) or elapsed(github, dead) < LIMIT + GRACE):
        raise Refused("This review has already started.")
    record = _new_record(github, pull, run, reviewer, comment)
    detail = command.groups()[1:]
    if route == "submitted":
        record["started_at"] = None  # nobody saw it begin
        detail = [f"issue_comment/{comment['id']}"]
    if dead:
        if not replaced:
            _fail(github, run, {"error": "timed_out"})
            cancel_run_of(github, dead)
        run = {**run, "status": "completed"}
    # The owner confirms the cover before each of these comments (#344).
    record["subscription_basis"] = "included"
    record["provenance"]["subscription_basis"] = declared("included")
    if route == "claude_action":
        record["environment"] = "github_actions"
    fields = {
        "status": "in_progress",
        "output": output(
            "Review in progress",
            "The owner started this review.",
            record,
            f"- Route: `{' '.join([route, *detail])}`",
        ),
    }
    if run["status"] == "completed":  # a retry, so keep the earlier outcome
        run = github.create_check_run(
            name=run["name"], head_sha=head_sha, external_id=run["external_id"], **fields
        )
        if replaced:  # only now, or a failure above would leave no check that counts
            supersede(github, replaced, "Replaced", "The owner handed in another result.")
    else:
        run = github.update_check_run(run["id"], **fields)
    # A push before this line may have retired the check before it was written here.
    if github.pull_request(number)["head"]["sha"] != head_sha:
        supersede(github, run, "Superseded", "The PR has a newer commit.")
        raise Refused("The PR has a newer commit.")
    return {
        "reviewer": reviewer,
        "route": route,
        "attempt": record["attempt_id"],
        "check_run": run["id"],
        "head_sha": head_sha,
        "base_sha": pull["base"]["sha"],
        "record_name": attempt_name(record),
        "record": write_jsonl([record]),
    }


def _add(github, number: int, reviewer: str) -> None:
    """Give the reviewer the owner just named a waiting check. It starts no review."""
    pull = _ready(github, number)  # on a draft, the comment counts once the PR is ready
    try:
        reviewers = assignment(github, pull).reviewers
    except (NoReviewer, DocsOnly):
        reviewers = {}
    except Unassigned as reason:
        raise Refused(f"{reason.title}. {reason}") from None
    if reviewer not in reviewers:
        raise Refused(
            f"Nobody was added. Either {reviewer.capitalize()} wrote this PR and can't review it, "
            "or GitHub doesn't list this comment yet. In that case, comment again."
        )
    assign(github, number)


def _new_record(github, pull: dict, run: dict, reviewer: str, comment: dict) -> dict:
    number, head_sha = pull["number"], pull["head"]["sha"]
    found = _assignment(github, pull)
    if reviewer not in found.reviewers:
        raise Refused(f"{reviewer.capitalize()} is not set to review this PR.")
    earlier = [
        record
        for other in checks_of(github, number, head_sha)
        if other["external_id"] == run["external_id"] and (record := record_of(other))
    ]
    if any(record["status"] == "completed" for record in earlier):
        raise Refused("This review is already complete for this commit.")
    return {
        **opened(github, pull, run, reviewer, found, earlier),
        "started_at": comment["created_at"],
    }


def _stop(github, pull, run, reviewer, comment, cause: str, reset: str | None) -> None:
    """End a waiting or running review on the owner's word, without a result."""
    if run["status"] == "completed" or _sealed(run):
        raise Refused("This review already has its result.")
    if reset and not FIELDS["quota_resets_at"](reset):
        raise Refused("The reset time is not a real time.")
    running = record_of(run)
    if not running:
        record = _new_record(github, pull, run, reviewer, comment)
        run = {**run, "output": output("", "", record, "- Route: `session`")}
    said = f"issue_comment/{comment['id']}"
    evidence = verified(github, "owner_attestation", said)
    if cause == "unclear":
        title = "Blocked: subscription cover is unclear"
        why = "The owner stopped it, because included quota or protection from paid use is unclear."
        withdrawn = {"subscription_basis": None}
        _finish(github, run, "failed", "failure", title, why, withdrawn, evidence)
    else:
        # Codex gives no answer when quota is out, so a later receipt isn't for this request.
        answered = {"reference": said} if cause == "quota" else {}
        _fail(github, run, {"error": STOPS[cause], "resets_at": reset, **answered}, evidence)
    if running:
        cancel_run_of(github, running)


def _sealed(run: dict) -> re.Match | None:
    """The seal on this check, with its digest."""
    return SEALED.search((run["output"] or {}).get("summary") or "")


def _valid(result, added=frozenset()) -> bool:
    """Whether an untrusted result has the agreed form.

    `added` names the fields that only our own code may add. Those in FOUND are built here
    and need no check. The others come from an untrusted job, so their form is checked too.
    """
    if type(result) is not dict or levels_problem(result):
        return False
    extra = result.keys() - {"findings", "assessed"} - (added & FOUND)
    return (
        extra <= {*ABOUT, *added}
        and all(FIELDS[field](result[field]) for field in extra)
        and all(
            type(item) is dict
            and item.keys() == FINDING.keys()
            and all(valid(item[field]) for field, valid in FINDING.items())
            for item in result["findings"]
        )
    )


def _result(text: str | None, on_the_pr: bool) -> dict:
    """The untrusted result, or why there is none."""
    try:
        if text is None or len(text) > MAX_RESULT:
            raise ValueError
        found = json.loads(text, object_pairs_hook=unique_keys)
    except (ValueError, RecursionError):
        found = None
    if _valid(found, FOUND if on_the_pr else TIMED):
        return found
    found = found if type(found) is dict else {}
    ended = None if on_the_pr else found.get("ended_at")
    failure = {"error": "failed", "ended_at": ended if FIELDS["ended_at"](ended) else None}
    if found.get("subscription_basis") == "not_included":
        failure["subscription_basis"] = "not_included"
    if type(found.get("error")) is str and found["error"] in FAILURES:
        reset = found.get("resets_at")
        kept = found if on_the_pr else {**failure, "error": found["error"]}
        return {**kept, "resets_at": reset if FIELDS["quota_resets_at"](reset) else None}
    problem = levels_problem(found)
    if problem and problem != MALFORMED:  # which is what the check says anyway
        failure["why"] = problem
    return failure


def sealed_name(number: int, head_sha: str, reviewer: str) -> str:
    return f"review-{number}-{head_sha}-{reviewer}"


def _kept(github, name: str, attempt: str, on_the_pr: bool) -> str | None:
    """What an earlier run of this job uploaded for the attempt (#338).

    Its seal can be on the check without being in GitHub's list yet, so the file is used
    exactly as it is. Without a clear answer the job stops, and changes nothing.
    """
    try:
        for text in github.run_artifact_texts(name):
            submission = json.loads(text)
            if submission["attempt"] == attempt:
                if not _valid(submission["result"], FOUND if on_the_pr else frozenset()):
                    raise ValueError("it is not in the agreed form")
                return text
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Refused(
            "Can't tell whether this job has kept a result already, so nothing was published. "
            f"Run it again. ({error!r})"
        ) from None
    return None


def _finish(
    github,
    run: dict,
    status: str,
    conclusion: str,
    title: str,
    why: str,
    result: dict | None = None,
    evidence: dict | None = None,
    **changes,
) -> None:
    """End the attempt of this check, and record how and on what evidence."""
    result = result or {}
    record = record_of(run)
    route = route_of(run).split()[0]
    method = "provider_receipt" if result.get("via_antigravity") else METHODS[route]
    reference = result.get("reference", record["execution_ref"])
    if status == "completed":
        evidence = verified(github, method, reference)
    for field in ABOUT:
        if field in result:
            changes[field] = result[field]
    record = closed(github, record, status, evidence, execution_ref=reference, **changes)
    for field in ("model", "subscription_basis"):
        if field in result:
            record["provenance"][field] = declared(result[field])
    if status == "completed" and route != "claude_action":
        # Even when the owner picks a Codex receipt, Codex names the revision itself.
        method = "provider_receipt" if route == "accepted" else method
        record["provenance"] |= dict.fromkeys(
            ("head_sha", "reviewer"), verified(github, method, reference)
        )
    github.update_check_run(
        run["id"],
        status="completed",
        conclusion=conclusion,
        output=output(
            title,
            why,
            record,
            *notes_of(run),
            *_left_out(result),
        ),
    )


def _fail(github, run: dict, result: dict, evidence: dict | None = None, **changes) -> None:
    """End the attempt without a review, for the reason the result gives."""
    error, reset = result["error"], result.get("resets_at")
    conclusion, title, why = FAILURES[error]
    if error == "quota_exhausted":
        why += f" It resets at {reset}." if reset else " The reset time is not known."
    if "why" in result:
        why += f" Its result can't be used: {result['why']}."
    if error == "ambiguous" and route_of(run) == "session":
        why = "The submissions disagree. The owner starts another attempt to settle it."
    _finish(
        github,
        run,
        error,
        conclusion,
        title,
        why,
        result,
        evidence,
        quota_resets_at=reset,
        **changes,
    )


def _left_out(result: dict) -> list[str]:
    return [f"- Left out: `{ref}`: {reason}" for ref, reason in result.get("left_out", [])]


def has_ended(github, number: int, attempt: dict) -> bool:
    """Whether this attempt is sealed or over, so that a repeated job has nothing to seal."""
    return any(
        run["id"] == attempt["check_run"]
        and (record_of(run) or {}).get("attempt_id") == attempt["attempt"]
        and (run["status"] == "completed" or _sealed(run))
        for run in checks_of(github, number, attempt["head_sha"])
    )


def _open_check(github, number: int, reviewer: str, attempt: dict, digest: str = "") -> dict:
    """The check of this attempt, or raise Refused if it no longer waits for a result.

    One that is sealed already counts too if `digest` is that seal's.
    """
    runs = checks_of(github, number, attempt["head_sha"])
    run = next((run for run in runs if run["id"] == attempt["check_run"]), None)
    if digest and run and (sealed := _sealed(run)) and sealed[1] == digest:
        return run
    if (
        run is None
        or run["status"] != "in_progress"
        or run["external_id"].split("/")[-2] != reviewer
        or (record_of(run) or {}).get("attempt_id") != attempt["attempt"]
        or _sealed(run)
    ):
        raise Refused("This attempt is not open.")
    return run


def seal(github, number: int, reviewer: str, attempt: dict, text: str | None) -> Sealed | None:
    """Check one attempt's untrusted result.

    Return what has to be kept as an artifact before mark_sealed() is called, or what an
    earlier run of the job has kept. Return None when the attempt ended without a usable
    result. Raise Refused if this attempt isn't open.
    """
    head_sha = attempt["head_sha"]
    run = _open_check(github, number, reviewer, attempt)
    if github.pull_request(number)["head"]["sha"] != head_sha:
        supersede(github, run, "Superseded", "The PR has a newer commit.")
        return None
    if current_checks(github, number, head_sha)[run["name"]]["id"] != run["id"]:
        # start() made the replacement, but could not close this one.
        supersede(github, run, "Replaced", "The owner handed in another result.")
        return None
    try:
        pull = _allowed(github, number)
    except Refused as reason:
        _finish(github, run, "failed", "failure", "Not published", str(reason))
        return None
    on_the_pr = route_of(run) != "claude_action"
    name = sealed_name(number, head_sha, reviewer)
    if kept := _kept(github, name, attempt["attempt"], on_the_pr):
        return Sealed(name, kept, kept=True)
    result = _result(text, on_the_pr)
    if on_the_pr and result.get("error") == "timed_out" and result.get("recheck"):
        # The review deadline fell in the final sleep. Look for timely receipts before
        # recording a timeout, using the same rules as the receipt job.
        if current := find_result(github, number, run, _valid):
            result = _result(json.dumps(current), on_the_pr)
    elif reviewer == "antigravity" and "reference" in result:
        # The owner and app can both submit between jobs. Recheck either source
        # before sealing. A repeat may change the exclusion notes, never the result.
        current = find_result(github, number, run, _valid) or {}
        if "not_included" in (r.get("subscription_basis") for r in (result, current)):
            # Handled below, also when the report came or went since.
            result = {**result, **current, "subscription_basis": "not_included"}
        elif current.get("error") == "ambiguous":
            result = current
        elif current != {**result, "left_out": current.get("left_out")}:
            why = "The original Antigravity submission changed or is no longer available."
            _finish(github, run, "failed", "failure", "Receipt changed", why)
            return None
        else:
            result = current
    if result.get("subscription_basis") is None:  # it says nothing against the owner's word
        result.pop("subscription_basis", None)
    # When the review ended, which can be long before this runs. It can't be in the future.
    record = record_of(run)
    now = ended_now(github, record)
    ended = result.pop("ended_at", None) or now
    ended = min(max(ended, record["started_at"] or ended, key=instant), now, key=instant)
    if result.get("subscription_basis") == "not_included":
        why = "It was not covered by a subscription, so it doesn't count."
        _finish(
            github, run, "failed", "failure", "Paid use is not allowed", why, result, ended_at=ended
        )
        return None
    # collect() has compared the deadline with the time of a result that is on the PR.
    late = not on_the_pr and instant(ended) >= deadline(record)
    if late and result.get("error", "failed") == "failed":
        result = {"error": "timed_out"}
    if "error" in result:
        _fail(github, run, result, ended_at=ended)
        return None
    sealed = json.dumps(
        {
            "pull_request": number,
            "head_sha": head_sha,
            "base_sha": pull["base"]["sha"],
            "reviewer": reviewer,
            "attempt": attempt["attempt"],
            "ended_at": ended,
            "result": result,
        }
    )
    return Sealed(name, sealed)


def mark_sealed(github, number: int, reviewer: str, attempt: dict, sealed: str) -> None:
    """Show that the result is in. Only once it is kept, or a failed upload would lose it."""
    digest = hashlib.sha256(sealed.encode()).hexdigest()
    run = _open_check(github, number, reviewer, attempt, digest)
    if _sealed(run):
        return  # by an earlier run of this job, whose seal shows only now
    github.update_check_run(
        run["id"],
        output=output(
            "Sealed until every assigned review is in",
            "The result is in. It stays hidden until every assigned review is sealed, so "
            "no reviewer can see another's.",
            record_of(run),
            *notes_of(run),
            *_left_out(json.loads(sealed)["result"]),
            f"- Sealed: `sha256:{digest}`",
        ),
    )


def collect(github, number: int, reviewer: str, attempt: dict) -> str | None:
    """The result that the PR holds for this attempt, or None while it may still come."""
    _, text = _poll(github, number, reviewer, attempt)
    return text


def _poll(github, number: int, reviewer: str, attempt: dict) -> tuple[dict, str | None]:
    """Keep the open check with its result so the last poll can settle a deadline."""
    run = _open_check(github, number, reviewer, attempt)
    found = find_result(github, number, run, _valid)
    return run, None if found is None else json.dumps(found)


def release(github, number: int, head_sha: str) -> list[dict] | None:
    """Publish the sealed reviews of this head, once no assigned reviewer can still seal one.

    One that ended without a result doesn't hold back the others.

    Otherwise publish nothing, and return the assigned checks as they were seen.
    """
    runs = _assigned(github, number, head_sha)
    seals = {reviewer: _sealed(run) for reviewer, run in runs.items()}
    # A check that was just made can be missing from GitHub's list, so this asks who has to be there.
    expected = _assignment(github, github.pull_request(number)).reviewers
    waited_for = [name for name, run in runs.items() if run["status"] != "completed"]
    if (
        expected.keys() - seals.keys()
        or not any(seals.values())
        or not all(seals[name] for name in waited_for)
    ):
        return list(runs.values())
    assigned = {reviewer: run["id"] for reviewer, run in runs.items()}
    waiting = []
    for reviewer, run in runs.items():
        if run["status"] != "completed":
            texts = github.artifact_texts(sealed_name(number, head_sha, reviewer))
            waiting.append((reviewer, run, matching(texts, seals[reviewer][1])))
    for reviewer, run, submission in waiting:
        # Again for each, because a push or a correction can arrive between two of them.
        if _allowed(github, number)["head"]["sha"] != head_sha:
            raise Refused("The PR has a newer commit.")
        now = _assigned(github, number, head_sha)
        if {name: check["id"] for name, check in now.items()} != assigned:
            raise Refused("The assignment changed.")
        if submission is None:
            why = "No kept result matches the sealed one."
            _finish(github, run, "failed", "failure", "The sealed result is missing", why)
            continue
        result = submission["result"]
        if "assessed" not in result:  # sealed by the code before #344
            why = f"The sealed result can't be used: {levels_problem(result)}."
            _finish(github, run, "failed", "failure", "Levels unknown", why)
            continue
        findings = result["findings"]
        skipped = [priority for priority in PRIORITIES if priority not in result["assessed"]]
        where = f"on the PR already: {result.get('link')}"
        if "reference" not in result:
            where = "in a comment on the PR."
            words = _render(reviewer, submission, findings, skipped)
            _comment_once(github, number, submission["attempt"], words)
        levels = Counter(SEVERITY[finding["priority"]] for finding in findings)
        unknown = {SEVERITY[priority] for priority in skipped}
        if levels["major"]:
            conclusion, title = "failure", "Major findings"
        elif findings:
            conclusion, title = "neutral", "Minor or Trivial findings only"
        else:
            conclusion, title = "success", "No findings"
        if skipped:
            title += f", {' and '.join(skipped)} not assessed"
        _finish(
            github,
            run,
            "completed",
            conclusion,
            title,
            f"{len(findings)} findings, {where}",
            result,
            ended_at=submission["ended_at"],
            **{
                f"{level}_findings": None if level in unknown else levels[level]
                for level in ("major", "minor", "trivial")
            },
        )
    return None


def matching(texts: list[str], digest: str) -> dict | None:
    """The kept submission with this digest. Anything else by that name is ignored."""
    for text in texts:
        if hashlib.sha256(text.encode()).hexdigest() == digest:
            return json.loads(text)
    return None


def _marker_fields(item):
    return (
        isinstance(item, dict)
        and isinstance(item.get("body"), str)
        and isinstance(item.get("user"), dict)
    )


def _comment_once(github, number: int, attempt: str, text: str) -> None:
    """Post the review, unless a run that died later already did."""
    marker = f"<!-- {MARK}{attempt} -->"
    if not any(
        comment["body"].startswith(marker)
        and comment["user"].get("login") == "github-actions[bot]"
        # The exact Actions login and marker suffice if GitHub omitted the type.
        and comment["user"].get("type", "Bot") == "Bot"
        for comment in issue_comments(github, number, partial=_marker_fields)
    ):
        github.create_comment(number, f"{marker}\n{text}")


def _render(reviewer: str, submission: dict, findings: list[dict], skipped: list[str]) -> str:
    """The review as Markdown, with the reviewer's own words as inert text."""
    heading = (
        f"### {reviewer.capitalize()} review\n\n- Revision: `{submission['head_sha']}`\n"
        f"- Attempt: `{submission['attempt']}`\n- Findings: {len(findings)}\n"
    )
    if skipped:
        heading += f"- Not assessed: {' and '.join(skipped)}\n"
    parts, size = [heading], len(heading)
    for shown, finding in enumerate(findings):
        where = finding["path"] + (f":{finding['line']}" if finding["line"] else "")
        words = inert(f"{where}\n{finding['title']}\n\n{finding['body']}")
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


def inert(text: str) -> str:
    """Drop control and formatting characters, and break mentions: a bot reads raw text."""
    kept = "".join(char for char in text if char in "\n\t" or char.isprintable())
    return kept.replace("@", "@\N{ZERO WIDTH SPACE}")


@contextmanager
def _limit_lookup(until: float):
    """Interrupt even a paginated lookup on the Linux receipt runner."""

    def expired(*_):
        sys.exit("::error::GitHub did not finish the lookup before the deadline.")

    previous = signal.signal(signal.SIGALRM, expired)
    try:
        remaining = until - time.monotonic()
        if remaining <= 0:
            expired()
        signal.setitimer(signal.ITIMER_REAL, remaining)
        yield
        if time.monotonic() >= until:
            expired()
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def _wait(github, number: int, reviewer: str, attempt: dict) -> str:
    """Bound this job's polling even when the review has no start time."""
    give_up = time.monotonic() + LOOKUP_BUDGET
    last_check = None
    while time.monotonic() < give_up:
        try:
            with _limit_lookup(give_up):
                last_check, text = _poll(github, number, reviewer, attempt)
            if text:
                return text
        except OSError as error:  # GitHub didn't answer, which says nothing about the review
            last_check = None
            print(f"::warning::{error}")
        remaining = give_up - time.monotonic()
        if remaining > 0:
            time.sleep(min(POLL, remaining))
    if last_check:
        record = record_of(last_check)
        if record["started_at"] is None:
            return json.dumps({"error": "failed", "why": "GitHub did not list the result in time"})
        if elapsed(github, record) >= LIMIT:
            return json.dumps({"error": "timed_out", "recheck": True})
    sys.exit("::error::GitHub gave no usable answer before the deadline.")


def release_once_visible(github, number: int, head_sha: str, own: int) -> None:
    """Release the reviews, looking again while this job's own seal is late to show.

    `own` is this job's check. Its seal is the newest, so the other's is not waited for:
    the other publish job shares this one's lock and has looked for its own.
    """
    give_up = time.monotonic() + SEAL_LIMIT
    while (seen := release(github, number, head_sha)) is not None:
        unsealed = [run for run in seen if run["status"] != "completed" and not _sealed(run)]
        mine = [run["name"] for run in unsealed if run["id"] == own]
        if not mine or time.monotonic() > give_up:
            break
        time.sleep(SEAL_POLL)
    else:
        return
    print(f"Not released: {len(seen)} assigned checks are visible.")
    for run in seen:
        # The log is public. The seal's digest is on the check already and tells no result.
        seal = _sealed(run)
        found = f"sha256:{seal[1]}" if seal else "no seal"
        print(f"{run['name']} (check {run['id']}, {run['status']}): {found}")
    if mine:
        raise Refused(
            f"GitHub doesn't show the result of {mine[0]} yet, so nothing was released. If the "
            "steps before this one passed, run this job again once that check says it is sealed. "
            "It needs no new review."
        )


def _main(command: str, *args: str) -> None:
    github = GitHub.from_env()
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    number = event["issue"]["number"]
    outputs = {}
    if command == "start":
        [kept] = args
        outputs = start(github, event)
        Path(kept).write_text(outputs.pop("record", ""))
    elif command == "release":
        own = int(os.environ["CHECK_RUN"])
        release_once_visible(github, number, os.environ["HEAD_SHA"], own)
    else:
        reviewer = os.environ["REVIEWER"]
        attempt = {
            "attempt": os.environ["ATTEMPT"],
            "check_run": int(os.environ["CHECK_RUN"]),
            "head_sha": os.environ["HEAD_SHA"],
        }
        if command == "wait":
            [result] = args
            Path(result).write_text(_wait(github, number, reviewer, attempt))
        elif command == "seal":
            result, kept = args
            if has_ended(github, number, attempt):
                print("This attempt has its result already.")
                return
            try:
                text = Path(result).read_text()
            except (OSError, UnicodeDecodeError):
                text = None
            if sealed := seal(github, number, reviewer, attempt, text):
                Path(kept).write_text(sealed.text)
                outputs = {"artifact": sealed.artifact}
                if not sealed.kept:
                    outputs["upload"] = sealed.artifact
        elif command == "mark":
            [kept] = args
            mark_sealed(github, number, reviewer, attempt, Path(kept).read_text())
        else:
            sys.exit(f"unknown command: {command}")
    with open(os.environ["GITHUB_OUTPUT"], "a") as file:
        file.writelines(f"{name}={value}\n" for name, value in outputs.items())


if __name__ == "__main__":
    try:
        _main(*sys.argv[1:])
    except Refused as reason:
        sys.exit(f"::error::{reason}")
