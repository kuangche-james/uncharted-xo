"""Offline checks for the disposable retention and recovery exercise."""

import json
import tempfile
import time
import unittest
from pathlib import Path

import trace_rebuild as rebuild

DAY = 86_400_000_000_000
REVISION = "a" * 40


class Store:
    """One resource per synthetic submission, as in the Jaeger v3 search response."""

    def __init__(self):
        self.instance = "new"
        self.ledger = []
        self.namespace = "demo"
        self.resources = []

    def empty(self):
        return not self.resources

    def submit(self, data):
        self.resources.extend(json.loads(data)["resourceSpans"])

    def read_all(self):
        return self.resources[::-1]


class Rebuild(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.start = time.time_ns() - DAY
        self.source = rebuild.Retention(self.root, "codex_cloud", REVISION, self.start)

    def test_invalid_capture_time_never_publishes_a_bundle(self):
        from unittest.mock import patch
        import trace_bundle

        path = self.root / "bundle"
        with patch("time.time_ns", return_value=self.start):
            for stamp in (self.start - 30 * DAY, self.start + 1):
                with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                    trace_bundle.capture(path, platform="codex_cloud", revision=REVISION,
                                         captured_ns=stamp)
                self.assertFalse(path.exists())
            trace_bundle.capture(path, platform="codex_cloud", revision=REVISION,
                                 captured_ns=self.start - 30 * DAY + 1)
        self.assertTrue(path.is_dir())

    def test_failed_capture_removes_only_its_own_directory(self):
        from unittest.mock import patch

        keep = self.source.capture()
        before = set(self.root.iterdir())
        with patch("os.link", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                self.source.capture()
        self.assertEqual(set(self.root.iterdir()), before)
        self.assertEqual(set(self.source.inventory()), {keep})

    def test_rejected_bundle_leaves_no_copy(self):
        from unittest.mock import patch
        import trace_bundle

        capture = trace_bundle.capture

        def damage_bundle(path, **kwargs):
            receipt = capture(path, **kwargs)
            (path / "checksums.sha256").unlink()
            return receipt

        with patch.object(trace_bundle, "capture", damage_bundle):
            with self.assertRaises(ValueError):
                self.source.capture()
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(self.source.inventory(), {})

    def test_expiry_removes_stopped_copies_at_original_capture_deadlines(self):
        diagnostic = self.source.capture(diagnostic=True)
        old = self.source.capture()
        self.source.advance(self.start + DAY)
        new = self.source.capture()
        for elapsed, expected in (
            (7 * DAY - 1, {diagnostic, old, new}),
            (7 * DAY, {old, new}),
            (30 * DAY - 1, {old, new}),
            (30 * DAY, {new}),
            (31 * DAY, set()),
        ):
            with self.subTest(elapsed=elapsed):
                self.source.advance(self.start + elapsed)
                self.assertEqual(set(self.source.inventory()), expected)
                self.assertEqual(len(list(self.root.iterdir())), len(expected))

    def test_revocation_and_erasure_remove_only_selected_copies_before_expiry(self):
        revoked = self.source.capture()
        keep = self.source.capture()
        erased = self.source.capture()
        self.source.advance(self.start + DAY, revoked=iter([revoked]), erased=iter([erased]))
        self.assertEqual(len(list(self.root.iterdir())), 1)
        self.source.advance(self.start + 2 * DAY)
        self.assertEqual(set(self.source.inventory()), {keep})

    def test_failed_removal_blocks_recovery_and_clock_rollback(self):
        from unittest.mock import patch

        revoked = self.source.capture()
        keep = self.source.capture()
        erased = self.source.capture()
        with patch("shutil.rmtree", side_effect=OSError("private")):
            with self.assertRaises(OSError):
                self.source.advance(self.start + DAY, revoked={revoked}, erased={erased})
        with self.assertRaises(ValueError):
            self.source.inventory()
        with self.assertRaises(ValueError):
            self.source.advance(self.start)
        self.source.advance(self.start + DAY)
        self.assertEqual(set(self.source.inventory()), {keep})
        self.assertEqual(len(list(self.root.iterdir())), 1)

    def test_rebuild_compares_the_new_store_with_only_the_surviving_inventory(self):
        self.source.capture()
        self.source.advance(self.start + DAY)
        keep = {self.source.capture(), self.source.capture()}
        revoked = self.source.capture()
        self.source.advance(self.start + 30 * DAY, revoked={revoked})
        store = Store()
        result = rebuild.restore(self.source, store, previous="old")
        self.assertEqual(result, {"traces": 2, "spans": 4, "events": 20})
        spans = [s for r in store.resources for s in r["scopeSpans"][0]["spans"]]
        self.assertCountEqual([s["traceId"] for s in spans], list(keep) * 2)
        self.assertCountEqual([r["key"] for r in store.ledger], [("new", "demo", t) for t in keep])
        for row in store.ledger:
            self.assertEqual((row["version"], row["attempt"], row["state"]), (1, 1, "verified"))
            self.assertEqual(row["span_ids"], row["sent_ids"])
            self.assertEqual(len(row["bundle_digest"]), 64)
            self.assertEqual(len(row["payload_sha256"]), 64)

    def test_reused_identity_or_nonempty_store_stops_before_upload(self):
        self.source.capture()
        for name, rows in (("old", []), ("", []), ("new", [{}])):
            with self.subTest(name=name):
                store = Store()
                store.instance = name
                store.resources = rows.copy()
                with self.assertRaises(ValueError):
                    rebuild.restore(self.source, store, previous="old")
                self.assertEqual(store.resources, rows)

    def test_no_credit_for_missing_extra_corrupt_or_switched_readback(self):
        self.source.capture()
        for fault in ("missing", "extra", "duplicate", "empty", "parent", "switched"):
            with self.subTest(fault=fault):
                store = Store()

                def read():
                    if fault == "missing":
                        return []
                    if fault == "extra":
                        return store.resources + [None]
                    if fault == "duplicate":
                        return store.resources * 2
                    spans = store.resources[0]["scopeSpans"][0]["spans"]
                    if fault == "empty":
                        spans.clear()
                    if fault == "parent":
                        spans[1].pop("parentSpanId")
                    if fault == "switched":
                        store.instance = "other"
                    return store.resources

                store.read_all = read
                with self.assertRaises(ValueError):
                    rebuild.restore(self.source, store, previous="old")

    def test_damaged_duplicate_does_not_discredit_the_valid_resource(self):
        from copy import deepcopy

        self.source.capture()

        def read():
            valid, = store.resources
            damaged = deepcopy(valid)
            damaged["scopeSpans"][0]["spans"][1].pop("parentSpanId")
            return [damaged, valid] if position == 1 else [valid, damaged]

        for position in (1, 2):
            with self.subTest(position=position):
                store = Store()
                store.read_all = read
                with self.assertRaises(rebuild.Gap) as caught:
                    rebuild.restore(self.source, store, previous="old")
                self.assertEqual(caught.exception.result["records"], [f"resource {position}"])

    def test_changed_bundle_blocks_the_whole_restore_before_any_upload(self):
        self.source.capture()
        self.source.capture()
        manifests = sorted(self.root.glob("*/bundle/manifest.json"))
        manifests[1].write_bytes(manifests[0].read_bytes())
        store = Store()
        with self.assertRaises(ValueError):
            rebuild.restore(self.source, store, previous="old")
        self.assertEqual(store.resources, [])

    def test_erasure_during_restore_prevents_another_send_or_verified_receipt(self):
        self.source.capture()
        second = self.source.capture()
        store = Store()
        submit = store.submit

        def erase_after_send(data):
            submit(data)
            self.source.advance(self.start, erased={second})

        store.submit = erase_after_send
        with self.assertRaises(ValueError):
            rebuild.restore(self.source, store, previous="old")
        self.assertEqual(len(store.resources), 1)


    def test_bad_bundles_are_identified_before_any_write(self):
        for index in range(3):
            before = set(self.root.iterdir())
            self.source.capture()
            if index != 1:
                folder, = set(self.root.iterdir()) - before
                (folder / "bundle" / "manifest.json").unlink()
        store = Store()
        with self.assertRaisesRegex(ValueError, "bundle 1, bundle 3"):
            rebuild.restore(self.source, store, previous="old")
        self.assertEqual(store.resources, [])


class Command(unittest.TestCase):
    def invoke(self):
        import io
        from unittest.mock import patch

        with patch("sys.stdout", new_callable=io.StringIO) as output, patch("signal.signal"):
            status = rebuild.main(["--jaeger", "private", "--revision", REVISION,
                                   "--platform", "codex_cloud"])
        return status, json.loads(output.getvalue())

    def test_cli_runs_two_isolated_stores_and_reports_only_sanitized_counts(self):
        from unittest.mock import patch
        stores = []

        def host(binary, *, exercise):
            store = Store()
            store.instance = str(len(stores))
            stores.append(store)
            with patch("trace_rebuild.Jaeger", return_value=store):
                return exercise(4318, 16686, "writer", "reader")

        with patch("host.check.run", side_effect=host):
            code, result = self.invoke()
        self.assertEqual(code, 0)
        self.assertEqual(result, {
            "state": "verified", "tested_revision": REVISION, "platform": "codex_cloud",
            "original": {"traces": 5, "spans": 10, "events": 50},
            "rebuilt": {"traces": 1, "spans": 2, "events": 10},
            "removed": {"diagnostic": 1, "telemetry": 1, "revoked": 1, "erased": 1},
        })
        self.assertEqual(len(stores), 2)
        self.assertEqual(stores[1].resources, stores[0].resources[-1:])

    def test_host_error_or_invalid_input_exits_without_paths_or_secrets(self):
        from unittest.mock import patch

        with patch("host.check.run", side_effect=OSError("private")):
            self.assertEqual(self.invoke(), (1, {"state": "failed"}))

    def test_cli_rejects_bad_revision_before_startup(self):
        import io
        from unittest.mock import patch

        with patch("host.check.run") as host, patch("signal.signal"), \
             patch("sys.stdout", new_callable=io.StringIO) as output:
            code = rebuild.main(["--platform", "codex_cloud", "--revision", "private",
                                 "--jaeger", "private"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(output.getvalue()), {"state": "failed"})
        host.assert_not_called()


    def test_incomplete_read_reports_expected_and_observed_counts(self):
        from unittest.mock import patch
        from test_trace_replay import local_host

        store = Store()
        store.read_all = lambda: []
        with patch("host.check.run", side_effect=local_host), patch("trace_rebuild.Jaeger", return_value=store):
            self.assertEqual(self.invoke(), (1, {
                "state": "partial", "observation": "expected 5 traces, read 0 resources",
            }))

    def test_cli_distinguishes_bad_records_from_no_independent_proof(self):
        from unittest.mock import patch
        from test_trace_replay import local_host

        class Reader(Store):
            def read_all(self):
                if unavailable:
                    raise TimeoutError("private")
                self.resources[0] = None
                self.resources[2] = {"scopeSpans": "private"}
                return self.resources

        for unavailable, expected in (
            (False, {"state": "partial", "records": ["resource 1", "resource 3"]}),
            (True, {"state": "unverifiable", "observation": "inventory read timed out"}),
        ):
            with self.subTest(unavailable=unavailable), \
                 patch("host.check.run", side_effect=local_host), \
                 patch("trace_rebuild.Jaeger", return_value=Reader()) as adapter:
                self.assertEqual(self.invoke(), (1, expected))
                self.assertEqual({r["state"] for r in adapter.return_value.ledger}, {expected["state"]})


class Query(unittest.TestCase):
    def test_checks_empty_index_and_searches_with_reader_credentials(self):
        from unittest.mock import patch

        store = rebuild.Jaeger(4318, 16686, "writer", "reader")
        replies = [(200, b'{"services":[]}'), (200, b'{"services":["missing-service-name"]}'),
                   (200, b'{"result":{"resourceSpans":[{},{}]}}')]
        with patch("host.check.request", side_effect=replies) as request:
            self.assertTrue(store.empty())
            self.assertEqual(store.read_all(), [{}, {}])
        for call in request.call_args_list:
            self.assertEqual(call.args[0], 16686)
            self.assertEqual(call.kwargs["auth"], "reader")
            self.assertLessEqual(call.kwargs["timeout"], 2)
        self.assertTrue(request.call_args.args[1].startswith("/api/v3/traces?"))

    def test_missing_or_ambiguous_index_never_proves_emptiness(self):
        from unittest.mock import patch

        store = rebuild.Jaeger(4318, 16686, "writer", "reader")
        for reply in ((401, b'{"services":[]}'), (200, b'{}'),
                      (200, b'{"services":["other"],"services":[]}')):
            with self.subTest(reply=reply), patch("host.check.request", return_value=reply):
                with self.assertRaises(ValueError):
                    store.empty()

    def test_empty_recovery_and_delayed_search_are_distinct(self):
        from unittest.mock import patch

        store = rebuild.Jaeger(4318, 16686, "writer", "reader")
        empty = (200, b'{"services":[]}')
        with patch("host.check.request", return_value=empty):
            self.assertEqual(store.read_all(), [])
        store.ledger.append({"state": "unverifiable"})
        responses = [empty, (200, b'{"services":["missing-service-name"]}'),
                     (200, b'{"result":{"resourceSpans":[{}]}}')]
        with patch("host.check.request", side_effect=responses):
            self.assertEqual(store.read_all(), [{}])

    def test_late_wakeup_preserves_the_last_completed_search(self):
        from unittest.mock import patch

        store = rebuild.Jaeger(4318, 16686, "writer", "reader")
        store.ledger.append({"state": "unverifiable"})
        now = 0

        def oversleep(seconds):
            nonlocal now
            now = 5.01

        with patch("trace_replay.monotonic", lambda: now), \
             patch("trace_replay.sleep", oversleep), \
             patch("host.check.request", return_value=(200, b'{"services":[]}')) as request:
            self.assertEqual(store.read_all(), [])
            request.assert_called_once()

    def test_search_cannot_claim_a_late_result(self):
        from unittest.mock import patch

        store = rebuild.Jaeger(4318, 16686, "writer", "reader")
        with patch("trace_replay.monotonic", side_effect=[0, 4, 6]), \
             patch("host.check.request", return_value=(200, b'{"services":[]}')) as request:
            with self.assertRaises(TimeoutError):
                store.read_all()
            self.assertEqual(request.call_args.kwargs["timeout"], 1)

    def test_unreadable_initial_index_and_unexpected_service_are_distinct(self):
        from unittest.mock import patch

        root = self.enterContext(tempfile.TemporaryDirectory())
        source = rebuild.Retention(root, "codex_cloud", REVISION, time.time_ns())
        empty = (200, b'{"services":[]}')
        for replies, state in (([(403, b"")], "unverifiable"),
                               ([empty, (200, b'{"services":["unknown"]}')], "partial")):
            store = rebuild.Jaeger(4318, 16686, "writer", "reader")
            with self.subTest(state=state), patch("host.check.request", side_effect=replies):
                with self.assertRaises(rebuild.Gap) as gap:
                    rebuild.restore(source, store, previous="old")
                self.assertEqual(gap.exception.result["state"], state)

    def test_ambiguous_result_cannot_hide_an_excluded_resource(self):
        from unittest.mock import patch

        store = rebuild.Jaeger(4318, 16686, "writer", "reader")
        replies = [(200, b'{"services":["missing-service-name"]}'),
                   (200, b'{"result":{"resourceSpans":[{}],"resource_spans":[{}]}}')]
        with patch("host.check.request", side_effect=replies), self.assertRaises(ValueError):
            store.read_all()

    def test_late_decoding_cannot_prove_an_empty_inventory(self):
        from unittest.mock import patch

        store = rebuild.Jaeger(4318, 16686, "writer", "reader")
        with patch("trace_replay.monotonic", side_effect=[0, 1, 2, 6]), \
             patch("host.check.request", return_value=(200, b'{"services":[]}')):
            with self.assertRaises(TimeoutError):
                store.read_all()
