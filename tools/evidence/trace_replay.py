"""Replay a freshly captured synthetic review twice on a disposable host."""

import argparse
import hashlib
import json
import re
import signal
import tempfile
import uuid
from copy import deepcopy
from http.client import HTTPException
from operator import itemgetter
from pathlib import Path
from subprocess import SubprocessError
from time import monotonic

if __package__:
    from . import trace_bundle
    from .host import check
else:
    import trace_bundle
    from host import check


def _readable(result):
    return isinstance(result, dict) and isinstance(result.get("resourceSpans"), list)


ENDPOINTS = ("startTimeUnixNano", "endTimeUnixNano")


def _timestamp(value):
    return isinstance(value, str) and re.fullmatch("[1-9][0-9]{0,19}", value)


def _ordered(batch):
    # V1 has one scope and two spans. Sort lists, never index by ID in a way
    # that could silently collapse two occurrences of the same event.
    try:
        resource, = batch["resourceSpans"]
        resource["resource"]["attributes"].sort(key=itemgetter("key"))
        scope, = resource["scopeSpans"]
        spans = scope["spans"]
        if not isinstance(spans, list):
            raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError):
        raise ValueError("resource") from None

    bad = []
    for i, span in enumerate(spans, 1):
        if not (
            isinstance(span, dict)
            and all(isinstance(span.get(key), str) for key in ("spanId", "traceId", "name"))
            and all(_timestamp(span.get(key)) for key in ENDPOINTS)
            and isinstance(span.get("events"), list)
        ):
            bad.append(f"span {i}")
            continue
        for j, event in enumerate(span["events"], 1):
            try:
                if not isinstance(event["name"], str) or not _timestamp(event["timeUnixNano"]):
                    raise ValueError
                for attr in event["attributes"]:
                    if not isinstance(attr["value"]["stringValue"], str):
                        raise ValueError
                event["attributes"].sort(key=itemgetter("key"))
            except (AttributeError, KeyError, TypeError, ValueError):
                bad.append(f"span {i} event {j}")
    if bad:
        raise ValueError(", ".join(bad))
    for span in spans:
        span["events"].sort(key=lambda event: int(event["timeUnixNano"]))
    spans.sort(key=itemgetter("spanId"))
    return spans


def _align_times(source, span):
    drift = []
    for key in ENDPOINTS:
        drift.append(int(span[key]) - int(source[key]))
        span[key] = source[key]
    return max(abs(drift[0]), abs(drift[1]), abs(drift[1] - drift[0])) <= 1_000_000


def reconcile(payload, observed):
    """Compare a validated OTLP batch with independently queried OTLP JSON."""
    expected = json.loads(payload)
    originals = _ordered(expected)
    if not _readable(observed):
        return {"state": "unverifiable"}
    if not 1 <= len(observed["resourceSpans"]) <= len(originals):
        return {"state": "partial"}
    try:
        actual = deepcopy(observed)
        groups = actual["resourceSpans"]
        if len(groups) == 2:
            # Jaeger v3 can keep one resource group per POST. Only combine
            # groups with identical metadata and one span apiece.
            left, right = groups[0], deepcopy(groups[1])
            for group in (left, right):
                if len(_ordered({"resourceSpans": [group]})) != 1:
                    return {"state": "partial"}
            first = left["scopeSpans"][0].pop("spans")
            second = right["scopeSpans"][0].pop("spans")
            if left != right:
                return {"state": "partial"}
            left["scopeSpans"][0]["spans"] = first + second
            groups.pop()
        spans = _ordered(actual)
    except RecursionError:
        return {"state": "unverifiable"}
    except ValueError as exc:
        # A partial history cannot prove that retries and their usage are unique.
        return {"state": "partial", "record": str(exc)}
    attributes = actual["resourceSpans"][0]["resource"]["attributes"]
    service = {"key": "service.name", "value": {"stringValue": "missing-service-name"}}
    if service in attributes:
        attributes.remove(service)
    for source, span in zip(originals, spans):
        if not _align_times(source, span):
            return {"state": "partial"}
        if span.get("status") == {}:
            del span["status"]
    if actual != expected:
        return {"state": "partial"}
    history = []
    for span in spans:
        for event in span["events"]:
            row = {a["key"].removeprefix("uncharted_xo."): a["value"]["stringValue"]
                   for a in event["attributes"]}
            history.append(row)
    history.sort(key=lambda row: int(row["time_ns"]))
    return {"state": "verified", "history": history, "usage": {"tokens": None, "cost_usd": None}}


