"""Check repeated or interrupted synthetic trace delivery on a disposable host."""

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
from time import monotonic, sleep

if __package__:
    from . import trace_bundle
    from .host import check
else:
    import trace_bundle
    from host import check


def _readable(result):
    return isinstance(result, dict) and isinstance(result.get("resourceSpans"), list)


NO_SPANS = {"resourceSpans": []}
ENDPOINTS = ("startTimeUnixNano", "endTimeUnixNano")


def _timestamp(value):
    return isinstance(value, str) and re.fullmatch("[1-9][0-9]{0,19}", value)


def _scope(resource):
    try:
        resource["resource"]["attributes"].sort(key=itemgetter("key"))
        scope, = resource["scopeSpans"]
        if not isinstance(scope["spans"], list):
            raise ValueError
        return scope
    except (AttributeError, KeyError, TypeError, ValueError):
        raise ValueError("resource") from None


def _ordered(batch):
    # Sort lists, never index by ID and silently collapse repeated events.
    resource, = batch["resourceSpans"]
    return _order_spans(_scope(resource)["spans"], [])


def _order_spans(spans, bad):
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
            # Jaeger v3 can keep one resource group per POST. Keep positions
            # across both groups even when we must reject the metadata.
            scopes, bad = [], []
            for index, group in enumerate(groups, 1):
                try:
                    scopes.append(_scope(group))
                except ValueError:
                    bad.append(f"resource {index}")
            combined = [span for scope in scopes for span in scope["spans"]]
            spans = _order_spans(combined, bad)
            if any(len(scope["spans"]) != 1 for scope in scopes):
                return {"state": "partial"}
            for scope in scopes:
                scope["spans"] = spans
            if groups[0] != groups[1]:
                return {"state": "partial"}
            groups.pop()
        else:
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
    return prepare_batch(verified, payload, destination)


def prepare_batch(verified, payload, destination):
    """Bind an already verified generation to its destination ledger."""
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


def _observe(destination, identity, payload):
    instance, namespace, trace = identity["key"]
    try:
        observed = destination.read(trace)
    except check.PollError as exc:
        return {"state": "unverifiable", "observation": str(exc)}, None
    except (OSError, ValueError):
        return {"state": "unverifiable"}, None
    if (instance, namespace) != (destination.instance, destination.namespace):
        return {"state": "failed"}, None
    if observed == NO_SPANS:
        # An empty store proves nothing alone. The spans may still be on their way.
        return {"state": "unverifiable", "observation": "no spans found"}, observed
    return reconcile(payload, observed), observed


def reserve(destination, batch, ids):
    _, identity, attempts = batch
    row = dict(identity, attempt=len(attempts) + 1, sent_ids=sorted(ids), state="unverifiable")
    # Reserve the attempt before sending. Losing the response spends the attempt.
    destination.ledger.append(row)
    attempts.append(row)
    return row


def _send(destination, batch, ids):
    payload, identity, _ = batch
    data = payload if ids == set(identity["span_ids"]) else _select(payload, ids)
    row = reserve(destination, batch, ids)
    try:
        destination.submit(data)
    except TimeoutError:
        return {"state": "failed", "timed_out": True, "observation": "submission timed out"}
    except (OSError, ValueError):
        return {"state": "failed"}
    result, _ = _observe(destination, identity, payload)
    row["state"] = result["state"]
    return result


def _send_again(path, receipt, destination, batch, ids):
    try:
        if _batch(path, receipt, destination) == batch:
            return _send(destination, batch, ids)
    except ValueError:
        pass
    return {"state": "failed"}


def replay(path, receipt, destination):
    """Run the two-submit trial once per trace on a private, single-writer destination."""
    try:
        batch = _batch(path, receipt, destination)
    except ValueError:
        return {"state": "failed"}
    _, identity, attempts = batch
    if attempts:
        return {"state": "failed"}
    ids = set(identity["span_ids"])
    result = _send(destination, batch, ids)
    if result["state"] == "verified":
        result = _send_again(path, receipt, destination, batch, ids)
    return result | {"ledger": deepcopy(attempts)}


def _loss_report(destination, identity):
    # A query can lag. Require both proof of non-delivery from the relay
    # and an exact independent match for the complement of those IDs.
    confirm = getattr(destination, "confirmed_missing", None)
    if confirm is None:
        return set()
    missing = confirm(identity["bundle_id"])
    if not isinstance(missing, (set, frozenset)) or not missing.issubset(identity["span_ids"]):
        raise ValueError("invalid loss report")
    return missing


def _matches_remaining(payload, identity, observed, missing):
    present = set(identity["span_ids"]) - missing
    if not present:
        return observed == NO_SPANS
    return reconcile(_select(payload, present), observed)["state"] == "verified"


