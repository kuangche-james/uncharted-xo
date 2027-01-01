"""Find the evidence that answers one owner-started attempt (#239).

Codex posts a receipt. The owner or the Antigravity app posts a signed-in session's
result. Anyone can comment, so each candidate is checked, and one
that doesn't count is left out with a reason. README.md has the rules.
"""

import json
import re
from datetime import datetime
from itertools import pairwise

from attempts import LIMIT, ROUTE, deadline, elapsed, record_of
from review_attempts import UTC

CODEX = "chatgpt-codex-connector[bot]"
# Google Antigravity for GitHub, observed on PR #308. A display name can be copied.
ANTIGRAVITY_APP_ID = 5080568
MARKER = "<!-- codex-review-receipt:v1 -->"
CLEAN = "Codex Review: Didn't find any major issues."
REVISION = re.compile(r"\*\*Reviewed commit:\*\* `([0-9a-f]{7,40})`")
FINDING = re.compile(r"!\[(P[0-3]) Badge\]\([^)]*\)(?:</sub>)*\s*(.*?)\*\*\s*(.*)", re.DOTALL)
# By the attempt's ID, or by name when Antigravity's result is handed in.
SUBMISSION = re.compile(
    r"/submit-review ([0-9a-f-]{36}|antigravity)\s*```json[ \t\r]*\n(.*?)\n```", re.DOTALL
)
# What Codex posts instead of a review.
PROBLEMS = {
    "quota_exhausted": re.compile(r"reached your Codex usage limits", re.IGNORECASE),
    "unavailable": re.compile(r"^Codex Review: Something went wrong", re.IGNORECASE),
}
# What a Codex review on GitHub assessed (owner, 2026-12-27, #344). Its receipt doesn't say, and
# its docs promise only P0 and P1. It has reported P2 here, but never P3.
CODEX_ASSESSED = ["P0", "P1", "P2"]

PRIORITIES = ("P0", "P1", "P2", "P3")
MALFORMED = "it is not in the agreed form"
MAX_LEFT_OUT = 20
LATE = "it came after the deadline"


def _owner_account(comment: dict) -> bool:
    return comment["author_association"] == "OWNER" and comment["user"]["type"] == "User"


def from_owner(comment: dict) -> bool:
    """Whether the owner typed this. An agent can post in the owner's name through an app."""
    return _owner_account(comment) and comment.get("performed_via_github_app") is None


def unedited_from_owner(comment: dict) -> bool:
    return from_owner(comment) and comment["created_at"] == comment["updated_at"]


def direct_owner(comment):
    return "performed_via_github_app" in comment and unedited_from_owner(comment)


def unique_keys(pairs: list[tuple]) -> dict:
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("repeated key")
    return found


def levels_problem(result: dict) -> str | None:
    """What is wrong with this result or the levels it says it assessed, or None.

    A skipped level may not pass for one without findings, so nothing is assumed (#344).
    """
    if type(result.get("findings")) is not list:
        return MALFORMED
    if "assessed" not in result:
        return "it doesn't say which levels it assessed (`assessed`)"
    assessed = result["assessed"]
    if type(assessed) is not list or any(level not in PRIORITIES for level in assessed):
        return MALFORMED
    if not {"P0", "P1"} <= set(assessed):
        return "it has to assess at least P0 and P1"
    found = [item.get("priority") for item in result["findings"] if type(item) is dict]
    if any(priority in PRIORITIES and priority not in assessed for priority in found):
        return "it has a finding at a level it didn't assess"
    return None


def _codex_findings(comments: list[dict]) -> list[dict] | None:
    """The inline findings, or None when any of them can't be read."""
    found = []
    for comment in comments:
        match = FINDING.search(comment["body"])
        if not match:
            return None
        priority, title, body = match.groups()
        found.append(
            {
                "priority": priority,
                "path": comment["path"],
                "line": comment.get("line") or comment.get("original_line"),
                "title": title.strip(),
                "body": body.split("\nUseful? React with")[0].strip(),
            }
        )
    return found or None


def _codex_result(findings: list[dict] | None) -> dict:
    reported = {finding["priority"] for finding in findings or []}
    return {
        "assessed": CODEX_ASSESSED + sorted(reported - set(CODEX_ASSESSED)),
        "findings": findings,
    }


def _codex_receipts(github, number: int) -> list[dict]:
    """Everything Codex posted as a receipt, for any revision and any request."""
    receipts = [
        {
            "reference": f"issue_comment/{item['id']}",
            "link": item["html_url"],
            "at": item["created_at"],
            "body": item["body"],
            "commit": None,
            "read": lambda item=item: [] if CLEAN in item["body"] else None,
        }
        for item in github.issue_comments(number)
        if item["user"]["login"] == CODEX
    ] + [
        {
            "reference": f"pull_request_review/{item['id']}",
            "link": item["html_url"],
            "at": item["submitted_at"],
            "body": item["body"],
            "commit": item["commit_id"],
            "read": lambda item=item: _codex_findings(github.review_comments(number, item["id"])),
        }
        for item in github.pull_request_reviews(number)
        if item["user"]["login"] == CODEX
    ]
    return sorted((r for r in receipts if MARKER in r["body"]), key=lambda receipt: receipt["at"])


