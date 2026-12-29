"""Owner questions and delegated evidence keyed by source ID, before renumbering."""

import hashlib
import json
import re
from datetime import datetime

from assign import REVIEWERS
from audit import VERDICTS
from publisher import MAX_COMMENT, inert
from receipts import _owner_account, unique_keys

TITLE = "## Owner Decision (agent-posted)"
REPO = "kuangche-james/uncharted-xo"


def groups(rows):
    """One card per defect, with only the independent reports eligible for attribution."""
    cards = {}
    bad = []
    for key, row in rows.items():
        try:
            if (
                row["stage"] in ("self-review", "ci", "owner")
                and row["reviewer"] not in REVIEWERS
            ):
                continue
            priority = row["severity_raw"]
            prefix = f"{row['reviewer']}:{row['reviewed_sha']}:{row['round']}:"
            fix = row["fixed_in"]
            resolution = row["resolution"]
            pattern = {"fixed": r"[a-f0-9]{7}", "filed": r"#[1-9][0-9]*"}.get(
                resolution
            )
            root = row["same_as"]
            if not (
                row["stage"] == "post-pr"
                and row["reviewer"] in REVIEWERS
                and priority in ("P0", "P1", "P2", "P3")
                and type(row["round"]) is int
                and 0 < row["round"] < 2**63
                and key.startswith(prefix)
                and re.fullmatch(r"[a-z]+:[a-f0-9]{7}:[1-9][0-9]*:[1-9][0-9]*", key)
                and row["verdict_by"] == "agent"
                and row["verdict"] in VERDICTS
                and isinstance(row["summary"], str)
                and row["summary"].strip()
                and (
                    re.fullmatch(pattern, fix)
                    if pattern
                    else (
                        resolution in ("open", "accepted-risk", "answered")
                        and fix is None
                    )
                )
                and (root is None or rows[root]["same_as"] is None)
            ):
                raise ValueError
            if priority != "P3":
                cards.setdefault(root or key, []).append(key)
        except (KeyError, ValueError, TypeError, AttributeError):
            bad.append(str(key))
    # An incomplete set would silently omit questions from an owner's authorization.
    if bad:
        raise ValueError("invalid source rows: " + ", ".join(bad))
    return sorted(sorted(card) for card in cards.values())


def _scope(rows, keys):
    return set(keys) | {rows[key]["same_as"] or key for key in keys}


def preview(pull, rows, answers, *, evidence):
    """Render exactly what the owner authorizes. An answer is a clarified verdict."""
    cards = groups(rows)
    keys = [key for card in cards for key in card]
    if set(keys) != answers.keys() or any(
        not isinstance(v, str) or v not in VERDICTS for v in answers.values()
    ):
        raise ValueError("clarify every eligible verdict before publication")
    if not keys:
        return ""
    head = pull["head"]["sha"]
    if (
        type(pull["number"]) is not int
        or pull["number"] <= 0
        or pull["base"]["repo"]["full_name"] != REPO
        or not re.fullmatch("[0-9a-f]{40}", head)
    ):
        raise ValueError("wrong repository or head")
    lines = [
        TITLE,
        "",
        f"Posted by the agent for {REPO} #{pull['number']} at `{head}`.",
        "The owner explicitly approved this summary in session.",
        "",
    ]
    for card in cards:
        verdict = answers[card[0]]
        if any(answers[key] != verdict for key in card):
            raise ValueError("conflicting verdicts for one defect")
        for key in card:
            row = rows[key]
            summary = " ".join(inert(row["summary"]).split()).replace("`", "'")
            fix = f" {row['fixed_in']}" if row["fixed_in"] else ""
            lines.append(
                f"- {row['severity_raw']} `{summary}` — **{verdict}** "
                f"({row['resolution']}{fix}) · `{key}`"
            )
    snapshot = json.dumps(
        {key: (rows[key], evidence[key]) for key in _scope(rows, keys)},
        sort_keys=True,
        allow_nan=False,
    )
    fingerprint = hashlib.sha256(snapshot.encode()).hexdigest()
    lines += [
        "",
        f"Evidence `{fingerprint}`",
        "",
        "<!-- xo-owner-verdicts "
        + json.dumps(answers, sort_keys=True, separators=(",", ":"))
        + " -->",
    ]
    body = "\n".join(lines)
    if len(body) > MAX_COMMENT:
        raise ValueError("decision comment too long for a single publication")
    return body


def _time(comment, pull):
    created = datetime.strptime(comment["created_at"], "%Y-%m-%dT%H:%M:%SZ")
    if comment["created_at"] != comment["updated_at"] or (
        pull["merged_at"]
        and created >= datetime.strptime(pull["merged_at"], "%Y-%m-%dT%H:%M:%SZ")
    ):
        raise ValueError("edited or late decision evidence")
    return created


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


