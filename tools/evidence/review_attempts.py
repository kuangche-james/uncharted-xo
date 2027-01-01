"""The version 1 JSONL record of one review attempt (#235). README.md describes it."""

import json
import re
from datetime import datetime, timedelta

UUID4 = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
)
UTC = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T([01][0-9]|2[0-3]):[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?Z"
)
# A provider's own session ID, kept as it was given.
SESSION = re.compile(
    r"session_[A-Za-z0-9]{8,64}"
    r"|[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
)
# Points at a GitHub record. It cannot hold a URL, a path or free text.
REFERENCE = re.compile(
    r"(workflow_run|check_run|pull_request|pull_request_review|issue_comment)"
    r"/[1-9][0-9]{0,18}"
    r"|commit/[0-9a-f]{40}"
)
MODEL = re.compile(
    r"((claude|gpt|gemini|codex)-[a-z0-9.-]{1,40}|o[1-9](-[a-z0-9.-]{1,40})?)(\[1m\])?"
)


class InvalidRecord(ValueError):
    """Names the line and the field, never the rejected value."""


def _matches(pattern):
    return lambda value: type(value) is str and pattern.fullmatch(value) is not None


def _time(value) -> bool:
    if type(value) is not str or not UTC.fullmatch(value):
        return False
    try:
        _parse(value)
    except ValueError:
        return False
    return True


def _nullable(check):
    return lambda value: value is None or check(value)


def _one_of(*allowed: str):
    return lambda value: type(value) is str and value in allowed


def _count(value) -> bool:
    return type(value) is int and 0 <= value < 2**63


def _positive(value) -> bool:
    return _count(value) and value > 0


_uuid = _matches(UUID4)
AGENTS = ("codex", "claude", "antigravity")

# Every field is required. A nullable one is null when its value is unknown.
FIELDS = {
    "schema_version": lambda value: type(value) is int and value == 1,
    "event_id": _uuid,
    "event_type": _one_of("review_attempt"),
    "captured_at": _time,
    "classification": _one_of("operational_metadata", "sanitized_history"),
    "expires_at": _nullable(_time),
    "repository": _one_of("kuangche-james/uncharted-xo"),
    "milestone": _nullable(_positive),
    "issue": _nullable(_positive),
    "pull_request": _positive,
    "head_sha": _nullable(_matches(re.compile(r"[0-9a-f]{40}"))),
    "assignment_id": _uuid,
    "reviewer": _nullable(_one_of(*AGENTS)),
    "primary_author": _nullable(_one_of(*AGENTS, "human")),
    "reviewer_contributed": _nullable(lambda value: type(value) is bool),
    "attempt_id": _uuid,
    "attempt_number": _nullable(_positive),
    "retry_of": _nullable(_uuid),
    "trigger": _one_of("automatic", "owner_started"),
    "execution_ref": _nullable(_matches(REFERENCE)),
    "session_id": _nullable(_matches(SESSION)),
    "environment": _nullable(_one_of("github_actions", "cloud_session", "local")),
    "operator_id": _nullable(_uuid),
    "model": _nullable(_matches(MODEL)),
    "subscription_basis": _nullable(_one_of("included", "not_included")),
    "started_at": _nullable(_time),
    "ended_at": _nullable(_time),
    "status": _one_of(
        "pending",
        "completed",
        "timed_out",
        "quota_exhausted",
        "unavailable",
        "failed",
        "ambiguous",
        "superseded",
    ),
    "major_findings": _nullable(_count),
    "minor_findings": _nullable(_count),
    "trivial_findings": _nullable(_count),
    "input_tokens": _nullable(_count),
    "cached_tokens": _nullable(_count),
    "output_tokens": _nullable(_count),
    "requests": _nullable(_count),
    "quota_resets_at": _nullable(_time),
    "provenance": lambda value: type(value) is dict and value.keys() == CLAIMS,
}

# The fields that carry their own provenance, because someone can claim them.
CLAIMS = {
    "head_sha",
    "reviewer",
    "primary_author",
    "reviewer_contributed",
    "model",
    "subscription_basis",
    "status",
}
PROVENANCE = {
    "assurance": _one_of("verified", "declared", "disputed", "unknown"),
    "declared": lambda value: True,  # checked against its own field below
    "method": _nullable(_one_of("github_api", "provider_receipt", "owner_attestation")),
    "reference": _nullable(_matches(REFERENCE)),
    "verified_at": _nullable(_time),
}


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value)


def event_order(record: dict) -> tuple[datetime, int, bool, str]:
    """At the same instant, keep retries in sequence and each start before its outcome."""
    return (
        _parse(record["captured_at"]),
        record["attempt_number"] or 0,
        record["status"] != "pending",
        record["event_id"],
    )


def _deadline_holds(record: dict) -> bool:
    expires = record["expires_at"]
    if record["classification"] == "sanitized_history":
        return expires is None
    if expires is None:
        return False
    lifetime = _parse(expires) - _parse(record["captured_at"])
    return timedelta(0) < lifetime <= timedelta(days=30)