def _batch(path, receipt, destination):
    verified, payload = trace_bundle.verified_batch(path)
    if receipt != verified:
        raise ValueError("receipt mismatch")
    spans = _ordered(json.loads(payload))
    trace = spans[0]["traceId"]
    identity = {
        "version": 1, "key": (destination.instance, destination.namespace, trace), "bundle_id": trace,
        "span_ids": [span["spanId"] for span in spans],
        "bundle_digest": verified["checksums_sha256"],
        "payload_sha256": hashlib.sha256(payload).hexdigest(),
    }
    attempts = [row for row in destination.ledger if row["key"] == identity["key"]]
    if any(any(row.get(k) != v for k, v in identity.items()) for row in attempts):
        raise ValueError("conflicting ledger entry")
    return payload, identity, attempts


def replay(path, receipt, destination):
    """Run the two-submit trial once per trace on a private, single-writer destination."""
    try:
        payload, identity, attempts = _batch(path, receipt, destination)
    except ValueError:
        return {"state": "failed"}
    if attempts:
        return {"state": "failed"}
    trace = identity["bundle_id"]
    for attempt in (1, 2):
        if attempt == 2:
            try:
                current, data = trace_bundle.verified_batch(path)
            except ValueError:
                return {"state": "failed", "ledger": attempts}
            if current != receipt or data != payload:
                return {"state": "failed", "ledger": attempts}
        row = dict(identity, attempt=attempt, state="failed")
        destination.ledger.append(row)
        attempts.append(row)
        try:
            destination.submit(payload)
        except TimeoutError:
            return {"state": "failed", "ledger": attempts, "observation": "submission timed out"}
        except (OSError, ValueError):
            return {"state": "failed", "ledger": attempts}
        row["state"] = "unverifiable"
        try:
            observed = destination.read(trace)
        except check.PollError as exc:
            return {"state": "unverifiable", "ledger": attempts, "observation": str(exc)}
        except (OSError, ValueError):
            return {"state": "unverifiable", "ledger": attempts}
        result = reconcile(payload, observed)
        row["state"] = result["state"]
        if result["state"] != "verified":
            break
    return result | {"ledger": attempts}


def resume(path, receipt, destination):
    """Read back an interrupted submission on the same single-writer host."""
    try:
        payload, identity, attempts = _batch(path, receipt, destination)
    except ValueError:
        return {"state": "failed"}
    if not attempts or attempts[-1]["state"] == "verified":
        return {"state": "failed"}
    trace = identity["bundle_id"]
    try:
        observed = destination.read(trace)
    except (OSError, ValueError):
        return {"state": "unverifiable", "ledger": attempts}
    result = reconcile(payload, observed)
    if result["state"] == "partial":
        # Absence in a query alone can be eventual consistency.
        confirm = getattr(destination, "confirmed_missing", None)
        missing = confirm(trace) if confirm else set()
        present = set(identity["span_ids"]) - missing
        if missing and reconcile(_select(payload, present), observed)["state"] == "verified":
            if len(attempts) >= 2:
                return result | {"ledger": attempts, "missing_count": len(missing)}
            try:
                if _batch(path, receipt, destination) != (payload, identity, attempts):
                    return {"state": "failed", "ledger": attempts}
            except ValueError:
                return {"state": "failed", "ledger": attempts}
            row = dict(identity, attempt=2, sent_ids=sorted(missing), state="failed")
            destination.ledger.append(row)
            attempts.append(row)
            try:
                destination.submit(_select(payload, missing))
            except (OSError, ValueError):
                return {"state": "failed", "ledger": attempts}
            try:
                result = reconcile(payload, destination.read(trace))
            except (OSError, ValueError):
                result = {"state": "unverifiable"}
    attempts[-1]["state"] = result["state"]
    if result["state"] == "verified":
        result.update(span_count=receipt["span_count"], missing_count=0)
    return result | {"ledger": attempts}


def _select(payload, ids):
    batch = json.loads(payload)
    scope, = batch["resourceSpans"][0]["scopeSpans"]
    scope["spans"] = [s for s in scope["spans"] if s["spanId"] in ids]
    return (json.dumps(batch, sort_keys=True, separators=(",", ":")) + "\n").encode()