def resume(path, receipt, destination):
    """Reconcile a pending trace. At most one recovery POST per original trial."""
    try:
        batch = _batch(path, receipt, destination)
    except ValueError:
        return {"state": "failed"}
    payload, identity, attempts = batch
    if not attempts or attempts[-1]["state"] == "verified":
        return {"state": "failed"}
    # In the deliberate double-submit trial the first copy can mask a
    # second POST still in flight. That trial cannot be resumed safely.
    if attempts[0]["state"] == "verified":
        return {"state": "unverifiable", "ledger": deepcopy(attempts)}
    result, observed = _observe(destination, identity, payload)
    if result["state"] == "partial" or observed == NO_SPANS:
        attempts[-1]["state"] = result["state"]
        try:
            missing = _loss_report(destination, identity)
        except (OSError, ValueError):
            return {"state": "unverifiable", "ledger": deepcopy(attempts)}
        if not missing or not _matches_remaining(payload, identity, observed, missing):
            return result | {"ledger": deepcopy(attempts)}
        attempts[-1]["state"] = "partial"
        if len(attempts) >= 2:
            return {"state": "partial", "ledger": deepcopy(attempts), "missing_count": len(missing)}
        result = _send_again(path, receipt, destination, batch, missing)
    if result["state"] == "verified":
        # The relay reports current loss, including after an uncertain retry.
        try:
            if _loss_report(destination, identity):
                result = {"state": "partial"}
            elif _batch(path, receipt, destination) != batch:
                result = {"state": "failed"}
            else:
                result.update(span_count=receipt["span_count"], missing_count=0)
        except (OSError, ValueError):
            result = {"state": "unverifiable"}
    attempts[-1]["state"] = result["state"]
    return result | {"ledger": deepcopy(attempts)}


def _select(payload, ids):
    batch = json.loads(payload)
    scope, = batch["resourceSpans"][0]["scopeSpans"]
    scope["spans"] = [s for s in scope["spans"] if s["spanId"] in ids]
    return (json.dumps(batch, sort_keys=True, separators=(",", ":")) + "\n").encode()


class UnexpectedService(ValueError):
    """An independent query found a service outside the synthetic inventory."""


# Jaeger 2.23.0's whole 404 body for a trace it doesn't hold (apiv3/http_gateway.go, d723f91).
UNKNOWN_TRACE = b'{"error":{"httpCode":404,"message":"No traces found"}}\n'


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

    def _query(self, path, deadline):
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        status, body = check.request(self.query, path, auth=self.reader, timeout=min(2, remaining))
        if monotonic() > deadline:
            raise TimeoutError
        if status != 200:
            raise ValueError("inventory unavailable")
        reply = _reply(body)
        if monotonic() > deadline:
            raise TimeoutError
        return reply

    def _services(self, deadline):
        reply = self._query("/api/v3/services", deadline)
        if reply.keys() != {"services"} or not isinstance(reply["services"], list):
            raise ValueError("missing service inventory")
        return reply["services"]

    def empty(self):
        return not self._services(monotonic() + 2)

    def _search(self, deadline):
        # The private store expects at most five traces. Search beyond that
        # count so an extra trace cannot hide behind the expected limit.
        services = self._services(deadline)
        if not services:
            return []
        if services != ["missing-service-name"]:
            raise UnexpectedService
        reply = self._query(
            "/api/v3/traces?query.service_name=missing-service-name"
            "&query.start_time_min=1970-01-01T00:00:00Z"
            "&query.start_time_max=2100-01-01T00:00:00Z&query.num_traces=9", deadline,
        )
        if (reply.keys() != {"result"} or not _readable(reply["result"])
                or reply["result"].keys() != {"resourceSpans"}):
            raise ValueError("missing trace inventory")
        return reply["result"]["resourceSpans"]

    def read_all(self):
        deadline = monotonic() + 5
        while True:
            resources = self._search(deadline)
            if len(resources) >= len(self.ledger):
                return resources
            remaining = deadline - monotonic()
            if remaining <= 0.05:
                return resources
            sleep(0.05)
            if monotonic() >= deadline:
                return resources

    def read(self, trace):
        if not re.fullmatch("[0-9a-f]{32}", trace):
            raise ValueError("invalid trace ID")
        try:
            body = check.poll(self.query, "/api/v3/traces/" + trace, 200, monotonic() + 5,
                              auth=self.reader, absent=UNKNOWN_TRACE)
        except HTTPException as exc:
            raise ValueError("query unavailable") from exc
        if body is None:
            return deepcopy(NO_SPANS)
        reply = _reply(body)
        if reply.keys() != {"result"} or not _readable(reply["result"]):
            raise ValueError("missing independent query result")
        return reply["result"]


class InterruptedJaeger(Jaeger):
    """Controlled relay. Stop after forwarding the root and lose its acknowledgement."""

    def __init__(self, ingest, query, writer, reader):
        super().__init__(ingest, query, writer, reader)
        self.dropped = {}

    def submit(self, data):
        spans = _ordered(json.loads(data))
        if len(spans) == 1:
            self.dropped.pop(spans[0]["traceId"], None)
            return super().submit(data)
        root, = [span for span in spans if "parentSpanId" not in span]
        child, = [span for span in spans if "parentSpanId" in span]
        self.dropped[child["traceId"]] = child["spanId"]
        super().submit(_select(data, {root["spanId"]}))
        raise TimeoutError

    def confirmed_missing(self, trace):
        # The relay can prove the child never left. A missing root could still arrive.
        if trace in self.dropped:
            return {self.dropped[trace]}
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
            if interrupt and result.get("timed_out"):
                result = resume(path, receipt, destination)
                if result["state"] == "verified" and len(result["ledger"]) != 2:
                    return {"state": "failed", "scenario": scenario}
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