def _about(receipt: dict, head_sha: str) -> str | None:
    """Why this receipt isn't about the head, or None if it is."""
    revision = REVISION.search(receipt["body"])
    if not revision:
        return "it names no revision"
    if not head_sha.startswith(revision[1]) or receipt["commit"] not in (None, head_sha):
        return "it is for another revision"
    return None


def _original_findings(github, number, identifier, problems):
    """Match inline comments before parsing so a damaged row cannot hide a sibling."""
    comments = []
    for position, comment in enumerate(github.pull_request_comments(number), 1):
        parent = comment.get("pull_request_review_id") if isinstance(comment, dict) else None
        if type(parent) is not int or not 0 < parent < 2**63:
            problems.append(f"Unreadable inline comment at position {position} on PR {number}.")
            continue
        if parent != identifier:
            continue
        line, original = comment.get("line"), comment.get("original_line")
        if any(type(n) is not int or n <= 0 for n in (line, original) if n is not None):
            return None
        # A push can move the current line. Compare the reviewed revision.
        comments.append(dict(comment, line=original or line))
    try:
        return _codex_findings(comments)
    except (KeyError, TypeError):
        return None


def unsealed_findings(github, record, summary, problems):
    """Only native reviews carry inline findings. An unsealed upload proves nothing."""
    if record["reviewer"] != "codex" or not record["started_at"]:
        return
    routes = ROUTE.findall(summary)
    route = routes[0] if len(routes) == 1 else ""
    if route == "session":
        return
    chosen = route.partition(" ")[2]
    if route != "codex_github" and not re.fullmatch(
        r"accepted (issue_comment|pull_request_review)/[1-9][0-9]{0,18}", route
    ):
        problems.append(f"Unreadable route for attempt {record['attempt_id']}.")
        return
    if chosen.startswith("issue_comment/"):
        return
    if not chosen:
        if record["ended_at"] is None:
            problems.append(f"Missing end time for attempt {record['attempt_id']}.")
            return
        started = datetime.fromisoformat(record["started_at"])
        ended = datetime.fromisoformat(record["ended_at"])
    number, head = record["pull_request"], record["head_sha"]
    for position, review in enumerate(github.pull_request_reviews(number), 1):
        try:
            identifier = review["id"]
            if type(identifier) is not int or not 0 < identifier < 2**63:
                raise ValueError
            reference = f"pull_request_review/{identifier}"
            if chosen and reference != chosen:
                continue
            login = review["user"]["login"]
            if not isinstance(login, str) or not login.strip():
                raise ValueError
            if login != CODEX:
                continue
            body, commit = review["body"], review["commit_id"]
            if not isinstance(body, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
                raise ValueError
            if MARKER not in body or _about({"body": body, "commit": commit}, head):
                continue
            at = review["submitted_at"]
            if not UTC.fullmatch(at):
                raise ValueError
            submitted = datetime.fromisoformat(at)
            if not chosen and not (started <= submitted <= ended and submitted - started <= LIMIT):
                continue
        except (KeyError, TypeError, ValueError):
            problems.append(f"Unreadable review at position {position} on PR {number}.")
            continue
        findings = _original_findings(github, number, identifier, problems)
        if not findings:
            # A partial review cannot be compared with a released retry.
            problems.append(f"Reconcile unreadable findings at {reference}.")
            continue
        yield {"reference": reference, "findings": findings}


def _unanswered(github, run: dict, receipts: list[dict], started: str) -> bool:
    """Whether an earlier request to Codex could still be the one that gets answered now."""
    # The same PR and reviewer. A corrected author line makes a new assignment ID.
    ours = run["external_id"].rsplit("/", 1)[0]
    asked = [
        record["started_at"]
        for other in github.check_runs(run["head_sha"])
        if other["id"] != run["id"]
        and (other["external_id"] or "").rsplit("/", 1)[0] == ours
        and (record := record_of(other))
        and route_of(other) == "codex_github"
        and record["execution_ref"].startswith("workflow_run/")
    ]
    return not all(
        any(since <= receipt["at"] < until for receipt in receipts)
        for since, until in pairwise([*sorted(asked), started])
    )


def route_of(run: dict) -> str:
    return ROUTE.search(run["output"]["summary"])[1]


def _from_codex(github, number: int, run: dict, record: dict, left_out: list) -> list[dict]:
    head_sha, started = record["head_sha"], record["started_at"]
    receipts = []
    for receipt in _codex_receipts(github, number):
        if why := _about(receipt, head_sha):
            if receipt["at"] >= started:
                left_out.append((receipt["reference"], why))
        else:
            receipts.append(receipt)
    accepted = route_of(run).partition(" ")[2]
    if accepted:
        return [receipt for receipt in receipts if receipt["reference"] == accepted]
    current = []
    for receipt in receipts:
        if receipt["at"] < started:
            left_out.append((receipt["reference"], "it came before this attempt"))
        elif receipt["at"] > deadline(record):
            left_out.append((receipt["reference"], LATE))
        else:
            current.append(receipt)
    if current and _unanswered(github, run, receipts, started):
        # Unreadable on purpose: it may answer the earlier request.
        return [{**receipt, "read": lambda: None} for receipt in current]
    return current


def _problem(github, number: int, started: str) -> dict | None:
    for item in github.issue_comments(number):
        if item["user"]["login"] == CODEX and item["created_at"] >= started:
            for error, words in PROBLEMS.items():
                if words.search(item["body"]):
                    return {"error": error, "reference": f"issue_comment/{item['id']}"}
    return None


def _from_session(github, number: int, run: dict, record: dict, left_out: list) -> list[dict]:
    submitted = route_of(run).partition(" ")[2]  # the one comment that opened this attempt
    found = []
    for item in github.issue_comments(number):
        match = SUBMISSION.fullmatch(item["body"].strip())
        reference = f"issue_comment/{item['id']}"
        if submitted and reference != submitted:
            continue
        if not match or match[1] not in (record["attempt_id"], record["reviewer"]):
            if submitted:
                left_out.append((reference, MALFORMED))
            continue
        try:
            given = json.loads(match[2], object_pairs_hook=unique_keys)
        except (ValueError, RecursionError):
            given = None
        app = item.get("performed_via_github_app")
        via_antigravity = (
            record["reviewer"] == "antigravity"
            and _owner_account(item)
            and isinstance(app, dict)
            and app.get("id") == ANTIGRAVITY_APP_ID
        )
        if not (from_owner(item) or via_antigravity):
            left_out.append((reference, "it was not typed by the owner"))
        elif item["created_at"] != item["updated_at"]:
            left_out.append((reference, "it was edited"))
        elif not submitted and item["created_at"] < record["started_at"]:
            left_out.append((reference, "it came before this attempt"))
        elif not submitted and item["created_at"] > deadline(record):
            left_out.append((reference, LATE))
        elif type(given) is not dict:
            left_out.append((reference, MALFORMED))
        else:
            other = given.pop("head_sha", None) != record["head_sha"]
            if other and not submitted:
                left_out.append((reference, "it is for another revision"))
                continue
            found.append(
                {
                    # Kept for the comment that opened the attempt, which can report paid use.
                    "other_revision": other,
                    "reference": reference,
                    "link": item["html_url"],
                    "given": given,
                    "via_antigravity": via_antigravity,
                }
            )
    return found


def collect(github, number: int, run: dict, valid) -> dict | None:
    """The result of this attempt so far, or None while there is still time for one.

    `valid` says whether a result has the agreed form.
    """
    record = record_of(run)
    left_out: list[tuple[str, str]] = []
    # The owner pointed at one comment, so nothing else can still come.
    chosen = route_of(run).startswith(("accepted", "submitted"))
    by_codex = not route_of(run).startswith(("session", "submitted"))
    if not by_codex:
        found = _from_session(github, number, run, record, left_out)
    else:
        found = _from_codex(github, number, run, record, left_out)
        for receipt in found:
            receipt["given"] = _codex_result(receipt["read"]())
    kept, held = [], []
    # Paid use is reported even when that result can't count.
    paid = any(item["given"].get("subscription_basis") == "not_included" for item in found)
    for item in found:
        if by_codex and item["given"]["findings"] is None:
            if chosen:
                left_out.append((item["reference"], "its findings can't be read"))
            else:
                held.append(item)
        elif item.get("other_revision"):
            left_out.append((item["reference"], "it is for another revision"))
        elif not valid(item["given"]):
            left_out.append((item["reference"], levels_problem(item["given"]) or MALFORMED))
        else:
            item["given"]["assessed"] = sorted(set(item["given"]["assessed"]))
            if any(item["given"] == other["given"] for other in kept):
                left_out.append((item["reference"], "a repeat"))
            else:
                kept.append(item)
    if held or len(kept) > 1:
        answer = {"error": "ambiguous"}
        left_out += [(item["reference"], "held for the owner") for item in kept + held]
    elif kept:
        [item] = kept
        answer = {**item["given"], "reference": item["reference"], "link": item["link"]}
        if item.get("via_antigravity"):
            answer["via_antigravity"] = True
    elif chosen and (left_out or not route_of(run).startswith("submitted")):
        # Without a reason to leave it out, GitHub just doesn't list the submission yet.
        answer = {"error": "failed"}
    elif route_of(run) == "codex_github" and (
        problem := _problem(github, number, record["started_at"])
    ):
        answer = problem
    elif paid:
        answer = {"error": "failed"}
    elif elapsed(github, record) >= LIMIT:
        answer = {"error": "timed_out"}
    else:
        return None
    if paid:
        answer["subscription_basis"] = "not_included"
    return {**answer, "left_out": [list(item) for item in left_out[:MAX_LEFT_OUT]]}