def _proposals(comments):
    found, bad = [], []
    for index, comment in enumerate(comments, 1):
        try:
            body = comment["body"]
            if not isinstance(body, str):
                raise TypeError
            marked = (
                "\n<!-- xo-owner-verdicts " in body
                and f"\nPosted by the agent for {REPO} #" in body
            )
            if not (body.strip().startswith(TITLE) or marked):
                continue
            # The agent publishes through the repository owner's GitHub account.
            # A GitHub App may act on its behalf. An app ID alone grants no credit.
            login = comment["user"]["login"]
            if not known_author(comment) or not isinstance(login, str) or not login.strip():
                raise ValueError
            if not (_owner_account(comment) and login == "kuangche-james"):
                continue
            if (
                not body.replace("\r\n", "\n").startswith(TITLE + "\n")
                or type(comment["id"]) is not int
                or not 0 < comment["id"] < 2**63
            ):
                raise ValueError
            found.append(comment)
        except (KeyError, ValueError, TypeError, AttributeError):
            bad.append(str(index))
    if bad:
        # An unreadable body could hide a conflicting decision.
        raise ValueError("unreadable comments at positions " + ", ".join(bad))
    return found


def _current(pull, proposals):
    """Retain prior heads. Only a newer, freshly authorized summary can replace one."""
    current = None
    for item in sorted(proposals, key=lambda c: c["id"]):
        _time(item, pull)
        body = item["body"].replace("\r\n", "\n")
        header = f"{TITLE}\n\nPosted by the agent for {REPO} #{pull['number']} at `"
        match = re.match(re.escape(header) + r"([0-9a-f]{40})`\.\n", body)
        if not match or current:
            raise ValueError("conflicting or malformed decision history")
        if match[1] == pull["head"]["sha"]:
            url = f"https://github.com/{REPO}/pull/{pull['number']}#issuecomment-{item['id']}"
            if item.get("html_url") != url:
                raise ValueError("invalid decision URL, reconcile before retrying")
            current = item
    return current


def _check_times(rows, keys, evidence, created):
    bad = []
    for key in _scope(rows, keys):
        try:
            stamp = datetime.strptime(evidence[key], "%Y-%m-%dT%H:%M:%SZ")
            if stamp >= created:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            bad.append(key)
    if bad:
        raise ValueError("missing or newer evidence for " + ", ".join(sorted(bad)))


def verify(pull, rows, comments, *, evidence):
    """Verify the recorded summary. The agent is trusted to obtain approval in session."""
    proposals = _proposals(comments)
    if not proposals:
        return {}
    proposal = _current(pull, proposals)
    if not proposal:
        raise ValueError("authorization is for a previous head")
    created = _time(proposal, pull)
    body = proposal["body"].replace("\r\n", "\n")
    answers = json.loads(
        body.rpartition("<!-- xo-owner-verdicts ")[2].removesuffix(" -->"),
        object_pairs_hook=unique_keys,
    )
    _check_times(rows, [k for card in groups(rows) for k in card], evidence, created)
    if not isinstance(answers, dict) or body != preview(
        pull, rows, answers, evidence=evidence
    ):
        raise ValueError("decision scope or evidence changed")
    return answers


def existing(pull, rows, comments, answers, *, evidence):
    """Preflight before posting. One writer per PR. Check again after a lost response."""
    if pull["merged_at"] or pull.get("state", "open") != "open":
        raise ValueError("decision publication requires an open PR")
    item = _current(pull, _proposals(comments))
    if not item:
        return None
    _check_times(rows, answers, evidence, _time(item, pull))
    body = preview(pull, rows, answers, evidence=evidence)
    if item["body"].replace("\r\n", "\n") != body:
        raise ValueError("reconcile previous decision evidence before posting")
    return item["html_url"]


def inspect_pr(github, number, head, rows, answers, *, evidence, check=False):
    """Read-only guard around the agent's authorized post. Return Markdown or an existing URL."""
    comments = github.issue_comments(number)
    pull = github.pull_request(number)
    if pull["number"] != number or pull["head"]["sha"] != head:
        raise ValueError("refresh decisions for the current PR head")
    if not groups(rows) and not answers and not _proposals(comments):
        return ""
    keys = [k for card in groups(rows) for k in card]
    _check_times(rows, keys, evidence, github.now().replace(tzinfo=None, microsecond=0))
    url = existing(pull, rows, comments, answers, evidence=evidence)
    if check and (
        not url or verify(pull, rows, comments, evidence=evidence) != answers
    ):
        raise ValueError("missing or inconsistent owner decision summary")
    return url or preview(pull, rows, answers, evidence=evidence)
