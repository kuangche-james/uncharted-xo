"""Find the evidence that answers one owner-started attempt (#239).

Codex posts a receipt. The owner or the Antigravity app posts a signed-in session's
result. Anyone can comment, so each candidate is checked, and one
that doesn't count is left out with a reason. README.md has the rules.
"""

import json
import re
import sys
from datetime import datetime
from itertools import pairwise
from urllib.parse import urlsplit

from attempts import LIMIT, REPOSITORY, ROUTE, deadline, elapsed, instant, record_of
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


def known_author(comment):
    """Recognize GitHub author metadata before discarding unrelated evidence."""
    user = comment.get("user")
    return (
        isinstance(user, dict)
        and user.get("type") in ("User", "Bot", "Organization", "Mannequin")
        and comment.get("author_association") in (
            "OWNER", "COLLABORATOR", "CONTRIBUTOR", "FIRST_TIMER",
            "FIRST_TIME_CONTRIBUTOR", "MANNEQUIN", "MEMBER", "NONE",
        )
    )


def _github_id(value) -> bool:
    return type(value) is int and 0 < value < 2**63


def _login(item) -> str | None:
    """Who posted this, or None if GitHub's answer doesn't say."""
    user = item.get("user") if isinstance(item, dict) else None
    login = user.get("login") if isinstance(user, dict) else None
    return login if isinstance(login, str) and login.strip() else None


def identified_comment(item) -> bool:
    """The rule that live collection and the archive share: it has an ID, an author and words.

    Each adds only what it relies on. A live comment can give credit or start a review, so
    it also needs its author's standing, its times and a link. The archive only looks up
    what was released before. A gap in any other comment must not block a whole batch.
    """
    return (
        _login(item) is not None
        and _github_id(item.get("id"))
        and isinstance(item.get("body"), str)
    )


def _whole_second(at) -> bool:
    """GitHub's own form. In it, the order of the texts is the order of the times."""
    if not isinstance(at, str) or len(at) != 20 or not UTC.fullmatch(at):
        return False
    try:
        datetime.fromisoformat(at)
    except ValueError:
        return False
    return True


def _comment_metadata(item) -> bool:
    if not identified_comment(item) or not known_author(item):
        return False
    user = item["user"]
    login = user["login"]
    if login in (CODEX, "github-actions[bot]") and user["type"] != "Bot":
        return False
    if item["author_association"] == "OWNER":
        # Missing app provenance cannot prove that the owner typed a command.
        if login != REPOSITORY.split("/")[0] or "performed_via_github_app" not in item:
            return False
    app = item.get("performed_via_github_app")
    if app is not None and not (isinstance(app, dict) and _github_id(app.get("id"))):
        return False
    created, updated = item.get("created_at"), item.get("updated_at")
    return _whole_second(created) and _whole_second(updated) and created <= updated


def _usable_link(item) -> bool:
    link = item.get("html_url")
    if not isinstance(link, str) or not re.fullmatch(r"https://\S+", link):
        return False
    try:
        url = urlsplit(link)
    except ValueError:
        return False
    return bool(re.fullmatch(r"[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+", url.netloc) and url.path.strip("/"))


def readable_comment(item) -> bool:
    return _comment_metadata(item) and _usable_link(item)


def issue_comments(github, number: int, *, partial=None) -> list[dict]:
    """Warn by position. Only recovery and cost checks can use a partial row."""
    readable, bad = [], []
    for position, item in enumerate(github.issue_comments(number), 1):
        if not readable_comment(item):
            bad.append(str(position))
            if partial is None or not partial(item):
                continue
        readable.append(item)
    if bad:
        print("::warning::unreadable issue comments at positions " + ", ".join(bad), file=sys.stderr)
    return readable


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


