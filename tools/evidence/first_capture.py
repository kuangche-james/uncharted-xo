"""Synthetic metadata-only demonstration for #234. No provider or storage integration."""

import re
from collections.abc import Callable
from datetime import datetime, timedelta

# This narrow demonstration allows no free text or consent-based extensions.
REQUIRED = {
    "schema_version",
    "event_id",
    "captured_at",
    "expires_at",
    "classification",
    "event_type",
    "provenance",
    "outcome",
    "retry_count",
}
EVENT_ID = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
)
UTC_SECOND = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


def _count(value: object) -> bool:
    return type(value) is int and 0 <= value < 2**64


def _utc(value: object) -> datetime | None:
    if type(value) is not str or not UTC_SECOND.fullmatch(value):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _allowed(record: dict, now: datetime) -> bool:
    if any(
        type(key) is not str
        or (type(value) is not str and type(value) is not int and value is not None)
        for key, value in record.items()
    ):
        return False
    if not REQUIRED <= record.keys() <= REQUIRED | {"tokens"}:
        return False
    captured = _utc(record["captured_at"])
    expires = _utc(record["expires_at"])
    return (
        record["schema_version"] == 1
        and type(record["event_id"]) is str
        and EVENT_ID.fullmatch(record["event_id"]) is not None
        and captured is not None
        and expires is not None
        and captured <= now < expires
        and expires - captured <= timedelta(days=30)
        and record["classification"] == "operational_metadata"
        and record["event_type"] == "review_attempt"
        and record["provenance"] == "declared"
        and record["outcome"] in ("pending", "succeeded", "failed")
        and _count(record["retry_count"])
        and (record.get("tokens") is None or _count(record["tokens"]))
    )


def capture(
    records: list[dict], *, now: datetime, emit: Callable[[list[dict]], None]
) -> bool:
    """Send one validated snapshot or return False without logging any input.

    The caller supplies an aware clock and a trusted, in-memory destination.
    Destination errors propagate. No approval claim can enable protected fields.
    """
    if type(now) is not datetime or now.utcoffset() is None:
        return False
    if type(records) is not list:
        return False
    # Hold batch membership fixed even if the caller reuses its list.
    records = records.copy()
    if not records:
        return False
    batch = []
    for record in records:
        if type(record) is not dict:
            return False
        record = record.copy()
        if not _allowed(record, now):
            return False
        batch.append(record)
    emit(batch)
    return True
