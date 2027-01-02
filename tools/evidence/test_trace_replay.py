"""Offline checks for the disposable replay demonstration."""
import json
import tempfile
import unittest
from pathlib import Path

from trace_bundle import capture
from trace_replay import replay, resume


class Destination:
    """Independent reader fixture with the transformations observed in Jaeger v3."""

    def __init__(self, path):
        self.sent = []
        self.instance = "test-store"
        self.namespace = "demo"
        self.ledger = []
        self.trace = json.loads((path / "traces.otlp.jsonl").read_bytes())
        resource = self.trace["resourceSpans"][0]
        resource["resource"]["attributes"].append(
            {"key": "service.name", "value": {"stringValue": "missing-service-name"}}
        )
        self.child, self.root = resource["scopeSpans"][0]["spans"][::-1]
        for span in (self.root, self.child):
            span["status"] = {}
            span["events"].reverse()
            for event in span["events"]:
                event["attributes"].reverse()

    def submit(self, data):
        self.sent.append(data)

    def read(self, trace_id):
        return self.trace


class Replay(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "bundle"
        self.receipt = capture(self.path, platform="codex_cloud", revision="b" * 40)
        self.store = Destination(self.path)

    def test_lost_acknowledgement_recovers_one_history_without_resending(self):
        def lost_ack(data):
            self.store.sent.append(data)
            raise TimeoutError

        self.store.submit = lost_ack
        interrupted = replay(self.path, self.receipt, self.store)
        self.assertNotIn("history", interrupted)
        result = resume(self.path, self.receipt, self.store)
        self.assertEqual(result["state"], "verified")
        self.assertEqual(len(self.store.sent), 1)
        self.assertEqual(len(result["history"]), self.receipt["event_count"])
        self.assertEqual(result["usage"], {"tokens": None, "cost_usd": None})
        self.assertEqual(result["span_count"], self.receipt["span_count"])

    def test_resume_requires_the_same_destination_namespace_and_payload(self):
        self.store.submit = lambda data: self.fail("unexpected submission")
        self.assertEqual(resume(self.path, self.receipt, self.store)["state"], "failed")

        def interrupted(data):
            raise TimeoutError

        self.store.submit = interrupted
        replay(self.path, self.receipt, self.store)
        self.store.read = lambda trace: self.fail("identity mismatch must stop before reading")
        for field in ("instance", "namespace"):
            original = getattr(self.store, field)
            setattr(self.store, field, "other")
            self.assertEqual(resume(self.path, self.receipt, self.store)["state"], "failed")
            setattr(self.store, field, original)
        for field in ("payload_sha256", "bundle_digest", "span_ids", "version"):
            with self.subTest(field=field):
                row = self.store.ledger[0]
                original = row[field]
                row[field] = "conflict"
                self.assertEqual(resume(self.path, self.receipt, self.store)["state"], "failed")
                row[field] = original
        other = dict(self.receipt, checksums_sha256="0"*64)
        self.assertEqual(resume(self.path, other, self.store)["state"], "failed")
        (self.path / "checksums.sha256").unlink()
        self.assertEqual(resume(self.path, self.receipt, self.store)["state"], "failed")

    def test_resume_sends_only_the_confirmed_missing_span_then_reads_the_whole_trace(self):
        for missing in (0, 1):
            store = Destination(self.path)
            spans = store.trace["resourceSpans"][0]["scopeSpans"][0]["spans"]
            dropped = spans.pop(missing)
            store.confirmed_missing = lambda trace: {dropped["spanId"]}
            def interrupt(data):
                store.sent.append(data)
                raise TimeoutError
            store.submit = interrupt
            replay(self.path, self.receipt, store)
            def restore(data):
                store.sent.append(data)
                spans.append(dropped)
                store.confirmed_missing = lambda trace: set()
            store.submit = restore
            result = resume(self.path, self.receipt, store)
            self.assertEqual(result["state"], "verified")
            self.assertEqual(len(store.sent), 2)
            original, retry = map(json.loads, store.sent)
            original["resourceSpans"][0]["scopeSpans"][0]["spans"].pop(1 - missing)
            self.assertEqual(retry, original)
            self.assertEqual(len(result["history"]), 10)
            self.assertEqual(result["span_count"], 2)
            self.assertEqual(result["ledger"][-1]["sent_ids"], [dropped["spanId"]])
            self.assertEqual(result["ledger"][-1]["state"], "verified")

    def test_an_interrupted_retry_cannot_reset_the_budget_or_earn_early_credit(self):
        spans = self.store.trace["resourceSpans"][0]["scopeSpans"][0]["spans"]
        dropped = spans.pop()
        self.store.confirmed_missing = lambda trace: {dropped["spanId"]}

        def no_ack(data):
            self.store.sent.append(data)
            raise TimeoutError
        self.store.submit = no_ack
        replay(self.path, self.receipt, self.store)
        retry = resume(self.path, self.receipt, self.store)
        self.assertNotIn("history", retry)
        for _ in range(3):
            result = resume(self.path, self.receipt, self.store)
            self.assertEqual(result["state"], "partial")
            self.assertNotIn("usage", result)
            self.assertEqual(result["missing_count"], 1)
        self.assertEqual(len(self.store.sent), 2)
        spans.append(dropped)
        self.store.confirmed_missing = lambda trace: set()
        complete = resume(self.path, self.receipt, self.store)
        self.assertEqual(complete["state"], "verified")
        self.assertEqual(len(complete["history"]), 10)
        self.assertEqual([r["attempt"] for r in complete["ledger"]], [1, 2])
        self.assertEqual(len(self.store.sent), 2)

    def test_lag_unavailable_reader_or_conflicting_payload_cannot_authorize_a_retry(self):
        def interrupted(data):
            self.store.sent.append(data)
            raise TimeoutError
        self.store.submit = interrupted
        replay(self.path, self.receipt, self.store)

        def no_reader(trace):
            raise TimeoutError("private")
        self.store.read = no_reader
        result = resume(self.path, self.receipt, self.store)
        self.assertEqual(result["state"], "unverifiable")
        self.assertNotIn("private", str(result))

        self.store.read = lambda trace: self.store.trace
        spans = self.store.trace["resourceSpans"][0]["scopeSpans"][0]["spans"]
        dropped = spans.pop()
        # A partial view alone may just be stale.
        self.assertEqual(resume(self.path, self.receipt, self.store)["state"], "partial")
        self.store.confirmed_missing = lambda trace: {dropped["spanId"]}
        spans[0]["name"] = "changed"
        self.assertEqual(resume(self.path, self.receipt, self.store)["state"], "partial")
        spans.append(spans[0])
        self.assertEqual(resume(self.path, self.receipt, self.store)["state"], "partial")
        self.assertEqual(len(self.store.sent), 1)

    def test_retry_rechecks_authorization_and_destination_after_readback(self):
        for change in ("destination", "revoked"):
            store = Destination(self.path)
            dropped = store.trace["resourceSpans"][0]["scopeSpans"][0]["spans"].pop()
            def confirm(trace):
                if change == "destination":
                    store.instance = "rebuilt"
                else:
                    (self.path / "manifest.json").unlink()
                return {dropped["spanId"]}
            store.confirmed_missing = confirm
            replay(self.path, self.receipt, store)
            self.assertEqual(resume(self.path, self.receipt, store)["state"], "failed")
            self.assertEqual(len(store.sent), 1)

    def test_retry_requires_final_readback_and_a_verified_trace_is_never_credited_twice(self):
        spans = self.store.trace["resourceSpans"][0]["scopeSpans"][0]["spans"]
        dropped = spans.pop()
        self.store.confirmed_missing = lambda trace: {dropped["spanId"]}
        replay(self.path, self.receipt, self.store)

        def offline(trace):
            raise TimeoutError
        def restore(data):
            self.store.sent.append(data)
            spans.append(dropped)
            self.store.confirmed_missing = lambda trace: set()
            self.store.read = offline
        self.store.submit = restore
        result = resume(self.path, self.receipt, self.store)
        self.assertEqual(result["state"], "unverifiable")
        self.assertNotIn("history", result)
        self.store.read = lambda trace: self.store.trace
        result = resume(self.path, self.receipt, self.store)
        self.assertEqual(result["state"], "verified")
        self.assertEqual(result["missing_count"], 0)
        self.assertEqual(result["ledger"][-1]["state"], "verified")
        repeated = resume(self.path, self.receipt, self.store)
        self.assertNotIn("history", repeated)
        self.assertNotIn("usage", repeated)
        self.assertEqual(len(self.store.sent), 2)

    def test_jaeger_returns_separate_resource_groups_for_separate_posts(self):
        from copy import deepcopy
        from trace_replay import reconcile

        payload = (self.path / "traces.otlp.jsonl").read_bytes()
        observed = self.store.trace
        root, = observed["resourceSpans"]
        child = deepcopy(root)
        observed["resourceSpans"].append(child)
        root["scopeSpans"][0]["spans"].pop()
        child["scopeSpans"][0]["spans"].pop(0)
        self.assertEqual(reconcile(payload, observed)["state"], "verified")
        child["scopeSpans"][0]["scope"]["name"] = "other"
        self.assertEqual(reconcile(payload, observed)["state"], "partial")
        child["scopeSpans"][0]["scope"]["name"] = "uncharted_xo.review"
        child["resource"]["attributes"].pop(0)
        self.assertEqual(reconcile(payload, observed)["state"], "partial")
        self.assertEqual(reconcile(payload, {"resourceSpans": [root, root]})["state"], "partial")

    def test_a_rebuilt_store_cannot_supply_the_original_recovery_receipt(self):
        def interrupted(data):
            raise TimeoutError
        self.store.submit = interrupted
        replay(self.path, self.receipt, self.store)
        def changed(trace):
            self.store.instance = "replacement"
            return self.store.trace
        self.store.read = changed
        result = resume(self.path, self.receipt, self.store)
        self.assertEqual(result["state"], "failed")
        self.assertNotIn("history", result)

    def test_unknown_or_malformed_loss_evidence_does_not_authorize_delivery(self):
        dropped = self.store.trace["resourceSpans"][0]["scopeSpans"][0]["spans"].pop()
        replay(self.path, self.receipt, self.store)
        def timeout(trace):
            raise TimeoutError
        self.store.confirmed_missing = timeout
        self.assertEqual(resume(self.path, self.receipt, self.store)["state"], "unverifiable")
        for bad in (None, "unknown", {dropped["spanId"], "foreign"}):
            self.store.confirmed_missing = lambda trace: bad
            self.assertEqual(resume(self.path, self.receipt, self.store)["state"], "unverifiable")
        self.assertEqual(len(self.store.sent), 1)

    def test_confirmed_total_loss_needs_an_explicit_empty_read_then_retries_both(self):
        def interrupted(data):
            self.store.sent.append(data)
            raise TimeoutError
        self.store.submit = interrupted
        replay(self.path, self.receipt, self.store)
        self.store.confirmed_missing = lambda trace: {self.store.child["spanId"], self.store.root["spanId"]}
        self.store.read = lambda trace: {"resourceSpans": []}
        def deliver(data):
            self.store.confirmed_missing = lambda trace: set()
            self.store.sent.append(data)
            self.store.read = lambda trace: self.store.trace
        self.store.submit = deliver
        result = resume(self.path, self.receipt, self.store)
        self.assertEqual(result["state"], "verified")
        self.assertEqual(len(self.store.sent), 2)
        self.assertEqual(self.store.sent[0], self.store.sent[1])

    def test_a_visible_first_copy_cannot_verify_a_second_full_post_in_flight(self):
        def delayed_second(data):
            self.store.sent.append(data)
            if len(self.store.sent) == 2:
                raise TimeoutError
        self.store.submit = delayed_second
        replay(self.path, self.receipt, self.store)
        result = resume(self.path, self.receipt, self.store)
        self.assertEqual(result["state"], "unverifiable")
        self.assertNotIn("history", result)
        self.assertEqual(len(self.store.sent), 2)

    def test_split_groups_report_all_bad_spans_in_query_order(self):
        from copy import deepcopy
        from trace_replay import reconcile

        payload = (self.path / "traces.otlp.jsonl").read_bytes()
        first, = self.store.trace["resourceSpans"]
        second = deepcopy(first)
        self.store.trace["resourceSpans"].append(second)
        second["scopeSpans"][0]["spans"] = [None]
        first["scopeSpans"][0]["spans"].pop()
        self.assertEqual(reconcile(payload, self.store.trace)["record"], "span 2")
        first["scopeSpans"][0]["spans"] = [{}]
        self.assertEqual(reconcile(payload, self.store.trace)["record"], "span 1, span 2")

    def test_a_returned_ledger_is_a_snapshot_and_cannot_reopen_a_verified_trace(self):
        def timeout(data):
            raise TimeoutError

        self.store.submit = timeout
        first = replay(self.path, self.receipt, self.store)
        original = first["ledger"][0]["state"]
        recovered = resume(self.path, self.receipt, self.store)
        self.assertEqual(recovered["state"], "verified")
        self.assertEqual(first["ledger"][0]["state"], original)
        recovered["ledger"][0]["state"] = original
        self.assertNotIn("history", resume(self.path, self.receipt, self.store))

    def test_a_full_read_conflicting_with_proven_nondelivery_earns_no_credit(self):
        def timeout(data):
            self.store.sent.append(data)
            raise TimeoutError

        self.store.submit = timeout
        self.store.confirmed_missing = lambda trace: {self.store.child["spanId"]}
        replay(self.path, self.receipt, self.store)
        result = resume(self.path, self.receipt, self.store)
        self.assertEqual(result["state"], "partial")
        self.assertNotIn("history", result)
        self.assertEqual(len(self.store.sent), 1)

    def test_split_groups_report_bad_records_even_when_metadata_conflicts(self):
        from copy import deepcopy
        from trace_replay import reconcile

        payload = (self.path / "traces.otlp.jsonl").read_bytes()
        first, = self.store.trace["resourceSpans"]
        second = deepcopy(first)
        first["scopeSpans"][0]["spans"] = [None]
        second["scopeSpans"][0]["spans"] = [{}]
        second["scopeSpans"][0]["scope"]["name"] = "different"
        result = reconcile(payload, {"resourceSpans": [first, second]})
        self.assertEqual(result["record"], "span 1, span 2")
        malformed = reconcile(payload, {"resourceSpans": [None, {}]})
        self.assertEqual(malformed["record"], "resource 1, resource 2")

    def test_destination_change_while_checking_loss_cancels_credit(self):
        def timeout(data):
            raise TimeoutError
        def moved(trace):
            self.store.namespace = "other"
            return set()
        self.store.submit = timeout
        self.store.confirmed_missing = moved
        replay(self.path, self.receipt, self.store)
        result = resume(self.path, self.receipt, self.store)
        self.assertEqual(result["state"], "failed")
        self.assertNotIn("history", result)

    def test_retry_credit_requires_consistent_current_loss_evidence(self):
        for timeout in (False, True):
            with self.subTest(timeout=timeout):
                store = Destination(self.path)
                spans = store.trace["resourceSpans"][0]["scopeSpans"][0]["spans"]
                child = spans.pop()
                store.confirmed_missing = lambda trace: {child["spanId"]}
                replay(self.path, self.receipt, store)

                def retry(data):
                    store.sent.append(data)
                    spans.append(child)
                    store.confirmed_missing = lambda trace: {store.root["spanId"]}
                    if timeout:
                        raise TimeoutError

                store.submit = retry
                result = resume(self.path, self.receipt, store)
                if timeout:
                    result = resume(self.path, self.receipt, store)
                self.assertEqual(result["state"], "partial")
                self.assertNotIn("history", result)
                self.assertEqual(len(store.sent), 2)

    def test_bad_resource_does_not_hide_bad_span_in_a_readable_group(self):
        from trace_replay import reconcile

        payload = (self.path / "traces.otlp.jsonl").read_bytes()
        group, = self.store.trace["resourceSpans"]
        group["scopeSpans"][0]["spans"] = [None]
        observed = {"resourceSpans": [group, None]}
        self.assertEqual(reconcile(payload, observed)["record"], "resource 2, span 1")

    def test_rebuilds_one_ordered_history_from_two_independent_queries(self):
        result = replay(self.path, self.receipt, self.store)
        self.assertEqual(result["state"], "verified")
        self.assertEqual(self.store.sent, [(self.path / "traces.otlp.jsonl").read_bytes()] * 2)
        history = result["history"]
        self.assertEqual([e["event_type"] for e in history], [
            "finding", "reply", "verification_requested", "push", "stale", "cancelled",
            "verification_requested", "provider_unavailable", "retry", "verified",
        ])
        self.assertEqual(history[-1]["retry_of"], history[-3]["attempt_id"])
        self.assertEqual(history[-1]["reason"], "fixed")
        self.assertEqual(len({e["event_id"] for e in history}), 10)

    def test_exchanged_or_invalid_generation_fails_before_transmission(self):
        wrong = dict(self.receipt, checksums_sha256="0"*64)
        self.assertEqual(replay(self.path, wrong, self.store)["state"], "failed")
        (self.path / "manifest.json").write_bytes(b"secret")
        self.assertEqual(replay(self.path, self.receipt, self.store), {"state": "failed"})
        self.assertFalse(self.store.sent)

    def test_no_reader_is_unverifiable_and_rejected_submission_fails(self):
        def unavailable(_):
            raise TimeoutError("synthetic private text")
        self.store.read = unavailable
        self.assertEqual(replay(self.path, self.receipt, self.store)["state"], "unverifiable")
        self.assertEqual(len(self.store.sent), 1)
        self.store = Destination(self.path)
        self.store.submit = unavailable
        self.assertEqual(replay(self.path, self.receipt, self.store)["state"], "failed")

    def test_reconciliation_rejects_missing_duplicate_or_altered_evidence(self):
        from trace_replay import reconcile
        payload = (self.path / "traces.otlp.jsonl").read_bytes()
        for change in ("parent", "duplicate", "missing", "extra",
                       "event", "trace", "span", "retry", "empty"):
            with self.subTest(change):
                store = Destination(self.path)
                spans = store.trace["resourceSpans"][0]["scopeSpans"][0]["spans"]
                match change:
                    case "parent": store.child["parentSpanId"] = "a" * 16
                    case "duplicate": spans[0] = spans[1]
                    case "missing": spans.pop()
                    case "extra": store.root["attributes"] = [{"key": "billing"}]
                    case "event": store.child["events"].append(store.root["events"][0])
                    case "trace": store.child["traceId"] = "b" * 32
                    case "span": store.root["spanId"] = "a" * 16
                    case "retry":
                        attr = next(a for a in store.child["events"][0]["attributes"]
                                    if a["key"] == "uncharted_xo.retry_of")
                        attr["value"]["stringValue"] = "different"
                    case "empty": store.trace["resourceSpans"] = []
                self.assertEqual(reconcile(payload, store.trace), {"state": "partial"})

    def test_unreadable_query_is_distinct_from_a_missing_span(self):
        from trace_replay import reconcile
        payload = (self.path / "traces.otlp.jsonl").read_bytes()
        for reply in (None, {"error": "private"}, {"resourceSpans": "invalid"}):
            self.assertEqual(reconcile(payload, reply), {"state": "unverifiable"})

    def test_bad_records_report_only_their_position(self):
        from trace_replay import reconcile
        payload = (self.path / "traces.otlp.jsonl").read_bytes()
        for event in ({}, None, {"timeUnixNano": float("nan")},
                      {"timeUnixNano": "9" * 100, "attributes": []}):
            self.store.child["events"][0] = event
            self.assertEqual(reconcile(payload, self.store.trace),
                             {"state": "partial", "record": "span 2 event 1"})
        self.store = Destination(self.path)
        del self.store.child["events"][0]["name"]
        del self.store.child["events"][1]["attributes"][0]["value"]["stringValue"]
        self.assertEqual(reconcile(payload, self.store.trace),
                         {"state": "partial", "record": "span 2 event 1, span 2 event 2"})
        self.store = Destination(self.path)
        self.store.trace["resourceSpans"][0]["scopeSpans"][0]["spans"][0] = None
        self.assertEqual(reconcile(payload, self.store.trace),
                         {"state": "partial", "record": "span 1"})

    def test_all_unreadable_spans_are_identified_in_query_order(self):
        from trace_replay import reconcile
        payload = (self.path / "traces.otlp.jsonl").read_bytes()
        for field in ("startTimeUnixNano", "endTimeUnixNano", "traceId", "name", "spanId"):
            with self.subTest(field=field):
                store = Destination(self.path)
                del store.root[field]
                store.child[field] = float("nan")
                self.assertEqual(reconcile(payload, store.trace),
                                 {"state": "partial", "record": "span 1, span 2"})

    def test_each_endpoint_and_duration_must_agree_within_one_millisecond(self):
        from trace_replay import reconcile
        payload = (self.path / "traces.otlp.jsonl").read_bytes()
        for start, end, state in (
            (1_000_000, 1_000_000, "verified"), (-1_000_000, 0, "verified"),
            (1_000_001, 0, "partial"), (0, -1_000_001, "partial"),
            (-600_000, 600_000, "partial"),
        ):
            with self.subTest(start=start, end=end):
                store = Destination(self.path)
                for key, drift in (("startTimeUnixNano", start), ("endTimeUnixNano", end)):
                    store.root[key] = str(int(store.root[key]) + drift)
                self.assertEqual(reconcile(payload, store.trace)["state"], state)

    def test_removed_generation_cannot_authorize_a_second_submission(self):
        def revoke(trace):
            (self.path / "checksums.sha256").unlink()
            return self.store.trace
        self.store.read = revoke
        result = replay(self.path, self.receipt, self.store)
        self.assertEqual(result["state"], "failed")
        self.assertEqual(len(self.store.sent), 1)
        self.assertNotIn("history", result)

    def test_both_reads_are_required_and_a_changed_second_read_earns_no_credit(self):
        reads = []
        def read(trace):
            reads.append(trace)
            if len(reads) == 2:
                self.store.child["events"].pop()
            return self.store.trace
        self.store.read = read
        result = replay(self.path, self.receipt, self.store)
        self.assertEqual(reads, [self.store.root["traceId"]] * 2)
        self.assertEqual(result["state"], "partial")
        self.assertNotIn("history", result)
        self.assertEqual([r["state"] for r in result["ledger"]], ["verified", "partial"])

    def test_histories_keep_all_three_reviewers_and_unknown_usage(self):
        for platform in ("claude_code_cloud", "codex_cloud", "antigravity_remote_agent"):
            for scenario, reason in (("completed", "fixed"), ("quota", "quota_exhausted"),
                                     ("outage", "provider_outage")):
                path = self.path.parent / (platform + scenario)
                receipt = capture(path, platform=platform, revision="b"*40, scenario=scenario)
                store = Destination(path)
                result = replay(path, receipt, store)
                events = result["history"]
                self.assertEqual(len(events), 8 if scenario == "outage" else 10)
                self.assertEqual(events[-1]["reason"], reason)
                for event in events:
                    self.assertEqual(event["reviewer"], platform.split("_")[0])
                    self.assertEqual(event["pr"], "300")
                    self.assertEqual(event["finding_id"], events[0]["event_id"])
                self.assertEqual(result["usage"], {"tokens": None, "cost_usd": None})
                self.assertEqual(result["ledger"][0]["bundle_digest"], receipt["checksums_sha256"])
                self.assertEqual(replay(path, receipt, store)["state"], "failed")
                self.assertEqual(len(store.sent), 2)


def local_host(binary, *, exercise):
    return exercise(4318, 16686, "writer", "reader")


class HTTPAdapter(unittest.TestCase):
    def setUp(self):
        from http.client import HTTPConnection
        from unittest.mock import patch
        from trace_replay import Jaeger
        self.server = Jaeger(4318, 16686, "writer", "reader")
        self.send = self.enterContext(patch.object(HTTPConnection, "request", autospec=True))
        self.response = self.enterContext(patch.object(HTTPConnection, "getresponse"))
        self.response.return_value.status = 200
        self.response.return_value.length = 0

    def test_interrupted_demo_posts_root_then_child_once_per_trace(self):
        import io
        from unittest.mock import patch
        from trace_replay import main

        batches = {}
        routes = []
        def request(conn, method, path, data, headers):
            routes.append((method, conn.port))
            if method == "POST":
                batch = json.loads(data)
                span, = batch["resourceSpans"][0]["scopeSpans"][0]["spans"]
                trace = span["traceId"]
                if trace in batches:
                    stored = batches[trace]["resourceSpans"][0]["scopeSpans"][0]["spans"]
                    self.assertEqual(span["parentSpanId"], stored[0]["spanId"])
                    stored.append(span)
                else:
                    self.assertNotIn("parentSpanId", span)
                    batches[trace] = batch
                reply = {}
            else:
                reply = {"result": batches[path.rsplit("/", 1)[1]]}
            self.response.return_value.read.return_value = json.dumps(reply).encode()

        self.send.side_effect = request
        args = ["trace_replay", "--interrupt", "--jaeger", "private",
                "--platform", "codex_cloud", "--revision", "a"*40]
        self.enterContext(patch("host.check.SIGNALS", ()))
        with patch("sys.argv", args), patch("host.check.run", side_effect=local_host), \
             patch("sys.stdout", new_callable=io.StringIO) as output:
            self.assertEqual(main(), 0)
        self.assertEqual(routes, [("POST", 4318), ("GET", 16686)] * 6)
        receipts = json.loads(output.getvalue())["receipts"]
        self.assertEqual([(r["spans_read"], r["events_read"], r["missing_count"])
                          for r in receipts], [(2, 10, 0), (2, 8, 0), (2, 10, 0)])
        self.assertNotIn("traceId", output.getvalue())

    def test_two_pending_traces_keep_their_own_withheld_children(self):
        from trace_replay import InterruptedJaeger

        relay = InterruptedJaeger(4318, 16686, "writer", "reader")
        with tempfile.TemporaryDirectory() as root:
            pending = []
            for name in ("a", "b"):
                path = Path(root) / name
                receipt = capture(path, platform="codex_cloud", revision="b" * 40)
                self.response.return_value.read.return_value = b"{}"
                replay(path, receipt, relay)
                batch = json.loads(self.send.call_args.args[3])
                pending.append((path, receipt, batch))
            for path, receipt, root_only in pending:
                full = json.loads((path / "traces.otlp.jsonl").read_bytes())
                self.response.return_value.read.side_effect = [
                    json.dumps({"result": root_only}).encode(), b"{}",
                    json.dumps({"result": full}).encode(),
                ]
                self.assertEqual(resume(path, receipt, relay)["state"], "verified")

    def test_separate_loopback_routes_and_credentials(self):
        trace = "b" * 32
        self.response.return_value.read.return_value = b'{"partialSuccess":{}}'
        self.server.submit(b"batch")
        self.response.return_value.read.return_value = b'{"result":{"resourceSpans":[]}}'
        self.assertEqual(self.server.read(trace), {"resourceSpans": []})
        routes = [(conn.host, conn.port, method, path, data, headers["Authorization"])
                  for (conn, method, path, data, headers), _ in self.send.call_args_list]
        self.assertEqual(routes, [
            ("127.0.0.1", 4318, "POST", "/v1/traces", b"batch", "writer"),
            ("127.0.0.1", 16686, "GET", "/api/v3/traces/" + trace, None, "reader"),
        ])

    def test_polls_only_missing_traces_and_rejects_ambiguous_responses(self):
        from unittest.mock import Mock
        trace = "a"*32
        self.response.side_effect = [
            Mock(status=404, length=0, read=lambda _: b""),
            Mock(status=200, length=0, read=lambda _: b'{"result":{"resourceSpans":[]}}')
        ]
        self.assertEqual(self.server.read(trace), {"resourceSpans": []})
        self.response.side_effect = None
        for code, raw in [(401, b"no"), (200, b'{}'), (200, b'{"result":{},"result":{}}'),
                          (200, b'{"result":{},"error":{}}'), (200, b'{"result":null}'),
                          (200, b'{"result":{"error":"private"}}'),
                          (200, b'{"result":{"resourceSpans":"invalid"}}')]:
            with self.subTest(code=code, raw=raw), self.assertRaises(ValueError):
                self.response.return_value.status = code
                self.response.return_value.read.return_value = raw
                self.server.read(trace)

    def test_late_success_is_rejected(self):
        from unittest.mock import patch
        self.response.return_value.read.return_value = b'{"result":{"resourceSpans":[]}}'
        with patch("trace_replay.monotonic", return_value=10), \
             patch("host.check.monotonic", side_effect=[10, 15.01]), self.assertRaises(ValueError):
            self.server.read("a" * 32)
        self.send.assert_called_once()

    def test_valid_json_before_a_premature_disconnect_is_not_evidence(self):
        from http.client import HTTPResponse
        from io import BytesIO
        from unittest.mock import Mock
        for send, argument, body in (
            (self.server.submit, b"batch", b'{}'),
            (self.server.read, "a" * 32, b'{"result":{"resourceSpans":[]}}'),
        ):
            sock = Mock()
            header = f"HTTP/1.1 200 OK\r\nContent-Length: {len(body) + 1}\r\n\r\n"
            sock.makefile.return_value = BytesIO(header.encode() + body)
            response = HTTPResponse(sock)
            response.begin()
            self.response.return_value = response
            with self.subTest(send=send.__name__), self.assertRaises(ValueError):
                send(argument)

    def test_stalled_body_is_interrupted_and_reports_the_last_observation(self):
        import signal
        from unittest.mock import patch
        def stalled(_):
            handler = signal.getsignal(signal.SIGALRM)
            self.assertTrue(callable(handler))
            handler(signal.SIGALRM, None)
        self.response.return_value.read.side_effect = stalled
        previous = signal.getsignal(signal.SIGALRM)
        with patch("signal.setitimer") as timer:
            with self.assertRaisesRegex(ValueError, "last observation: request timed out"):
                self.server.read("a" * 32)
            self.assertEqual(timer.call_args_list[0].args, (signal.ITIMER_REAL, 2))
            self.assertEqual(timer.call_args_list[-1].args, (signal.ITIMER_REAL, 0))
        self.assertEqual(signal.getsignal(signal.SIGALRM), previous)

    def test_bad_acknowledgements_never_trigger_a_query(self):
        for code, raw in [(403, b"{}"), (200, b'{"partialSuccess":{"rejectedSpans":"1"}}'),
                          (200, b"[]"), (200, b'{"error":"bad"}'), (200, b'{"partialSuccess":null}'),
                          (200, b'{}' + b' ' * 999998)]:
            self.response.return_value.status = code
            self.response.return_value.read.return_value = raw
            with self.subTest(code=code, size=len(raw)), self.assertRaises(ValueError):
                self.server.submit(b"batch")


# Jaeger 2.23.0's whole answer for a trace it doesn't hold, sent with status 404.
# From returnTraces in its apiv3/http_gateway.go at commit d723f91. http.Error adds the newline.
UNKNOWN_TRACE = b'{"error":{"httpCode":404,"message":"No traces found"}}\n'


class TotalLoss(unittest.TestCase):
    """Recovery through the real adapter. Only HTTP and the clock are fake."""

    def setUp(self):
        from http.client import HTTPConnection
        from unittest.mock import patch
        from trace_replay import Jaeger

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "bundle"
        self.receipt = capture(self.path, platform="codex_cloud", revision="b" * 40)
        self.full = (self.path / "traces.otlp.jsonl").read_bytes()
        spans = json.loads(self.full)["resourceSpans"][0]["scopeSpans"][0]["spans"]
        self.ids = {span["spanId"] for span in spans}
        self.handed = []  # every submission, lost ones included
        self.posts = []  # only what reached the server
        self.stored = None
        self.unknown = (404, UNKNOWN_TRACE)
        self.now = 0.0
        self.latency = 0.0
        self.arrives_at = float("inf")
        self.enterContext(patch.object(HTTPConnection, "request", autospec=True, side_effect=self.request))
        self.response = self.enterContext(patch.object(HTTPConnection, "getresponse")).return_value
        self.response.length = 0
        for clock in ("trace_replay.monotonic", "host.check.monotonic"):
            self.enterContext(patch(clock, side_effect=lambda: self.now))
        self.enterContext(patch("host.check.sleep", side_effect=self.sleep))

        class Relay(Jaeger):
            """Loses whole deliveries on the way and can prove it."""
            losing = True
            missing = frozenset()

            def submit(relay, data):
                self.handed.append(data)
                if relay.losing:
                    relay.missing = frozenset(self.ids)
                    raise TimeoutError
                relay.missing = frozenset()
                super().submit(data)

            def confirmed_missing(relay, trace):
                return relay.missing

        self.relay = Relay(4318, 16686, "writer", "reader")

    def sleep(self, seconds):
        self.now += seconds

    def request(self, conn, method, path, data, headers):
        if method == "POST":
            self.posts.append(data)
            self.stored = json.loads(data)
            self.response.status, body = 200, b"{}"
        elif self.stored is None and self.now < self.arrives_at:
            self.now += min(self.latency, conn.timeout)
            if self.latency > conn.timeout:
                raise TimeoutError
            self.response.status, body = self.unknown
        else:
            self.now += min(self.latency, conn.timeout)
            stored = self.stored or json.loads(self.full)
            self.response.status, body = 200, json.dumps({"result": stored}).encode()
        self.response.read.return_value = body

    def lose_then_resume(self, *, losing=False):
        self.assertEqual(replay(self.path, self.receipt, self.relay)["state"], "failed")
        self.relay.losing = losing
        return resume(self.path, self.receipt, self.relay)

    def test_a_confirmed_total_loss_is_retried_once_and_verified(self):
        result = self.lose_then_resume()
        self.assertEqual((result["state"], result["span_count"], result["missing_count"]), ("verified", 2, 0))
        self.assertEqual(self.posts, [self.full])
        self.assertEqual([row["state"] for row in result["ledger"]], ["partial", "verified"])

    def test_a_slow_store_is_still_read_as_empty(self):
        for self.latency in (0.01, 0.06, 0.2, 0.7):
            with self.subTest(latency=self.latency):
                self.stored = None
                self.relay.ledger.clear()
                self.relay.losing = True
                self.assertEqual(self.lose_then_resume()["state"], "verified")

    def test_a_stalled_store_is_not_read_as_empty(self):
        self.latency = 2.1
        self.assertEqual(self.lose_then_resume()["state"], "unverifiable")
        self.assertEqual(self.posts, [])

    def test_an_empty_store_without_proof_of_total_loss_sends_nothing(self):
        for proven in (set(), {min(self.ids)}):
            with self.subTest(proven=len(proven)):
                self.relay.ledger.clear()
                self.relay.losing = True
                self.relay.confirmed_missing = lambda trace: proven
                result = self.lose_then_resume()
                self.assertEqual(result["state"], "unverifiable")
                self.assertEqual([row["state"] for row in result["ledger"]], ["unverifiable"])
                self.assertEqual(self.posts, [])

    def test_any_other_answer_stays_an_error_and_sends_nothing(self):
        self.assertEqual(self.lose_then_resume()["state"], "verified")  # the exact answer would retry
        for status, body in (
            (404, b""), (404, b"404 page not found\n"), (404, UNKNOWN_TRACE.strip()),
            (404, UNKNOWN_TRACE.replace(b"No traces", b"No tenant")), (404, b"{"),
            (500, UNKNOWN_TRACE), (500, b""), (200, UNKNOWN_TRACE), (200, b"{"), (200, b"\xff"),
        ):
            with self.subTest(status=status, body=body):
                self.relay.ledger.clear()
                self.relay.losing = True
                self.posts.clear()
                self.stored, self.unknown = None, (status, body)
                result = self.lose_then_resume()
                self.assertEqual(result["state"], "unverifiable")
                self.assertEqual((self.posts, len(result["ledger"])), ([], 1))

    def test_a_failure_after_an_empty_answer_sends_nothing(self):
        from itertools import chain, repeat
        from unittest.mock import patch
        for later in (ConnectionRefusedError, TimeoutError, (500, b"")):
            answers = chain([(404, UNKNOWN_TRACE)], repeat(later))
            with self.subTest(later=later), patch("host.check.request", side_effect=answers):
                self.relay.ledger.clear()
                self.relay.losing, self.now = True, 0.0
                result = self.lose_then_resume()
                self.assertEqual((result["state"], len(result["ledger"])), ("unverifiable", 1))

    def test_a_trace_that_appears_late_needs_no_retry(self):
        self.relay.confirmed_missing = lambda trace: set()
        for self.latency, arrives in ((0, 4.9), (1, 3.5), (1.7, 2.5)):
            with self.subTest(latency=self.latency):
                self.relay.ledger.clear()
                self.relay.losing = True
                self.now, self.arrives_at = 0.0, float("inf")
                self.assertEqual(replay(self.path, self.receipt, self.relay)["state"], "failed")
                self.arrives_at = arrives
                self.assertEqual(resume(self.path, self.receipt, self.relay)["state"], "verified")
                self.assertEqual(self.posts, [])

    def test_a_second_total_loss_gets_no_second_retry(self):
        self.lose_then_resume(losing=True)
        for _ in range(2):
            result = resume(self.path, self.receipt, self.relay)
            self.assertEqual((result["state"], result["missing_count"]), ("partial", 2))
        self.assertEqual(self.handed, [self.full] * 2)
        self.assertEqual(self.posts, [])


class Command(unittest.TestCase):
    def test_host_timeout_and_three_scenario_output_are_sanitized(self):
        import io
        import subprocess
        from unittest.mock import Mock, patch
        from trace_replay import main
        args = ["trace_replay", "--jaeger", "private", "--platform", "codex_cloud",
                "--revision", "e" * 40]
        store = Mock(instance="demo", namespace="demo", ledger=[])
        store.read.side_effect = lambda trace: json.loads(store.submit.call_args.args[0])
        with patch("sys.argv", args), patch("signal.signal"), patch("trace_replay.Jaeger", return_value=store):
            with patch("host.check.run", side_effect=subprocess.TimeoutExpired("private", 2)), \
                 patch("sys.stdout", new_callable=io.StringIO) as output:
                self.assertEqual(main(), 1)
                self.assertEqual(json.loads(output.getvalue()), {"state": "failed"})
            with patch("host.check.run", side_effect=local_host), \
                 patch("sys.stdout", new_callable=io.StringIO) as output:
                self.assertEqual(main(), 0)
                result = json.loads(output.getvalue())
        self.assertEqual(result["state"], "verified")
        self.assertEqual([(r["scenario"], r["submissions"], r["events_read"], r["terminal"])
                          for r in result["receipts"]], [
            ("completed", 2, 10, "verified"), ("outage", 2, 8, "provider_unavailable"),
            ("quota", 2, 10, "quota_stop"),
        ])
        self.assertEqual(store.read.call_count, 6)
        for forbidden in ("history", "traceId", "attributes", "ledger", "private"):
            self.assertNotIn(forbidden, output.getvalue())

    def test_invalid_host_and_parameters_give_only_a_failed_receipt(self):
        import subprocess
        import sys
        for revision in ("e" * 40, "private-marker"):
            done = subprocess.run(
                [sys.executable, "-B", Path(__file__).with_name("trace_replay.py"),
                 "--jaeger", "private-marker", "--platform", "codex_cloud",
                 "--revision", revision],
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(done.returncode, 1)
            self.assertEqual(done.stderr, "")
            self.assertEqual(json.loads(done.stdout), {"state": "failed"})