def _codex_findings(comments: list[dict], *, original=False) -> list[dict] | None:
    """The inline findings, or None when any of them can't be read."""
    found = []
    for comment in comments:
        # A partial review could wrongly match a released retry.
        if not isinstance(comment, dict) or not isinstance(comment.get("body"), str):
            return None
        if not isinstance(comment.get("path"), str) or not comment["path"]:
            return None
        match = FINDING.search(comment["body"])
        if not match:
            return None
        priority, title, body = match.groups()
        # GitHub can move the current line after a push.
        line, initial = comment.get("line"), comment.get("original_line")
        if original and any(type(n) is not int or n <= 0 for n in (line, initial) if n is not None):
            return None
        found.append(
            {
                "priority": priority,
                "path": comment["path"],
                "line": (initial or line) if original else (line or initial),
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


def _reviews_by_codex(reviews, bad: list[str]):
    """Codex's reviews with their positions. An item whose author can't be read goes to `bad`."""
    for position, item in enumerate(reviews, 1):
        if isinstance(item, dict) and "user" in item and item["user"] is None:
            continue  # a deleted account, so not Codex
        login = _login(item)
        if login is None:
            bad.append(str(position))
        elif login == CODEX:
            yield position, item


def _may_be_for_head(item: dict, head_sha: str) -> bool:
    """Whether nothing in an unreadable review shows that it is about something else."""
    commit, body = item.get("commit_id"), item.get("body")
    if _full_sha(commit) and commit != head_sha:
        return False
    return not isinstance(body, str) or (MARKER in body and not _about(body, head_sha))


def _readable_reviews(github, number: int, record: dict, left_out: list) -> list[dict]:
    """Codex's reviews. One that can't be read is named by position and hides no other.

    `left_out` gets those that could answer this attempt.
    """
    started = instant(record["started_at"])
    readable, bad = [], []
    for position, item in _reviews_by_codex(github.pull_request_reviews(number), bad):
        timed = _whole_second(item.get("submitted_at"))
        if timed and identified_comment(item) and _usable_link(item):
            readable.append(item)
        else:
            bad.append(str(position))
            since = not timed or instant(item["submitted_at"]) >= started
            if since and _may_be_for_head(item, record["head_sha"]):
                reason = f"position {position} on the PR can't be read"
                left_out.append(("pull_request_review", reason))
    if bad:
        print("::warning::unreadable reviews at positions " + ", ".join(bad), file=sys.stderr)
    return readable


def _codex_receipts(github, number: int, record: dict, left_out: list) -> list[dict]:
    """Everything Codex posted as a receipt, for any revision and any request."""
    receipts = [
        {
            "reference": f"issue_comment/{item['id']}",
            "link": item["html_url"],
            "at": item["created_at"],
            "body": item["body"],
            "read": lambda item=item: [] if CLEAN in item["body"] else None,
        }
        for item in issue_comments(github, number)
        if item["user"]["login"] == CODEX
    ] + [
        {
            "reference": f"pull_request_review/{item['id']}",
            "link": item["html_url"],
            "at": item["submitted_at"],
            "body": item["body"],
            # An issue comment has no such field. A review without a usable one can't count (#499).
            "commit": item.get("commit_id"),
            "read": lambda item=item: _codex_findings(github.review_comments(number, item["id"])),
        }
        for item in _readable_reviews(github, number, record, left_out)
    ]
    return sorted((r for r in receipts if MARKER in r["body"]), key=lambda receipt: receipt["at"])


def _about(body: str, head_sha: str) -> str | None:
    """Why the words of this receipt aren't about the head, or None if they are."""
    revision = REVISION.search(body)
    if not revision:
        return "it names no revision"
    if not head_sha.startswith(revision[1]):
        return "it is for another revision"
    return None


def _full_sha(commit) -> bool:
    return isinstance(commit, str) and re.fullmatch(r"[0-9a-f]{40}", commit) is not None


def _not_for_head(receipt: dict, head_sha: str) -> str | None:
    """Why this receipt can't count for the head. A review's words alone never prove it."""
    if why := _about(receipt["body"], head_sha):
        return why
    if "commit" not in receipt or receipt["commit"] == head_sha:
        return None
    wrong = (
        "GitHub's commit ID for it is another revision"
        if _full_sha(receipt["commit"])
        else "GitHub gives no usable commit ID for it"
    )
    return f"{wrong}. See {receipt['link']}"


def _inline_by_review(comments, problems):
    by_review, bad = {}, []
    for position, comment in enumerate(comments, 1):
        review_id = comment.get("pull_request_review_id") if isinstance(comment, dict) else None
        if type(review_id) is int and 0 < review_id < 2**63:
            by_review.setdefault(review_id, []).append(comment)
        else:
            bad.append(str(position))
    if bad:
        problems.append("unreadable inline comments at positions " + ", ".join(bad))
    return by_review


def _public_reviews(reviews, head, started, ended, selected, problems):
    """Verify the account and both revision markers before reading any findings."""
    bad = []
    for position, item in _reviews_by_codex(reviews, bad):
        try:
            commit = item.get("commit_id")
            if _full_sha(commit) and commit != head:
                continue
            # Any reliable exclusion suffices, even if other fields are unreadable.
            review_id = item.get("id")
            valid_id = _github_id(review_id)
            if selected and valid_id and selected != f"pull_request_review/{review_id}":
                continue
            body = item.get("body")
            if isinstance(body, str) and (MARKER not in body or _about(body, head)):
                continue
            at = item["submitted_at"]
            if not UTC.fullmatch(at):
                raise ValueError()
            at = instant(at)
            if at > ended or (not selected and not started <= at <= started + LIMIT):
                continue
            # A matching body makes this a candidate, but cannot prove its revision.
            if not valid_id or not isinstance(body, str) or commit != head:
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            bad.append(str(position))
            continue
        yield review_id
    if bad:
        problems.append("unreadable reviews at positions " + ", ".join(bad))


def public_findings(github, number, record, summary, problems):
    """Look for a public Codex review even if the workflow never recorded a seal."""
    routes = ROUTE.findall(summary)
    route = routes[0] if len(routes) == 1 else ""
    if route == "session":
        return
    if route != "codex_github" and not re.fullmatch(
        r"accepted (issue_comment|pull_request_review)/[1-9][0-9]{0,18}", route
    ):
        problems.append(f"Unclear Codex route for attempt {record['attempt_id']}.")
        return
    selected = route.partition(" ")[2]
    if selected.startswith("issue_comment/"):
        return
    pending = record["status"] == "pending"
    if not record["started_at"] or not (record["ended_at"] or pending):
        detail = f" (requested {selected})" if selected else ""
        problems.append(f"Missing Codex request times for attempt {record['attempt_id']}{detail}.")
        return
    started = instant(record["started_at"])
    # A pending attempt has no end (#478). This bounds the search and is never recorded.
    ended = started + LIMIT if pending else instant(record["ended_at"])
    by_review = None
    reviews = github.pull_request_reviews(number)
    for review_id in _public_reviews(reviews, record["head_sha"], started, ended, selected, problems):
        reference = f"pull_request_review/{review_id}"
        if by_review is None:
            by_review = _inline_by_review(github.inline_comments(number), problems)
        comments = by_review.get(review_id, [])
        yield {"reference": reference, "findings": _codex_findings(comments, original=True)}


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
        any(since <= instant(receipt["at"]) < until for receipt in receipts)
        for since, until in pairwise(sorted(map(instant, asked)) + [instant(started)])
    )


def route_of(run: dict) -> str:
    return ROUTE.search(run["output"]["summary"])[1]


def _from_codex(github, number: int, run: dict, record: dict, left_out: list) -> list[dict]:
    head_sha, started = record["head_sha"], record["started_at"]
    accepted = route_of(run).partition(" ")[2]
    posted = _codex_receipts(github, number, record, left_out)
    unreadable = bool(left_out)
    receipts, doubtful = [], False
    for receipt in posted:
        if why := _not_for_head(receipt, head_sha):
            if instant(receipt["at"]) >= instant(started) or receipt["reference"] == accepted:
                left_out.append((receipt["reference"], why))
                # Its words name this head, and GitHub doesn't say otherwise.
                if not _about(receipt["body"], head_sha) and not _full_sha(receipt["commit"]):
                    doubtful = True
        else:
            receipts.append(receipt)
    if accepted:
        chosen = [receipt for receipt in receipts if receipt["reference"] == accepted]
        if not chosen and all(reference != accepted for reference, _ in left_out):
            left_out.append((accepted, "it can't be read or isn't on the PR"))
        return chosen
    current = []
    for receipt in receipts:
        if instant(receipt["at"]) < instant(started):
            left_out.append((receipt["reference"], "it came before this attempt"))
        elif instant(receipt["at"]) > deadline(record):
            left_out.append((receipt["reference"], LATE))
        else:
            current.append(receipt)
    if current and (doubtful or _unanswered(github, run, receipts, started)):
        # Unreadable on purpose: it may answer the earlier request, or hide that the
        # review without a usable commit ID says something else about this head.
        return [{**receipt, "read": lambda: None} for receipt in current]
    if unreadable:
        # Findings still count (#500). A clean comment doesn't prove that there are none.
        return [
            {**receipt, "read": lambda: None} if "commit" not in receipt else receipt
            for receipt in current
        ]
    return current


def _problem(github, number: int, started: str) -> dict | None:
    for item in issue_comments(github, number):
        if item["user"]["login"] == CODEX and instant(item["created_at"]) >= instant(started):
            for error, words in PROBLEMS.items():
                if words.search(item["body"]):
                    return {"error": error, "reference": f"issue_comment/{item['id']}"}
    return None


def _from_session(github, number: int, run: dict, record: dict, left_out: list) -> list[dict]:
    submitted = route_of(run).partition(" ")[2]  # the one comment that opened this attempt
    found = []
    # An authenticated report of paid use still matters without a working link.
    for item in issue_comments(github, number, partial=_comment_metadata):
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
        elif not submitted and instant(item["created_at"]) < instant(record["started_at"]):
            left_out.append((reference, "it came before this attempt"))
        elif not submitted and instant(item["created_at"]) > deadline(record):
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
                    "link": item["html_url"] if _usable_link(item) else None,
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
        elif (not by_codex and not item["link"]) or not valid(item["given"]):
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
    elif record["started_at"] is not None and elapsed(github, record) >= LIMIT:
        answer = {"error": "timed_out"}
    else:
        return None
    if paid:
        answer["subscription_basis"] = "not_included"
    return {**answer, "left_out": [list(item) for item in left_out[:MAX_LEFT_OUT]]}
