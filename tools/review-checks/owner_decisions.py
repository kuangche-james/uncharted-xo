"""Owner questions and delegated evidence keyed by source ID, before renumbering."""

import hashlib
import json
import os
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from assign import REVIEWERS
from audit import VERDICTS
from publisher import inert
from receipts import _owner_account, unedited_from_owner, unique_keys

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


def preview(pull, rows, answers):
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
        "Owner attribution requires separate proof of authorization.",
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
        {key: rows[key] for key in _scope(rows, keys)}, sort_keys=True, allow_nan=False
    )
    fingerprint = hashlib.sha256(snapshot.encode()).hexdigest()
    lines += [
        "",
        f"Evidence `{fingerprint}`",
        "",
        "<!-- verdicts "
        + json.dumps(answers, sort_keys=True, separators=(",", ":"))
        + " -->",
    ]
    return "\n".join(lines)


def _time(comment, pull):
    created = datetime.strptime(comment["created_at"], "%Y-%m-%dT%H:%M:%SZ")
    if comment["created_at"] != comment["updated_at"] or (
        pull["merged_at"]
        and created >= datetime.strptime(pull["merged_at"], "%Y-%m-%dT%H:%M:%SZ")
    ):
        raise ValueError("edited or late decision evidence")
    return created


def _proposals(comments):
    found, bad = [], []
    for index, comment in enumerate(comments, 1):
        try:
            if not isinstance(comment["body"], str):
                raise TypeError
            if comment["body"].strip().startswith(TITLE) and _owner_account(comment):
                if (
                    comment["user"]["login"] != "kuangche-james"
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


def _check_signature(body, signature, signers):
    if not re.fullmatch(
        r"-----BEGIN SSH SIGNATURE-----\n[A-Za-z0-9+/=\n]+\n-----END SSH SIGNATURE-----",
        signature,
    ):
        raise ValueError("invalid session signature")
    try:
        with tempfile.NamedTemporaryFile() as proof:
            proof.write((signature + "\n").encode())
            proof.flush()
            subprocess.run(
                [
                    "ssh-keygen",
                    "-Y",
                    "verify",
                    "-f",
                    str(signers),
                    "-I",
                    "kuangche-james",
                    "-n",
                    "xo-owner-decision",
                    "-s",
                    proof.name,
                ],
                input=body.encode(),
                capture_output=True,
                timeout=10,
                check=True,
            )
    except (OSError, subprocess.SubprocessError):
        raise ValueError("cannot verify session authorization") from None


def verify(pull, rows, comments, *, evidence, signers=None):
    """Return only verified owner verdicts. Leave legacy comments to the existing reader."""
    proposals = _proposals(comments)
    if not proposals:
        return {}
    if len(proposals) != 1:
        raise ValueError("multiple decision comments need reconciliation")
    proposal = proposals[0]
    created = _time(proposal, pull)
    body = proposal["body"].replace("\r\n", "\n")
    body, marker, proof = body.partition("\n\n-----BEGIN SSH SIGNATURE-----")
    answers = json.loads(
        body.rpartition("<!-- verdicts ")[2].removesuffix(" -->"),
        object_pairs_hook=unique_keys,
    )
    if not isinstance(answers, dict) or body != preview(pull, rows, answers):
        raise ValueError("decision scope or evidence changed")
    bad = []
    for key in _scope(rows, answers):
        try:
            stamp = datetime.strptime(evidence[key], "%Y-%m-%dT%H:%M:%SZ")
            if stamp >= created:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            bad.append(key)
    if bad:
        raise ValueError("missing or newer evidence for " + ", ".join(sorted(bad)))
    if marker:
        _check_signature(
            body,
            marker.strip() + proof,
            signers or Path.home() / ".config/uncharted-xo/allowed_signers",
        )
        return answers
    # The trusted operator opts in only when the agent has app-only access.
    app = proposal.get("performed_via_github_app")
    if not (
        isinstance(app, dict)
        and type(app.get("id")) is int
        and app["id"] > 0
        and str(app["id"]) == os.environ.get("XO_TRUSTED_DECISION_APP_ID")
    ):
        raise ValueError("no trusted separation between publisher and owner")
    confirmation = f"I confirm decision comment {proposal['id']}."
    for reply in comments:
        if (
            reply["body"].strip() == confirmation
            and reply.get("user", {}).get("login") == "kuangche-james"
            and "performed_via_github_app" in reply
            and unedited_from_owner(reply)
            and _time(reply, pull) > created
        ):
            return answers
    raise ValueError("owner confirmation pending")


def existing(pull, rows, comments, answers):
    """Preflight before posting. One writer per PR. Check again after a lost response."""
    if pull["merged_at"] or pull.get("state", "open") != "open":
        raise ValueError("decision publication requires an open PR")
    body = preview(pull, rows, answers)
    if not body:
        raise ValueError("no eligible findings")
    proposals = _proposals(comments)
    if not proposals:
        return None
    if len(proposals) == 1:
        item = proposals[0]
        _time(item, pull)
        if (
            item["body"]
            .replace("\r\n", "\n")
            .partition("\n\n-----BEGIN SSH SIGNATURE-----")[0]
            == body
        ):
            return item["html_url"]
    raise ValueError("reconcile previous decision evidence before posting")


def inspect_pr(github, number, head, rows, answers, *, evidence, check=False):
    """Read-only guard around the agent's authorized post. Return Markdown or an existing URL."""
    comments = github.issue_comments(number)
    pull = github.pull_request(number)
    if pull["number"] != number or pull["head"]["sha"] != head:
        raise ValueError("refresh decisions for the current PR head")
    if not groups(rows) and not answers and not _proposals(comments):
        return ""
    url = existing(pull, rows, comments, answers)
    if check and (
        not url or verify(pull, rows, comments, evidence=evidence) != answers
    ):
        raise ValueError("missing owner authorization")
    return url or preview(pull, rows, answers)
