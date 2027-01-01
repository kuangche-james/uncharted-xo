"""Offline checks for the disposable replay demonstration."""
import json
import tempfile
import unittest
from pathlib import Path

from trace_bundle import capture
from trace_replay import replay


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


class Command(unittest.TestCase):
    def test_host_timeout_and_three_scenario_output_are_sanitized(self):
        import io
        import subprocess
        from unittest.mock import Mock, patch
        from trace_replay import main
        args = ["trace_replay", "--jaeger", "private", "--platform", "codex_cloud",
                "--revision", "e" * 40]
        def run(binary, *, exercise):
            return exercise(4318, 16686, "writer", "reader")
        store = Mock(instance="demo", namespace="demo", ledger=[])
        store.read.side_effect = lambda trace: json.loads(store.submit.call_args.args[0])
        with patch("sys.argv", args), patch("signal.signal"), patch("trace_replay.Jaeger", return_value=store):
            with patch("host.check.run", side_effect=subprocess.TimeoutExpired("private", 2)), \
                 patch("sys.stdout", new_callable=io.StringIO) as output:
                self.assertEqual(main(), 1)
                self.assertEqual(json.loads(output.getvalue()), {"state": "failed"})
            with patch("host.check.run", side_effect=run), \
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
