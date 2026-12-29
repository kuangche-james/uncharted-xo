"""Owner questions and delegated evidence keyed by source ID, before renumbering."""

import hashlib
import json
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
    for key, row in rows.items():
        if (
            row["stage"] == "post-pr"
            and row["reviewer"] in REVIEWERS
            and row["severity_raw"] in ("P0", "P1", "P2")
        ):
            cards.setdefault(row["same_as"] or key, []).append(key)
    return list(cards.values())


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
    for key in keys:
        row = rows[key]
        prefix = f"{row['reviewer']}:{row['reviewed_sha']}:{row['round']}:"
        if (
            not key.startswith(prefix)
            or not re.fullmatch(r"[a-z]+:[a-f0-9]{7}:[1-9][0-9]*:[1-9][0-9]*", key)
            or row["verdict_by"] != "agent"
            or row["verdict"] not in VERDICTS
        ):
            raise ValueError("invalid source ID or disposition")
    head = pull["head"]["sha"]
    if pull["base"]["repo"]["full_name"] != REPO or not re.fullmatch(
        "[0-9a-f]{40}", head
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
    snapshot = json.dumps({key: rows[key] for key in keys}, sort_keys=True)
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
    return [
        c for c in comments if c["body"].strip().startswith(TITLE) and _owner_account(c)
    ]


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


def verify(pull, rows, comments, *, evidence=None, signers=None):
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
    if evidence is not None and any(
        key not in evidence or evidence[key] >= proposal["created_at"]
        for key in answers
    ):
        raise ValueError("missing or newer dispositions")
    if marker:
        _check_signature(
            body,
            marker.strip() + proof,
            signers or Path.home() / ".config/uncharted-xo/allowed_signers",
        )
        return answers
    confirmation = f"I confirm decision comment {proposal['id']}."
    for reply in comments:
        if (
            reply["body"].strip() == confirmation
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


def inspect_pr(github, number, head, rows, answers, *, check=False):
    """Read-only guard around the agent's authorized post. Return Markdown or an existing URL."""
    comments = github.issue_comments(number)
    pull = github.pull_request(number)
    if pull["number"] != number or pull["head"]["sha"] != head:
        raise ValueError("refresh decisions for the current PR head")
    if not groups(rows) and not answers and not _proposals(comments):
        return ""
    url = existing(pull, rows, comments, answers)
    if check and (not url or verify(pull, rows, comments) != answers):
        raise ValueError("missing owner authorization")
    return url or preview(pull, rows, answers)