def _provenance_holds(field: str, value, claim) -> bool:
    """Whether the claim's evidence supports the assurance it gives this value."""
    if type(claim) is not dict or claim.keys() != PROVENANCE.keys():
        return False
    if not all(valid(claim[key]) for key, valid in PROVENANCE.items()):
        return False
    declared = claim["declared"]
    if declared is not None and not FIELDS[field](declared):
        return False
    evidence = [
        claim[key] is not None for key in ("method", "reference", "verified_at")
    ]
    match claim["assurance"]:
        case "verified":
            return value is not None and declared in (None, value) and all(evidence)
        case "declared":
            return value is not None and declared == value and not any(evidence)
        case "disputed":
            return declared is not None and declared != value and all(evidence)
        case _:
            return value is None and declared is None and not any(evidence)


def _disputed(record: dict, field: str) -> bool:
    claim = record["provenance"][field]
    return type(claim) is dict and claim.get("assurance") == "disputed"


def _check(record: dict) -> str | None:
    """Return what is wrong with one record, or None."""
    if record.keys() - FIELDS.keys():
        return "unknown field"
    for field, valid in FIELDS.items():
        if field not in record:
            return f"missing {field}"
        if not valid(record[field]):
            return f"invalid {field}"
    for field, claim in record["provenance"].items():
        if (
            field in ("head_sha", "reviewer")
            and record[field] is None
            and not _disputed(record, field)
        ):
            return f"invalid {field}"
        if not _provenance_holds(field, record[field], claim):
            return f"invalid provenance of {field}"
    if not _deadline_holds(record):
        return "invalid expires_at"
    started, ended = record["started_at"], record["ended_at"]
    if ended is not None and (
        record["status"] == "pending"
        or (started is not None and _parse(ended) < _parse(started))
    ):
        return "invalid ended_at"
    if record["reviewer"] is not None and (
        record["reviewer"] == record["primary_author"]
    ):
        # Only a dispute over either name can reveal that the reviewer wrote the PR.
        if not (_disputed(record, "primary_author") or _disputed(record, "reviewer")):
            return "invalid reviewer"
        if record["reviewer_contributed"] is False:
            return "invalid reviewer_contributed"
    attempt, earlier = record["attempt_number"], record["retry_of"]
    if attempt is None:
        # A receipt that fits no known attempt has no place in the order.
        if record["status"] != "ambiguous":
            return "invalid attempt_number"
        return None if earlier is None else "invalid retry_of"
    if (attempt > 1) != (earlier is not None):
        return "invalid retry_of"
    return None


def _check_together(records: list[dict]) -> tuple[int, str] | None:
    """Return the line and problem of a record that contradicts another one."""
    events, settled, attempts = set(), {}, {}
    for number, record in enumerate(records, 1):
        if record["event_id"] in events:
            return number, "repeated event_id"
        events.add(record["event_id"])
        attempts[record["attempt_id"]] = record
        for key, fields in (
            ("assignment_id", ("pull_request", "head_sha", "reviewer")),
            ("attempt_id", ("assignment_id", "attempt_number", "retry_of")),
        ):
            for field in fields:
                # A receipt for another SHA or reviewer stays on file as a dispute.
                if field in CLAIMS and _disputed(record, field):
                    continue
                known = settled.setdefault((key, record[key], field), record[field])
                if known != record[field]:
                    return number, f"conflicting {key}"
    # A second pass, because a retry can be recorded before its first attempt.
    for number, record in enumerate(records, 1):
        earlier = attempts.get(record["retry_of"])
        if earlier and (
            earlier["assignment_id"] != record["assignment_id"]
            or earlier["attempt_number"] not in (None, record["attempt_number"] - 1)
        ):
            return number, "invalid retry_of"
    return None


def _unique_keys(pairs: list[tuple]) -> dict:
    record = dict(pairs)
    if len(record) != len(pairs):
        raise InvalidRecord("repeated key")
    return record


def _load(line: str) -> tuple[dict | None, str | None]:
    """Return one line's object, or the problem with it."""
    try:
        record = json.loads(line, object_pairs_hook=_unique_keys)
    except InvalidRecord as error:
        return None, str(error)
    except (ValueError, RecursionError):
        record = None
    if type(record) is not dict:
        return None, "not a JSON object"
    return record, _check(record)


def _dump(record: dict) -> str | None:
    try:
        return json.dumps(record, separators=(",", ":"), sort_keys=True)
    except (TypeError, ValueError, RecursionError):
        return None


def read_jsonl(text: str) -> list[dict]:
    """Return every record, or raise InvalidRecord if any part of the text is bad."""
    if not text:
        raise InvalidRecord("no records")
    *lines, rest = text.split("\n")
    records = []
    for number, line in enumerate(lines, 1):
        record, problem = _load(line)
        if problem:
            raise InvalidRecord(f"line {number}: {problem}")
        records.append(record)
    if rest:
        raise InvalidRecord(f"line {len(lines) + 1}: cut off")
    if conflict := _check_together(records):
        raise InvalidRecord("line {}: {}".format(*conflict))
    return records


def write_jsonl(records: list[dict]) -> str:
    """Return the records as JSONL that read_jsonl accepts, or raise InvalidRecord.

    Saving the text is the caller's job.
    """
    lines = []
    for number, record in enumerate(records, 1):
        line = _dump(record)
        if line is None:
            raise InvalidRecord(f"line {number}: not JSON")
        lines.append(line + "\n")
    text = "".join(lines)
    read_jsonl(text)
    return text