class Jaeger:
    namespace = "demo"

    def __init__(self, ingest, query, writer, reader):
        self.instance = uuid.uuid4().hex
        self.ledger = []
        self.ingest, self.query = ingest, query
        self.writer, self.reader = writer, reader

    def submit(self, data):
        try:
            status, body = check.request(self.ingest, "/v1/traces", auth=self.writer, data=data)
        except HTTPException:
            raise ValueError("submission unavailable") from None
        if status != 200 or _reply(body) not in ({}, {"partialSuccess": {}}):
            raise ValueError("OTLP rejected")

    def read(self, trace):
        if not re.fullmatch("[0-9a-f]{32}", trace):
            raise ValueError("invalid trace ID")
        try:
            body = check.poll(self.query, "/api/v3/traces/" + trace, 200, monotonic() + 5,
                              auth=self.reader)
        except HTTPException as exc:
            raise ValueError("query unavailable") from exc
        reply = _reply(body)
        if reply.keys() != {"result"} or not _readable(reply["result"]):
            raise ValueError("missing independent query result")
        return reply["result"]


class InterruptedJaeger(Jaeger):
    """Controlled relay. Stop after forwarding the root and lose its acknowledgement."""

    def submit(self, data):
        spans = _ordered(json.loads(data))
        if len(spans) == 1:
            self.dropped = None
            return super().submit(data)
        root, = [span for span in spans if "parentSpanId" not in span]
        child, = [span for span in spans if "parentSpanId" in span]
        self.dropped = (child["traceId"], child["spanId"])
        super().submit(_select(data, {root["spanId"]}))
        raise TimeoutError

    def confirmed_missing(self, trace):
        # The relay can prove the child never left. A missing root could still arrive.
        if self.dropped and self.dropped[0] == trace:
            return {self.dropped[1]}
        return set()


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate response field")
    return obj


def _reply(body):
    try:
        reply = json.loads(body, object_pairs_hook=_unique)
    except (RecursionError, ValueError):
        raise ValueError("unreadable response") from None
    if not isinstance(reply, dict):
        raise ValueError("expected JSON object")
    return reply


def demonstrate(destination, platform, revision, *, interrupt=False):
    """Produce only sanitized measurements. Raw data lives in private tmpfs."""
    receipts = []
    with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="xo-replay-") as root:
        for scenario in trace_bundle.SCENARIOS:
            path = Path(root) / scenario
            receipt = trace_bundle.capture(path, platform=platform, revision=revision, scenario=scenario)
            start = monotonic()
            result = replay(path, receipt, destination)
            if interrupt and result.get("observation") == "submission timed out":
                result = resume(path, receipt, destination)
            if result["state"] != "verified":
                failure = {"state": result["state"], "scenario": scenario}
                for key in ("record", "observation"):
                    if key in result:
                        failure[key] = result[key]
                return failure
            receipts.append(dict(
                receipt, submissions=len(result["ledger"]),
                events_read=len(result["history"]), terminal=result["history"][-1]["event_type"],
                replay_ms=round((monotonic() - start) * 1000, 1),
            ))
            if interrupt:
                receipts[-1].update(spans_read=result["span_count"], missing_count=result["missing_count"])
    return {"state": "verified", "receipts": receipts}


class Command(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("invalid arguments")


def main():
    parser = Command(description=__doc__)
    parser.add_argument("--interrupt", action="store_true", help="interrupt delivery after the root")
    parser.add_argument("--jaeger", required=True, type=Path)
    parser.add_argument("--platform", required=True, choices=trace_bundle.PLATFORMS)
    parser.add_argument("--revision", required=True)
    try:
        args = parser.parse_args()
        if not re.fullmatch("[0-9a-f]{40}", args.revision) or args.revision == "0"*40:
            raise ValueError("invalid revision")

        def exercise(ingest, query, writer, reader):
            adapter = InterruptedJaeger if args.interrupt else Jaeger
            return demonstrate(adapter(ingest, query, writer, reader), args.platform,
                               args.revision, interrupt=args.interrupt)

        for sig in check.SIGNALS:
            signal.signal(sig, check.interrupted)
        result = check.run(args.jaeger.resolve(), exercise=exercise)
    except (ValueError, RuntimeError, OSError, SubprocessError, ImportError, StopIteration):
        result = {"state": "failed"}
    print(json.dumps(result, sort_keys=True))
    return 0 if result["state"] == "verified" else 1


if __name__ == "__main__":
    raise SystemExit(main())
