"""Turn the Claude action's own log into what the publisher accepts (#240).

The log is a list of Claude Agent SDK messages. Its limits and errors are fields the SDK
sets, so nothing here reads the model's prose. Its findings are passed on, and only their
lines and levels are looked at.
"""

import json
import sys
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path

from attempts import stamp
from receipts import PRIORITIES
from review_attempts import FIELDS

OUTAGES = ("overloaded", "server_error")


def _dict(value) -> dict:
    return value if type(value) is dict else {}


def _with_real_lines(findings):
    """The findings, with null for a line such as 0, which means the whole file."""
    if type(findings) is not list:
        return findings
    return [
        {**item, "line": None}
        if type(item) is dict and type(item.get("line")) is int and item["line"] < 1
        else item
        for item in findings
    ]


def _with_reported_levels(assessed, findings):
    """The levels Claude listed, with any it reported on: it did look for those."""
    if type(assessed) is not list or type(findings) is not list:
        return assessed
    reported = [item.get("priority") for item in findings if type(item) is dict]
    return assessed + [level for level in PRIORITIES if level in reported and level not in assessed]


def result_of(text: str) -> dict:
    """The findings with their usage, or the reason there are none."""
    try:
        messages = [_dict(message) for message in json.loads(text)]
    except (TypeError, ValueError, RecursionError):
        return {"error": "failed"}
    limits = [_dict(m.get("rate_limit_info")) for m in messages if "rate_limit_info" in m]
    last = next((m for m in reversed(messages) if m.get("type") == "result"), {})
    found = _dict(last.get("structured_output"))
    # Paid use is reported even when the run failed.
    paid = any(limit.get("isUsingOverage") or limit.get("overageInUse") for limit in limits)
    basis = {"subscription_basis": "not_included"} if paid else {}
    if last.get("is_error") is not False or "findings" not in found:
        return _failure(messages, limits) | basis
    result = {"findings": _with_real_lines(found["findings"]), **basis}
    if "assessed" in found:  # without it, the publisher refuses the result
        result["assessed"] = _with_reported_levels(found["assessed"], found["findings"])
    init = next((m for m in messages if m.get("subtype") == "init"), {})
    # A name the record doesn't know is no reason to lose the review.
    if init.get("model") and FIELDS["model"](init["model"]):
        result["model"] = init["model"]
    usage = _dict(last.get("usage"))
    fresh, cached, written, given = (
        usage.get(name) or 0
        for name in (
            "input_tokens",
            "cache_read_input_tokens",
            "cache_creation_input_tokens",
            "output_tokens",
        )
    )
    # Nor is a count that makes no sense.
    if usage and all(FIELDS["input_tokens"](n) for n in (fresh, cached, written, given)):
        result["input_tokens"] = fresh + cached + written
        result["cached_tokens"] = cached
        result["output_tokens"] = given
    return result


def _failure(messages: list[dict], limits: list[dict]) -> dict:
    errors = [message["error"] for message in messages if message.get("error")]
    rejected = [limit for limit in limits if limit.get("status") == "rejected"]
    if rejected or errors[-1:] == ["rate_limit"]:
        failure = {"error": "quota_exhausted"}
        reset = rejected[-1].get("resetsAt") if rejected else None
        if type(reset) in (int, float):
            with suppress(ValueError, OverflowError, OSError):  # no real time
                failure["resets_at"] = stamp(datetime.fromtimestamp(reset, UTC))
        return failure
    return {"error": "unavailable" if errors[-1:] and errors[-1] in OUTAGES else "failed"}


if __name__ == "__main__":
    log, target = map(Path, sys.argv[1:])
    words = log.read_text() if log.is_file() else ""
    # The publisher can start later, and the deadline is about the review.
    target.write_text(json.dumps({**result_of(words), "ended_at": stamp(datetime.now(UTC))}))
