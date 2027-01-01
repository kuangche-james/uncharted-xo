"""Public D47 capture, on-disk OTLP and offline verification (#271)."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import trace_bundle as bundle


REVISION = "c" * 40


def digests(path, names):
    return b"".join(
        hashlib.sha256((path / name).read_bytes()).hexdigest().encode() + b"  " + name.encode() + b"\n"
        for name in sorted(names)
    )


class DisconnectedReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "bundle"

    def read(self, name):
        return json.loads((self.path / name).read_bytes())

    def test_capture_preserves_two_spans_and_both_source_endpoints(self):
        bundle.capture(self.path, platform="codex_cloud", revision=REVISION)
        [line] = (self.path / "traces.otlp.jsonl").read_bytes().splitlines()
        [resource] = json.loads(line)["resourceSpans"]
        [scope] = resource["scopeSpans"]
        root, child = scope["spans"]
        self.assertEqual([root["name"], child["name"]], ["review", "follow_up"])
        self.assertNotIn("parentSpanId", root)
        self.assertEqual(child["parentSpanId"], root["spanId"])
        self.assertNotEqual(child["spanId"], root["spanId"])
        self.assertEqual(root["traceId"], child["traceId"])
        self.assertRegex(root["traceId"], "^[0-9a-f]{32}$")
        replay = self.read("replay.json")
        self.assertEqual((replay["trace_count"], replay["span_count"]), (1, 2))
        for span, entry in zip((root, child), replay["spans"], strict=True):
            self.assertRegex(span["spanId"], "^[0-9a-f]{16}$")
            self.assertEqual(entry["trace_id"], span["traceId"])
            self.assertEqual(entry["span_id"], span["spanId"])
            self.assertEqual(entry["parent_span_id"], span.get("parentSpanId"))
            self.assertEqual(entry["start_ns"], span["startTimeUnixNano"])
            self.assertEqual(entry["end_ns"], span["endTimeUnixNano"])
            self.assertLess(int(entry["start_ns"]), int(entry["end_ns"]))

    def test_each_platform_has_dated_synthetic_evidence_without_inferred_usage(self):
        for platform in ("codex_cloud", "claude_code_cloud", "antigravity_remote_agent"):
            with self.subTest(platform=platform):
                path = self.path.parent / platform
                bundle.capture(path, platform=platform, revision=REVISION)
                manifest = json.loads((path / "manifest.json").read_bytes())
                self.assertEqual(manifest["schema_version"], 1)
                self.assertEqual(manifest["tested_revision"], REVISION)
                self.assertEqual(manifest["observation_kind"], "synthetic")
                self.assertEqual(manifest["platform"], platform)
                self.assertRegex(manifest["captured_at"], r"^\d{4}-\d\d-\d\dT.*\.\d{9}Z$")
                identity = json.loads((path / "identity.json").read_bytes())
                self.assertEqual(identity["environment"], platform)
                self.assertEqual(identity["role"], "reviewer")
                self.assertEqual(identity["assurance"], "declared")
                coverage = json.loads((path / "coverage.json").read_bytes())
                self.assertEqual(coverage["native"], "unknown")
                for field in ("model", "input_tokens", "output_tokens", "cost_usd", "model_duration_ns"):
                    self.assertIsNone(coverage[field])
                payload = json.loads((path / "traces.otlp.jsonl").read_bytes())
                attrs = payload["resourceSpans"][0]["resource"]["attributes"]
                values = {a["key"]: a["value"]["stringValue"] for a in attrs}
                self.assertEqual(values["uncharted_xo.observation_kind"], "synthetic")
                self.assertEqual(values["uncharted_xo.platform"], platform)

    def test_reconstruct_finding_history_from_otlp_alone(self):
        bundle.capture(self.path, platform="codex_cloud", revision=REVISION)
        rows = [json.loads(line) for line in (self.path / "events.jsonl").read_bytes().splitlines()]
        names = [
            "finding", "reply", "verification_requested", "push", "stale", "cancelled",
            "verification_requested", "provider_unavailable", "retry", "verified",
        ]
        self.assertEqual([r["event_type"] for r in rows], names)
        self.assertEqual(len({r["event_id"] for r in rows}), len(names))
        self.assertEqual([r["previous_event_id"] for r in rows[1:]], [r["event_id"] for r in rows[:-1]])
        first, reply, old, push, stale, stop, new, outage, retry, done = rows
        self.assertEqual(first["finding_id"], first["event_id"])
        self.assertEqual({r["finding_id"] for r in rows}, {first["finding_id"]})
        self.assertEqual(reply["head_sha"], first["head_sha"])
        self.assertNotEqual(new["head_sha"], old["head_sha"])
        self.assertEqual(push["new_head_sha"], new["head_sha"])
        self.assertEqual(stale["invalidates"], first["event_id"])
        self.assertEqual(stop["attempt_id"], old["attempt_id"])
        self.assertEqual(stop["reason"], "superseded")
        self.assertEqual(outage["attempt_id"], new["attempt_id"])
        self.assertEqual(retry["retry_of"], outage["attempt_id"])
        self.assertNotEqual(retry["attempt_id"], outage["attempt_id"])
        self.assertEqual(done["attempt_id"], retry["attempt_id"])
        self.assertEqual(done["request_id"], new["event_id"])
        self.assertEqual(done["outcome"], "completed")
        resource = self.read("traces.otlp.jsonl")["resourceSpans"][0]
        seen = []
        for span in resource["scopeSpans"][0]["spans"]:
            for event in span["events"]:
                attrs = {a["key"]: a["value"]["stringValue"] for a in event["attributes"]}
                row = rows[len(seen)]
                self.assertEqual(event["name"], row["event_type"])
                self.assertEqual(event["timeUnixNano"], row["time_ns"])
                self.assertLessEqual(int(span["startTimeUnixNano"]), int(row["time_ns"]))
                self.assertLessEqual(int(row["time_ns"]), int(span["endTimeUnixNano"]))
                self.assertEqual((span["traceId"], span["spanId"]), (row["trace_id"], row["span_id"]))
                for key in ("repository", "pr", "head_sha", "reviewer", "assignment_id",
                            "attempt_id", "policy_version", "finding_id", "event_id"):
                    self.assertEqual(attrs["uncharted_xo." + key], str(row[key]))
                seen.append(event["name"])
        self.assertEqual(seen, names)

    def test_outage_and_quota_stop_leave_the_new_request_unresolved(self):
        for scenario, reason in (("outage", "provider_outage"), ("quota", "quota_exhausted")):
            with self.subTest(scenario=scenario):
                path = self.path.parent / scenario
                bundle.capture(path, platform="claude_code_cloud", revision=REVISION, scenario=scenario)
                rows = list(map(json.loads, (path / "events.jsonl").read_bytes().splitlines()))
                request = [r for r in rows if r["event_type"] == "verification_requested"][-1]
                self.assertEqual(rows[-1]["request_id"], request["event_id"])
                self.assertEqual(rows[-1]["reason"], reason)
                self.assertNotIn("verified", [r["event_type"] for r in rows])
                manifest = json.loads((path / "manifest.json").read_bytes())
                self.assertEqual(manifest["unresolved_requests"], [request["event_id"]])
                self.assertEqual(manifest["event_count"], len(rows))

    def test_portable_bundle_checks_every_file_and_returns_a_stable_receipt(self):
        bundle.capture(self.path, platform="antigravity_remote_agent", revision=REVISION)
        moved = self.path.rename(self.path.with_name("moved"))
        names = {"manifest.json", "events.jsonl", "identity.json", "coverage.json",
                 "traces.otlp.jsonl", "replay.json"}
        self.assertEqual({p.name for p in moved.iterdir()}, names | {"checksums.sha256"})
        checksums = (moved / "checksums.sha256").read_bytes()
        self.assertEqual(checksums, digests(moved, names))
        receipt = bundle.verify(moved)
        self.assertEqual(receipt["checksums_sha256"], hashlib.sha256(checksums).hexdigest())
        self.assertEqual(receipt["tested_revision"], REVISION)
        self.assertEqual(receipt["platform"], "antigravity_remote_agent")
        self.assertEqual(receipt["event_count"], 10)
        self.assertEqual(receipt["span_count"], 2)
        self.assertEqual(receipt, bundle.verify(moved))
        for name in names | {"checksums.sha256"}:
            with self.subTest(name=name):
                file = moved / name
                saved = file.read_bytes()
                file.write_bytes(saved + b" ")
                with self.assertRaises(ValueError):
                    bundle.verify(moved)
                file.write_bytes(saved)

    def test_a_fresh_checksum_cannot_authorize_extra_content_or_changed_history(self):
        bundle.capture(self.path, platform="codex_cloud", revision=REVISION)
        marker = "synthetic-secret-do-not-retain"
        names = {f.name for f in self.path.iterdir()} - {"checksums.sha256"}
        batch = self.read("traces.otlp.jsonl")
        scope = batch["resourceSpans"][0]["scopeSpans"][0]
        root, child = scope["spans"]
        child["events"][0]["attributes"].append({"key": "prompt", "value": {"stringValue": marker}})
        replay = self.read("replay.json")
        replay["spans"][1]["parent_span_id"] = None
        events = (self.path / "events.jsonl").read_bytes().splitlines(keepends=True)
        for name, data in (
            ("traces.otlp.jsonl", json.dumps(batch).encode() + b"\n"),
            ("replay.json", json.dumps(replay).encode() + b"\n"),
            ("events.jsonl", b"".join(events[:-1] + [events[0]])),
            ("coverage.json", b'{"native": "unknown", "native": "verified"}\n'),
        ):
            with self.subTest(name=name):
                target = self.path / name
                saved = target.read_bytes()
                target.write_bytes(data)
                (self.path / "checksums.sha256").write_bytes(digests(self.path, names))
                with self.assertRaises(ValueError) as error:
                    bundle.verify(self.path)
                self.assertNotIn(marker, str(error.exception))
                target.write_bytes(saved)

    def test_capture_rejects_unapproved_inputs_before_creating_any_files(self):
        valid = dict(platform="codex_cloud", revision=REVISION)
        for changes in ({"platform": "private"}, {"revision": "0" * 40},
                        {"revision": "secret"}, {"scenario": "unapproved"}):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    bundle.capture(self.path, **(valid | changes))
                self.assertFalse(self.path.exists())

    def test_age_uses_original_capture_including_the_expiry_boundary(self):
        bundle.capture(self.path, platform="codex_cloud", revision=REVISION)
        ns = int(self.read("manifest.json")["captured_ns"])
        expiry = ns + 30 * 86400 * 1_000_000_000
        self.assertEqual(bundle.verify(self.path, now_ns=ns),
                         bundle.verify(self.path, now_ns=expiry - 1))
        for clock in (ns - 1, expiry, expiry + 1):
            with self.assertRaises(ValueError):
                bundle.verify(self.path, now_ns=clock)

    def test_only_a_complete_set_of_bounded_regular_files_is_read(self):
        bundle.capture(self.path, platform="codex_cloud", revision=REVISION)
        path = self.path / "events.jsonl"
        saved = path.rename(self.path.parent / "copy")
        with self.assertRaises(ValueError):
            bundle.verify(self.path)
        path.symlink_to(saved)
        with self.assertRaises(ValueError):
            bundle.verify(self.path)
        path.unlink()
        path.write_bytes(b"x" * 1_048_577)
        with self.assertRaisesRegex(ValueError, "size"):
            bundle.verify(self.path)
        saved.replace(path)
        (self.path / "unexpected").touch()
        with self.assertRaises(ValueError):
            bundle.verify(self.path)

    def test_failed_sync_leaves_no_partial_export_and_retry_cannot_replace_it(self):
        args = dict(platform="codex_cloud", revision=REVISION)
        with patch.object(os, "fsync", side_effect=OSError("disk error")):
            with self.assertRaises(OSError):
                bundle.capture(self.path, **args)
        self.assertEqual(list(self.path.parent.iterdir()), [])
        bundle.capture(self.path, **args)
        original = bundle.verify(self.path)
        with self.assertRaises(FileExistsError):
            bundle.capture(self.path, **args)
        self.assertEqual(bundle.verify(self.path), original)

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", bundle.__file__, *args],
            capture_output=True, text=True, timeout=10, check=False,
        )

    def test_cli_produces_the_same_sanitized_receipt_on_recheck(self):
        result = self.cli("capture", "--platform", "codex_cloud", "--scenario", "quota",
                          "--revision", REVISION, "--output", self.path)
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt["scenario"], "quota")
        self.assertEqual(receipt["tested_revision"], REVISION)
        self.assertEqual(receipt["span_count"], 2)
        checked = self.cli("check", self.path)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertEqual(checked.stdout, result.stdout)

    def test_cli_does_not_echo_untrusted_inputs_or_publish_a_failed_receipt(self):
        secret = "synthetic-secret-do-not-retain"
        bad = self.cli("capture", "--platform", secret, "--revision", REVISION,
                       "--output", self.path)
        bundle.capture(self.path, platform="codex_cloud", revision=REVISION)
        (self.path / "events.jsonl").write_text(secret)
        for result in (bad, self.cli("check", self.path), self.cli("check", self.path / secret)):
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertNotIn(secret, result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertTrue(result.stderr.strip())

    def test_otlp_without_the_sidecars_still_identifies_synthetic_work_and_outcome(self):
        bundle.capture(self.path, platform="codex_cloud", revision=REVISION)
        resource = self.read("traces.otlp.jsonl")["resourceSpans"][0]
        attrs = {a["key"]: a["value"]["stringValue"] for a in resource["resource"]["attributes"]}
        manifest = self.read("manifest.json")
        self.assertEqual(attrs["uncharted_xo.issue"], "271")
        self.assertEqual(attrs["uncharted_xo.execution_id"], self.read("identity.json")["execution_id"])
        self.assertEqual(attrs["uncharted_xo.tested_revision"], REVISION)
        self.assertEqual(attrs["uncharted_xo.scenario"], "completed")
        start, end = resource["scopeSpans"][0]["spans"]
        self.assertEqual(int(start["endTimeUnixNano"]) - int(start["startTimeUnixNano"]), 20_000_001)
        self.assertEqual(int(end["endTimeUnixNano"]), int(manifest["captured_ns"]) - 1)
        events = [event for span in (start, end) for event in span["events"]]
        rows = list(map(json.loads, (self.path / "events.jsonl").read_bytes().splitlines()))
        for event, row in zip(events, rows, strict=True):
            attrs = {a["key"]: a["value"]["stringValue"] for a in event["attributes"]}
            for key, value in row.items():
                if value is not None:
                    self.assertEqual(attrs["uncharted_xo." + key], str(value))
        self.assertEqual(rows[-1]["tests"], "passed")
