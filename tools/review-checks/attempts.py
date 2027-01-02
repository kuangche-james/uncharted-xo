"""One review attempt: its check run and its version 1 record (#238, #239, #240).

The record (tools/evidence/README.md) is the text of the check run, so the check holds
everything about its attempt. Only code from `main` writes it.
"""

import re
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "evidence"))

from review_attempts import InvalidRecord, read_jsonl, write_jsonl

REPOSITORY = "kuangche-james/uncharted-xo"
# How long a started attempt may take.
LIMIT = timedelta(minutes=15)
SEALED = re.compile(r"^- Sealed: `sha256:([0-9a-f]{64})`$", re.MULTILINE)
ROUTE = re.compile(r"^- Route: `([a-z_]+(?: [a-z_]+/[0-9]+)?)`$", re.MULTILINE)
UNKNOWN = dict.fromkeys(("declared", "method", "reference", "verified_at"))


def stamp(time: datetime) -> str:
    return time.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def instant(at: str) -> datetime:
    """A recorded time. Whole and fractional seconds don't sort as text (#422)."""
    return datetime.fromisoformat(at)


def _began(record: dict) -> datetime:
    """When the review started. For one handed in without a start, when its attempt opened."""
    return instant(record["started_at"] or record["captured_at"])


def elapsed(github, record: dict) -> timedelta:
    return github.now() - _began(record)


def deadline(record: dict) -> datetime:
    return _began(record) + LIMIT


def declared(value) -> dict:
    """The provenance of what someone said, or of an unknown value."""
    assurance = "unknown" if value is None else "declared"
    return {**UNKNOWN, "assurance": assurance, "declared": value}


def verified(github, method: str, reference: str, said=None) -> dict:
    """The provenance of what this run looked up itself."""
    return {
        "assurance": "verified",
        "declared": said,
        "method": method,
        "reference": reference,
        "verified_at": stamp(github.now()),
    }


def opened(github, pull: dict, run: dict, reviewer: str, assignment, earlier: list) -> dict:
    """The record of a new attempt on this check, after the assignment's earlier ones."""
    author, contributors, agents, _ = assignment
    this_run = f"workflow_run/{github.run_id}"
    looked_up = verified(github, "github_api", this_run)
    last = max(earlier, key=lambda record: record["attempt_number"], default=None)
    now = stamp(github.now())
    return {
        "schema_version": 1,
        "event_type": "review_attempt",
        "event_id": str(uuid.uuid4()),
        "captured_at": now,
        # Archived for good, so it never carries an expiry.
        "classification": "sanitized_history",
        "expires_at": None,
        "repository": REPOSITORY,
        "milestone": (pull.get("milestone") or {}).get("number"),
        "issue": None,
        "pull_request": pull["number"],
        "head_sha": pull["head"]["sha"],
        "assignment_id": run["external_id"].rsplit("/", 1)[-1],
        "reviewer": reviewer,
        "primary_author": author,
        "reviewer_contributed": reviewer in contributors,
        "attempt_id": str(uuid.uuid4()),
        "attempt_number": last["attempt_number"] + 1 if last else 1,
        "retry_of": last["attempt_id"] if last else None,
        "trigger": "owner_started",
        "execution_ref": this_run,
        "session_id": None,
        "operator_id": None,
        "environment": None,
        "model": None,
        "subscription_basis": None,
        "started_at": now,
        "ended_at": None,
        "status": "pending",
        "major_findings": None,
        "minor_findings": None,
        "trivial_findings": None,
        "input_tokens": None,
        "cached_tokens": None,
        "output_tokens": None,
        "requests": None,
        "quota_resets_at": None,
        "provenance": {
            "head_sha": looked_up,
            "reviewer": looked_up,
            "primary_author": (
                verified(github, "github_api", f"pull_request/{pull['number']}", author)
                if author in agents
                else declared(author)
            ),
            "reviewer_contributed": (
                verified(github, "github_api", f"pull_request/{pull['number']}")
                if reviewer in agents
                else declared(reviewer in contributors)
            ),
            "model": declared(None),
            "subscription_basis": declared(None),
            "status": looked_up,
        },
    }


def ended_now(github, record: dict) -> str:
    # The start came from GitHub's clock, which can be ahead of this machine's.
    return stamp(max(github.now(), _began(record)))


def closed(github, record: dict, status: str, evidence: dict | None = None, **changes) -> dict:
    """The event that ends an attempt. Its IDs and start time stay as they were."""
    record = {
        **record,
        "event_id": str(uuid.uuid4()),
        "captured_at": stamp(github.now()),
        "ended_at": ended_now(github, record),
        "status": status,
        **changes,
    }
    evidence = evidence or verified(github, "github_api", f"workflow_run/{github.run_id}")
    record["provenance"] = {**record["provenance"], "status": evidence}
    return record


def record_of(run: dict) -> dict | None:
    """The record a check run holds, or None before its first attempt."""
    text = (run.get("output") or {}).get("text") or ""
    try:
        [record] = read_jsonl(text.removeprefix("```json\n").removesuffix("```"))
    except (InvalidRecord, ValueError):
        return None
    return record


def attempt_name(record: dict) -> str:
    """The artifact that keeps the first event of this attempt."""
    return f"review-attempt-{record['pull_request']}-{record['head_sha']}-{record['attempt_id']}"


def output(title: str, words: str, record: dict, *notes: str) -> dict:
    """What the check shows: the words, then what identifies the attempt."""
    lines = [
        words,
        f"- Revision: `{record['head_sha']}`",
        f"- Attempt: `{record['attempt_id']}` (number {record['attempt_number']})",
        *notes,
    ]
    text = f"```json\n{write_jsonl([record])}```"
    return {"title": title, "summary": "\n".join(lines), "text": text}


def notes_of(run: dict) -> list[str]:
    """The lines that still matter after the attempt ends."""
    summary = (run.get("output") or {}).get("summary") or ""
    return [match[0] for pattern in (ROUTE, SEALED) if (match := pattern.search(summary))]


def supersede(github, run: dict, title: str, why: str) -> None:
    """Cancel a check whose result can no longer count, and its run if that is unfinished."""
    record = record_of(run)
    running = record and run["status"] != "completed"
    fields = {"title": title, "summary": why}
    if record:
        # How a finished attempt ended stays on record.
        kept = closed(github, record, "superseded") if running else record
        fields = output(title, why, kept, *notes_of(run))
    github.update_check_run(run["id"], status="completed", conclusion="cancelled", output=fields)
    if running:
        cancel_run_of(github, record)


def cancel_run_of(github, record: dict) -> None:
    """Stop the workflow run of an attempt that has ended, unless this is that run."""
    kind, _, run_id = record["execution_ref"].partition("/")
    if kind == "workflow_run" and run_id != str(github.run_id):
        github.cancel_workflow_run(int(run_id))
