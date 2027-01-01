"""Tests for tools/evidence/trace_capabilities.py (#270)."""

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

import trace_capabilities as tc


def _valid_record(platform: str = "antigravity_remote_agent") -> dict:
    """A minimal valid runtime-probed record matching the version 1 schema."""
    return {
        "schema_version": 1,
        "record_type": "trace_capability_inventory",
        "platform": platform,
        "captured_at": "2026-12-31T03:00:00.123456Z",
        "tested_revision": "a" * 40,
        "working_tree_clean": True,
        "backend_required": False,
        "runtime": {
            "os": "Linux",
            "machine": "x86_64",
            "python_version": "3.12.16",
            "docker_cli_present": True,
            "docker_daemon_reachable": True,
            "docker_compose_present": True,
        },
        "signals": {
            "otel_env_present": {name: False for name in tc.ALLOWED_OTEL_ENV_VARS},
            "platform_env_present": {
                name: (name == "ANTIGRAVITY_APP_DATA_DIR")
                for name in tc.ALLOWED_PLATFORM_ENV_MARKERS
            },
            "tools_present": {
                name: (name in ("python3", "git", "uv", "docker"))
                for name in tc.ALLOWED_TOOLS
            },
            "python_packages": {
                name: ("1.45.2" if name == "opentelemetry-api" else None)
                for name in tc.ALLOWED_PYTHON_PACKAGES
            },
        },
        "observations": {
            "native": {
                "observation_kind": "native",
                "status": "unknown",
                "assurance": "unknown",
                "evidence_method": None,
                "backend_independent": True,
                "duration_inferred_from_wall_clock": False,
                "upstream_reference": "https://github.com/kuangche-james/uncharted-xo/issues/206",
                "fields": {
                    name: {"available": None, "assurance": "unknown"}
                    for name in tc.NATIVE_FIELDS
                },
            },
            "instrumented": {
                "observation_kind": "instrumented",
                "status": "supported",
                "assurance": "verified",
                "evidence_method": "runtime_probe",
                "backend_independent": True,
                "monotonic_clock_ok": True,
                "local_otlp_json_roundtrip_ok": True,
                "atomic_write_ok": True,
                "probe_duration_ms": 1.25,
            },
            "synthetic": {
                "observation_kind": "synthetic",
                "status": "supported",
                "assurance": "verified",
                "evidence_method": "runtime_probe",
                "backend_independent": True,
                "distinct_from_native_and_instrumented": True,
                "root_and_child_linkage_ok": True,
                "timestamp_precision_ns_ok": True,
                "allowlist_only_ok": True,
                "probe_duration_ms": 0.75,
            },
        },
        "fallback": {
            "level_1_standard_evidence": {
                "status": "supported",
                "assurance": "verified",
                "evidence_method": "runtime_probe",
                "review_attempts_import_ok": True,
                "first_capture_import_ok": True,
                "git_revision_ok": True,
            },
            "strategy": "standard_evidence_and_repo_instrumentation",
        },
        "gaps": ["native_provider_spans_unobserved", "otel_collector_not_installed"],
        "limitations": [
            "no_live_collector_or_backend_tested",
            "unobserved_native_fields_left_unknown",
        ],
    }


class ValidateRecordTests(unittest.TestCase):
    def assert_rejected_without_leak(self, record: object, secret: str) -> None:
        with self.assertRaises(tc.InvalidRecord) as ctx:
            tc.validate_record(record)
        self.assertNotIn(secret, str(ctx.exception))

    def test_accepts_valid_record_and_returns_copy_safe_dict(self) -> None:
        record = _valid_record()
        result = tc.validate_record(record)
        self.assertEqual(result, record)
        self.assertIsNot(result, record)

    def test_rejects_non_dict_and_missing_or_extra_top_level_keys(self) -> None:
        for bad in (None, [], "string", 42, True):
            with self.subTest(bad=bad), self.assertRaises(tc.InvalidRecord):
                tc.validate_record(bad)

        missing = _valid_record()
        del missing["fallback"]
        with self.assertRaisesRegex(tc.InvalidRecord, "fallback"):
            tc.validate_record(missing)

        extra = _valid_record()
        extra["SECRET_EXTRA_KEY"] = "SECRET_VALUE"
        self.assert_rejected_without_leak(extra, "SECRET_EXTRA_KEY")
        self.assert_rejected_without_leak(extra, "SECRET_VALUE")

    def test_rejects_bad_schema_version_type_platform_time_and_revision(self) -> None:
        for field, bad_value in (
            ("schema_version", True),
            ("schema_version", 2),
            ("record_type", "SECRET_TYPE"),
            ("platform", "SECRET_PLATFORM"),
            ("captured_at", "2026-02-30T00:00:00Z"),
            ("captured_at", "2026-12-31T03:00:00+00:00"),
            ("captured_at", "SECRET_TIME"),
            ("tested_revision", "ABC123"),
            ("tested_revision", "a" * 39),
            ("working_tree_clean", "yes"),
            ("backend_required", True),
        ):
            with self.subTest(field=field, bad_value=bad_value):
                record = _valid_record()
                record[field] = bad_value
                self.assert_rejected_without_leak(record, str(bad_value))

        no_rev = _valid_record()
        no_rev["tested_revision"] = None
        no_rev["working_tree_clean"] = True
        with self.assertRaisesRegex(tc.InvalidRecord, "working_tree_clean"):
            tc.validate_record(no_rev)

        no_rev["working_tree_clean"] = None
        with self.assertRaisesRegex(tc.InvalidRecord, "git_revision_ok"):
            tc.validate_record(no_rev)

        no_rev["fallback"]["level_1_standard_evidence"]["git_revision_ok"] = False
        self.assertIsNone(tc.validate_record(no_rev)["tested_revision"])

        has_rev_flag_false = _valid_record()
        has_rev_flag_false["fallback"]["level_1_standard_evidence"][
            "git_revision_ok"
        ] = False
        with self.assertRaisesRegex(tc.InvalidRecord, "git_revision_ok"):
            tc.validate_record(has_rev_flag_false)

    def test_rejects_unsafe_runtime_and_docker_inconsistency(self) -> None:
        bad_os = _valid_record()
        bad_os["runtime"]["os"] = "/secret/path"
        self.assert_rejected_without_leak(bad_os, "/secret/path")

        bad_docker = _valid_record()
        bad_docker["runtime"]["docker_cli_present"] = False
        bad_docker["runtime"]["docker_daemon_reachable"] = True
        with self.assertRaisesRegex(tc.InvalidRecord, "docker_daemon_reachable"):
            tc.validate_record(bad_docker)

        bad_compose = _valid_record()
        bad_compose["runtime"]["docker_cli_present"] = False
        bad_compose["runtime"]["docker_daemon_reachable"] = False
        bad_compose["runtime"]["docker_compose_present"] = True
        with self.assertRaisesRegex(tc.InvalidRecord, "docker_compose_present"):
            tc.validate_record(bad_compose)

    def test_rejects_signal_values_instead_of_booleans_and_bad_versions(self) -> None:
        leak = _valid_record()
        leak["signals"]["otel_env_present"]["OTEL_EXPORTER_OTLP_HEADERS"] = (
            "Bearer SECRET_TOKEN"
        )
        self.assert_rejected_without_leak(leak, "SECRET_TOKEN")

        extra_tool = _valid_record()
        extra_tool["signals"]["tools_present"]["SECRET_TOOL"] = True
        self.assert_rejected_without_leak(extra_tool, "SECRET_TOOL")

        bad_ver = _valid_record()
        bad_ver["signals"]["python_packages"]["opentelemetry-api"] = "/home/secret"
        self.assert_rejected_without_leak(bad_ver, "/home/secret")

    def test_enforces_native_provenance_and_separation(self) -> None:
        inferred = _valid_record()
        inferred["observations"]["native"]["duration_inferred_from_wall_clock"] = True
        with self.assertRaisesRegex(
            tc.InvalidRecord, "duration_inferred_from_wall_clock"
        ):
            tc.validate_record(inferred)

        bad_kind = _valid_record()
        bad_kind["observations"]["native"]["observation_kind"] = "synthetic"
        with self.assertRaisesRegex(tc.InvalidRecord, "observation_kind"):
            tc.validate_record(bad_kind)

        false_verified = _valid_record()
        false_verified["observations"]["native"]["fields"]["model"] = {
            "available": True,
            "assurance": "verified",
        }
        with self.assertRaisesRegex(tc.InvalidRecord, "native.fields.model"):
            tc.validate_record(false_verified)

        unknown_available = _valid_record()
        unknown_available["observations"]["native"]["fields"]["trace_id"] = {
            "available": False,
            "assurance": "unknown",
        }
        with self.assertRaisesRegex(tc.InvalidRecord, "native.fields.trace_id"):
            tc.validate_record(unknown_available)

        null_verified = _valid_record()
        null_verified["observations"]["native"]["status"] = "supported"
        null_verified["observations"]["native"]["assurance"] = "verified"
        null_verified["observations"]["native"]["evidence_method"] = "runtime_probe"
        null_verified["observations"]["native"]["fields"]["trace_id"] = {
            "available": None,
            "assurance": "verified",
        }
        with self.assertRaisesRegex(tc.InvalidRecord, "native.fields.trace_id"):
            tc.validate_record(null_verified)

        declared_wrong_method = _valid_record()
        declared_wrong_method["observations"]["native"]["assurance"] = "declared"
        declared_wrong_method["observations"]["native"]["evidence_method"] = (
            "runtime_probe"
        )
        with self.assertRaisesRegex(tc.InvalidRecord, "native.evidence_method"):
            tc.validate_record(declared_wrong_method)

        bad_upstream = _valid_record()
        bad_upstream["observations"]["native"]["upstream_reference"] = (
            "https://evil.example/SECRET_PATH"
        )
        self.assert_rejected_without_leak(bad_upstream, "SECRET_PATH")

        declared_ok = _valid_record()
        declared_ok["observations"]["native"]["status"] = "unknown"
        declared_ok["observations"]["native"]["assurance"] = "declared"
        declared_ok["observations"]["native"]["evidence_method"] = "upstream_source"
        declared_ok["observations"]["native"]["fields"]["trace_id"] = {
            "available": True,
            "assurance": "declared",
        }
        tc.validate_record(declared_ok)

        disputed_no_method = _valid_record()
        disputed_no_method["observations"]["native"]["assurance"] = "disputed"
        disputed_no_method["observations"]["native"]["evidence_method"] = None
        with self.assertRaisesRegex(tc.InvalidRecord, "native.evidence_method"):
            tc.validate_record(disputed_no_method)

        verified_unknown = _valid_record()
        verified_unknown["observations"]["instrumented"]["status"] = "unknown"
        with self.assertRaisesRegex(tc.InvalidRecord, "instrumented.status"):
            tc.validate_record(verified_unknown)

        unknown_supported = _valid_record()
        unknown_supported["observations"]["synthetic"]["assurance"] = "unknown"
        unknown_supported["observations"]["synthetic"]["evidence_method"] = None
        with self.assertRaisesRegex(tc.InvalidRecord, "synthetic.status"):
            tc.validate_record(unknown_supported)

        declared_parent_verified_field = _valid_record()
        declared_parent_verified_field["observations"]["native"]["status"] = "unknown"
        declared_parent_verified_field["observations"]["native"]["assurance"] = "declared"
        declared_parent_verified_field["observations"]["native"]["evidence_method"] = (
            "upstream_source"
        )
        declared_parent_verified_field["observations"]["native"]["fields"]["trace_id"] = {
            "available": True,
            "assurance": "verified",
        }
        with self.assertRaisesRegex(tc.InvalidRecord, "native.fields.trace_id"):
            tc.validate_record(declared_parent_verified_field)

        disputed_parent_verified_field = _valid_record()
        disputed_parent_verified_field["observations"]["native"]["status"] = "unknown"
        disputed_parent_verified_field["observations"]["native"]["assurance"] = "disputed"
        disputed_parent_verified_field["observations"]["native"]["evidence_method"] = (
            "upstream_source"
        )
        disputed_parent_verified_field["observations"]["native"]["fields"]["trace_id"] = {
            "available": True,
            "assurance": "verified",
        }
        with self.assertRaisesRegex(tc.InvalidRecord, "native.fields.trace_id"):
            tc.validate_record(disputed_parent_verified_field)

        unsupported_parent_available_field = _valid_record()
        unsupported_parent_available_field["observations"]["native"]["status"] = (
            "unsupported"
        )
        unsupported_parent_available_field["observations"]["native"]["assurance"] = (
            "verified"
        )
        unsupported_parent_available_field["observations"]["native"]["evidence_method"] = (
            "runtime_probe"
        )
        unsupported_parent_available_field["observations"]["native"]["fields"][
            "trace_id"
        ] = {
            "available": True,
            "assurance": "verified",
        }
        with self.assertRaisesRegex(tc.InvalidRecord, "native.fields.trace_id"):
            tc.validate_record(unsupported_parent_available_field)

        runtime_verified_field = _valid_record()
        runtime_verified_field["observations"]["native"]["status"] = "supported"
        runtime_verified_field["observations"]["native"]["assurance"] = "verified"
        runtime_verified_field["observations"]["native"]["evidence_method"] = (
            "runtime_probe"
        )
        runtime_verified_field["observations"]["native"]["fields"]["trace_id"] = {
            "available": True,
            "assurance": "verified",
        }
        tc.validate_record(runtime_verified_field)

        declared_field_no_parent_method = _valid_record()
        declared_field_no_parent_method["observations"]["native"]["fields"][
            "trace_id"
        ] = {"available": True, "assurance": "declared"}
        with self.assertRaisesRegex(tc.InvalidRecord, "native.fields.trace_id"):
            tc.validate_record(declared_field_no_parent_method)

        disputed_field_no_parent_method = _valid_record()
        disputed_field_no_parent_method["observations"]["native"]["fields"][
            "trace_id"
        ] = {"available": None, "assurance": "disputed"}
        with self.assertRaisesRegex(tc.InvalidRecord, "native.fields.trace_id"):
            tc.validate_record(disputed_field_no_parent_method)

        supported_no_available = _valid_record()
        supported_no_available["observations"]["native"]["status"] = "supported"
        supported_no_available["observations"]["native"]["assurance"] = "verified"
        supported_no_available["observations"]["native"]["evidence_method"] = (
            "runtime_probe"
        )
        with self.assertRaisesRegex(
            tc.InvalidRecord, "at least one verified available field"
        ):
            tc.validate_record(supported_no_available)

        declared_no_upstream_ref = _valid_record()
        declared_no_upstream_ref["observations"]["native"]["status"] = "unknown"
        declared_no_upstream_ref["observations"]["native"]["assurance"] = "declared"
        declared_no_upstream_ref["observations"]["native"]["evidence_method"] = (
            "upstream_source"
        )
        declared_no_upstream_ref["observations"]["native"]["upstream_reference"] = None
        with self.assertRaisesRegex(tc.InvalidRecord, "upstream_reference"):
            tc.validate_record(declared_no_upstream_ref)

        supported_only_declared = _valid_record()
        supported_only_declared["observations"]["native"]["status"] = "supported"
        supported_only_declared["observations"]["native"]["assurance"] = "verified"
        supported_only_declared["observations"]["native"]["evidence_method"] = (
            "runtime_probe"
        )
        supported_only_declared["observations"]["native"]["fields"]["trace_id"] = {
            "available": True,
            "assurance": "declared",
        }
        with self.assertRaisesRegex(
            tc.InvalidRecord, "at least one verified available field"
        ):
            tc.validate_record(supported_only_declared)

        disputed_no_upstream_ref = _valid_record()
        disputed_no_upstream_ref["observations"]["native"]["status"] = "unknown"
        disputed_no_upstream_ref["observations"]["native"]["assurance"] = "disputed"
        disputed_no_upstream_ref["observations"]["native"]["evidence_method"] = (
            "upstream_source"
        )
        disputed_no_upstream_ref["observations"]["native"]["upstream_reference"] = None
        with self.assertRaisesRegex(tc.InvalidRecord, "upstream_reference"):
            tc.validate_record(disputed_no_upstream_ref)

    def test_enforces_instrumented_synthetic_and_fallback_invariants(self) -> None:
        for bad_dur in (
            True,
            -1.0,
            float("nan"),
            float("inf"),
            float("-inf"),
            2**53,
            10**400,
        ):
            with self.subTest(bad_dur=bad_dur):
                rec = _valid_record()
                rec["observations"]["instrumented"]["probe_duration_ms"] = bad_dur
                with self.assertRaisesRegex(tc.InvalidRecord, "probe_duration_ms"):
                    tc.validate_record(rec)
                syn_rec = _valid_record()
                syn_rec["observations"]["synthetic"]["probe_duration_ms"] = bad_dur
                with self.assertRaisesRegex(tc.InvalidRecord, "probe_duration_ms"):
                    tc.validate_record(syn_rec)

        bad_inst = _valid_record()
        bad_inst["observations"]["instrumented"]["atomic_write_ok"] = False
        with self.assertRaisesRegex(tc.InvalidRecord, "instrumented"):
            tc.validate_record(bad_inst)

        bad_syn = _valid_record()
        bad_syn["observations"]["synthetic"]["distinct_from_native_and_instrumented"] = False
        with self.assertRaisesRegex(tc.InvalidRecord, "synthetic"):
            tc.validate_record(bad_syn)

        bad_syn_flag = _valid_record()
        bad_syn_flag["observations"]["synthetic"]["root_and_child_linkage_ok"] = False
        with self.assertRaisesRegex(tc.InvalidRecord, "synthetic"):
            tc.validate_record(bad_syn_flag)

        bad_fallback = _valid_record()
        bad_fallback["fallback"]["level_1_standard_evidence"]["first_capture_import_ok"] = False
        with self.assertRaisesRegex(tc.InvalidRecord, "level_1_standard_evidence"):
            tc.validate_record(bad_fallback)

        bad_strategy = _valid_record()
        bad_strategy["fallback"]["strategy"] = "SECRET_STRATEGY"
        self.assert_rejected_without_leak(bad_strategy, "SECRET_STRATEGY")

        strategy_cases = (
            ("supported", "supported", "standard_evidence_and_repo_instrumentation"),
            ("supported", "unsupported", "standard_evidence_only"),
            ("unsupported", "supported", "repo_instrumentation_only"),
            ("unsupported", "unsupported", "none_available"),
        )
        all_strategies = tuple(expected for _, _, expected in strategy_cases)
        for level1_status, inst_status, expected in strategy_cases:
            with self.subTest(level1=level1_status, inst=inst_status):
                rec = _valid_record()
                rec["fallback"]["level_1_standard_evidence"]["status"] = level1_status
                if level1_status != "supported":
                    rec["fallback"]["level_1_standard_evidence"][
                        "review_attempts_import_ok"
                    ] = False
                rec["observations"]["instrumented"]["status"] = inst_status
                if inst_status != "supported":
                    rec["observations"]["instrumented"]["atomic_write_ok"] = False
                rec["fallback"]["strategy"] = expected
                tc.validate_record(rec)
                for wrong in all_strategies:
                    if wrong == expected:
                        continue
                    bad = copy.deepcopy(rec)
                    bad["fallback"]["strategy"] = wrong
                    with self.assertRaisesRegex(tc.InvalidRecord, "fallback.strategy"):
                        tc.validate_record(bad)

    def test_rejects_duplicate_or_free_text_gaps_and_limitations(self) -> None:
        for field in ("gaps", "limitations"):
            with self.subTest(field=field, kind="free_text"):
                rec = _valid_record()
                rec[field] = ["Bearer SECRET_GAP"]
                self.assert_rejected_without_leak(rec, "SECRET_GAP")

            with self.subTest(field=field, kind="duplicate"):
                rec = _valid_record()
                rec[field] = ["missing_item", "missing_item"]
                with self.assertRaisesRegex(tc.InvalidRecord, field):
                    tc.validate_record(rec)

            with self.subTest(field=field, kind="not_list"):
                rec = copy.deepcopy(_valid_record())
                rec[field] = "missing_item"
                with self.assertRaisesRegex(tc.InvalidRecord, field):
                    tc.validate_record(rec)


class ProbeEnvironmentTests(unittest.TestCase):
    def _init_repo(self, root: Path) -> str:
        clean_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        cfg = (
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
        )
        subprocess.run(
            ["git", "init", "-q", "-b", "main"], cwd=root, env=clean_env, check=True
        )
        (root / "tracked.txt").write_text("ok\n", encoding="utf-8")
        subprocess.run(["git", "add", "tracked.txt"], cwd=root, env=clean_env, check=True)
        subprocess.run(
            ["git", *cfg, "commit", "-qm", "init"],
            cwd=root,
            env=clean_env,
            check=True,
        )
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            env=clean_env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def test_rejects_invalid_platform_without_echoing_it(self) -> None:
        with self.assertRaises(tc.InvalidRecord) as ctx:
            tc.probe_environment("SECRET_BAD_PLATFORM")
        self.assertNotIn("SECRET_BAD_PLATFORM", str(ctx.exception))

    def test_records_env_presence_without_values_and_separates_layers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "repo")
            repo.mkdir()
            sha = self._init_repo(repo)
            env = {
                "OTEL_EXPORTER_OTLP_HEADERS": "Bearer SECRET_OTEL_HEADER_VALUE",
                "OTEL_EXPORTER_OTLP_ENDPOINT": "https://SECRET_ENDPOINT.example",
                "ANTIGRAVITY_APP_DATA_DIR": "/home/SECRET_USER/.gemini",
                "SECRET_UNRELATED_VAR": "SECRET_UNRELATED_VALUE",
            }
            seen_cmds: list[list[str]] = []

            def fake_run(cmd, **kwargs):
                seen_cmds.append(list(cmd))
                self.assertIn("timeout", kwargs)
                self.assertGreater(kwargs["timeout"], 0)
                if cmd[0] == "docker":
                    return subprocess.CompletedProcess(cmd, 0, stdout="ok\n", stderr="")
                # Let real git run on temp repo (stripped of GIT_* vars)
                self.assertFalse(
                    any(k.startswith("GIT_") for k in kwargs.get("env", {}))
                )
                return subprocess.run(cmd, check=kwargs.pop("check", False), **kwargs)

            record = tc.probe_environment(
                "antigravity_remote_agent",
                repo_root=repo,
                now=datetime(2026, 12, 31, 3, 0, 0, tzinfo=UTC),
                environ=env,
                which=lambda name: (
                    f"/bin/{name}"
                    if name in ("python3", "git", "uv", "docker", "codex")
                    else None
                ),
                distributions=lambda: {
                    "opentelemetry-api": "1.45.2",
                    "unrelated-secret-pkg": "9.9.9",
                },
                run_cmd=fake_run,
            )

        tc.validate_record(record)
        serialized = json.dumps(record, sort_keys=True)
        for marker in (
            "SECRET_OTEL_HEADER_VALUE",
            "SECRET_ENDPOINT",
            "SECRET_USER",
            ".gemini",
            "SECRET_UNRELATED_VAR",
            "SECRET_UNRELATED_VALUE",
            "unrelated-secret-pkg",
        ):
            self.assertNotIn(marker, serialized)

        self.assertEqual(record["tested_revision"], sha)
        self.assertTrue(record["working_tree_clean"])
        self.assertFalse(record["backend_required"])
        self.assertTrue(record["signals"]["otel_env_present"]["OTEL_EXPORTER_OTLP_HEADERS"])
        self.assertFalse(record["signals"]["otel_env_present"]["OTEL_SDK_DISABLED"])
        self.assertTrue(
            record["signals"]["platform_env_present"]["ANTIGRAVITY_APP_DATA_DIR"]
        )
        self.assertEqual(
            record["signals"]["python_packages"]["opentelemetry-api"], "1.45.2"
        )
        self.assertIsNone(record["signals"]["python_packages"]["opentelemetry-sdk"])
        self.assertEqual(record["observations"]["native"]["status"], "unknown")
        self.assertEqual(record["observations"]["native"]["assurance"], "unknown")
        self.assertIsNone(record["observations"]["native"]["evidence_method"])
        self.assertTrue(
            all(
                entry == {"available": None, "assurance": "unknown"}
                for entry in record["observations"]["native"]["fields"].values()
            )
        )
        self.assertEqual(record["observations"]["instrumented"]["status"], "supported")
        self.assertEqual(record["observations"]["instrumented"]["assurance"], "verified")
        self.assertEqual(record["observations"]["synthetic"]["status"], "supported")
        self.assertEqual(record["observations"]["synthetic"]["assurance"], "verified")
        self.assertEqual(
            record["fallback"]["level_1_standard_evidence"]["status"], "supported"
        )
        self.assertIn("native_provider_spans_unobserved", record["gaps"])
        self.assertIn("opentelemetry_sdk_not_installed", record["gaps"])
        self.assertIn("otel_collector_not_installed", record["gaps"])
        self.assertIn("provider_cli_not_installed", record["gaps"])
        self.assertNotIn("native_otlp_env_not_configured", record["gaps"])
        self.assertNotIn("docker_daemon_unavailable", record["gaps"])
        self.assertTrue(any(cmd[0] == "docker" for cmd in seen_cmds))
        git_status_cmds = [cmd for cmd in seen_cmds if cmd[0] == "git" and "status" in cmd]
        self.assertEqual(len(git_status_cmds), 1)
        self.assertIn("--no-optional-locks", git_status_cmds[0])

    def test_failed_or_missing_docker_and_git_probes_report_gaps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            def failing_docker(cmd, **kwargs):
                if cmd[0] == "docker" and "info" in cmd:
                    raise subprocess.TimeoutExpired(cmd, timeout=5)
                if cmd[0] == "docker" and "compose" in cmd:
                    return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="no")
                raise OSError("missing git")

            record = tc.probe_environment(
                "codex_cloud",
                repo_root=Path(tmp),
                now=datetime(2026, 12, 31, 3, 0, 0, tzinfo=UTC),
                environ={},
                which=lambda name: "/bin/docker" if name == "docker" else None,
                distributions=dict,
                run_cmd=failing_docker,
            )

        tc.validate_record(record)
        self.assertIsNone(record["tested_revision"])
        self.assertIsNone(record["working_tree_clean"])
        self.assertTrue(record["runtime"]["docker_cli_present"])
        self.assertFalse(record["runtime"]["docker_daemon_reachable"])
        self.assertFalse(record["runtime"]["docker_compose_present"])
        self.assertIn("docker_daemon_unavailable", record["gaps"])
        self.assertIn("docker_compose_unavailable", record["gaps"])
        self.assertIn("git_revision_unavailable", record["gaps"])
        self.assertIn("native_otlp_env_not_configured", record["gaps"])

    def test_probe_with_caller_git_dir_leaves_caller_repo_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            caller = Path(tmp, "caller")
            target = Path(tmp, "target")
            caller.mkdir()
            target.mkdir()
            self._init_repo(caller)
            target_sha = self._init_repo(target)
            caller_git = caller / ".git"
            before = {
                p: p.read_bytes() for p in caller_git.rglob("*") if p.is_file()
            }
            env = {
                "GIT_DIR": str(caller_git),
                "GIT_INDEX_FILE": str(caller_git / "index"),
                "GIT_WORK_TREE": str(caller),
            }
            record = tc.probe_environment(
                "claude_code_cloud",
                repo_root=target,
                now=datetime(2026, 12, 31, 3, 0, 0, tzinfo=UTC),
                environ=env,
                which=lambda name: "/bin/git" if name == "git" else None,
                distributions=dict,
            )
            after = {
                p: p.read_bytes() for p in caller_git.rglob("*") if p.is_file()
            }
        self.assertEqual(record["tested_revision"], target_sha)
        self.assertEqual(before, after)

    def test_missing_docker_cli_does_not_invoke_docker(self) -> None:
        calls: list[list[str]] = []

        def spy_run(cmd, **kwargs):
            calls.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            record = tc.probe_environment(
                "codex_cloud",
                repo_root=Path(tmp),
                now=datetime(2026, 12, 31, 3, 0, 0, tzinfo=UTC),
                environ={},
                which=lambda _name: None,
                distributions=dict,
                run_cmd=spy_run,
            )
        self.assertFalse(record["runtime"]["docker_cli_present"])
        self.assertFalse(record["runtime"]["docker_daemon_reachable"])
        self.assertFalse(record["runtime"]["docker_compose_present"])
        self.assertEqual(calls, [])
        self.assertIn("docker_cli_not_installed", record["gaps"])
        self.assertIn("git_revision_unavailable", record["gaps"])

    def test_env_values_are_not_read_empty_markers_count_and_child_env_is_minimal(self) -> None:
        class _NameOnlyEnviron(Mapping[str, str]):
            def __init__(self, data: dict[str, str]) -> None:
                self._data = data

            def __getitem__(self, key: str) -> str:
                if key != "PATH":
                    raise AssertionError(f"unexpected env value read: {key}")
                return self._data[key]

            def __iter__(self) -> Iterator[str]:
                return iter(self._data)

            def __len__(self) -> int:
                return len(self._data)

            def __contains__(self, key: object) -> bool:
                return key in self._data

        env = _NameOnlyEnviron(
            {
                "PATH": os.environ.get("PATH", ""),
                "CODEX_CLOUD": "",
                "OTEL_EXPORTER_OTLP_HEADERS": "Bearer SECRET_OTEL_HEADER_VALUE",
                "SECRET_UNRELATED_VAR": "SECRET_UNRELATED_VALUE",
                "GIT_DIR": "/tmp/SECRET_GIT_DIR",
            }
        )
        seen_envs: list[dict[str, str]] = []

        def spy_run(cmd, **kwargs):
            child_env = kwargs["env"]
            seen_envs.append(dict(child_env))
            return subprocess.CompletedProcess(cmd, 0, stdout="ok\n", stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            record = tc.probe_environment(
                "codex_cloud",
                repo_root=Path(tmp),
                now=datetime(2026, 12, 31, 3, 0, 0, tzinfo=UTC),
                environ=env,
                which=lambda name: f"/bin/{name}" if name in ("git", "docker") else None,
                distributions=dict,
                run_cmd=spy_run,
            )

        tc.validate_record(record)
        self.assertTrue(record["signals"]["platform_env_present"]["CODEX_CLOUD"])
        self.assertTrue(
            record["signals"]["otel_env_present"]["OTEL_EXPORTER_OTLP_HEADERS"]
        )
        self.assertTrue(seen_envs)
        for child_env in seen_envs:
            self.assertEqual(set(child_env.keys()), {"LC_ALL", "PATH"})
            self.assertEqual(child_env["LC_ALL"], "C")
            self.assertNotIn("SECRET_OTEL_HEADER_VALUE", json.dumps(child_env))
            self.assertNotIn("SECRET_UNRELATED_VALUE", json.dumps(child_env))
            self.assertNotIn("SECRET_GIT_DIR", json.dumps(child_env))
        serialized = json.dumps(record, sort_keys=True)
        for marker in (
            "SECRET_OTEL_HEADER_VALUE",
            "SECRET_UNRELATED_VAR",
            "SECRET_UNRELATED_VALUE",
            "SECRET_GIT_DIR",
        ):
            self.assertNotIn(marker, serialized)

    def test_fallback_strategy_reflects_both_level_1_and_instrumentation(self) -> None:
        combos = (
            (True, True, "standard_evidence_and_repo_instrumentation"),
            (True, False, "standard_evidence_only"),
            (False, True, "repo_instrumentation_only"),
            (False, False, "none_available"),
        )
        real_import_sibling = tc._import_sibling
        real_fsync_dir = tc._fsync_dir
        for level1_ok, inst_ok, expected in combos:
            with self.subTest(level1_ok=level1_ok, inst_ok=inst_ok):
                def fake_import(name: str, _ok: bool = level1_ok):
                    if not _ok:
                        raise ImportError("forced missing module")
                    return real_import_sibling(name)

                def fake_fsync(directory: Path, _ok: bool = inst_ok):
                    if not _ok:
                        raise OSError("forced fsync failure")
                    real_fsync_dir(directory)

                with (
                    tempfile.TemporaryDirectory() as tmp,
                    mock.patch.object(tc, "_import_sibling", side_effect=fake_import),
                    mock.patch.object(tc, "_fsync_dir", side_effect=fake_fsync),
                ):
                    record = tc.probe_environment(
                        "antigravity_remote_agent",
                        repo_root=Path(tmp),
                        now=datetime(2026, 12, 31, 3, 0, 0, tzinfo=UTC),
                        environ={},
                        which=lambda _name: None,
                        distributions=dict,
                    )

                tc.validate_record(record)
                self.assertEqual(record["fallback"]["strategy"], expected)
                self.assertEqual(
                    record["fallback"]["level_1_standard_evidence"]["status"],
                    "supported" if level1_ok else "unsupported",
                )
                self.assertEqual(
                    record["observations"]["instrumented"]["status"],
                    "supported" if inst_ok else "unsupported",
                )
                self.assertEqual(
                    "level_1_standard_evidence_unavailable" in record["gaps"],
                    not level1_ok,
                )
                self.assertEqual(
                    "repo_instrumentation_self_test_failed" in record["gaps"],
                    not inst_ok,
                )

    def test_self_tests_verify_review_attempts_roundtrip_and_synthetic_resource_kind(
        self,
    ) -> None:
        real_import_sibling = tc._import_sibling

        def fake_import(name: str):
            mod = real_import_sibling(name)
            if name == "review_attempts":
                broken = mock.Mock()
                broken.write_jsonl = mod.write_jsonl
                broken.read_jsonl = lambda _text: []
                return broken
            return mod

        with mock.patch.object(tc, "_import_sibling", side_effect=fake_import):
            level1 = tc._self_test_level_1(git_revision_ok=True)
        self.assertFalse(level1["review_attempts_import_ok"])
        self.assertEqual(level1["status"], "unsupported")

        real_make_payload = tc._make_otlp_payload

        def bad_resource_payload(spans: list[dict], observation_kind: str) -> dict:
            payload = real_make_payload(spans, observation_kind)
            payload["resourceSpans"][0]["resource"]["attributes"] = [
                {
                    "key": "uncharted_xo.observation_kind",
                    "value": {"stringValue": "native"},
                }
            ]
            return payload

        with mock.patch.object(
            tc, "_make_otlp_payload", side_effect=bad_resource_payload
        ):
            synthetic = tc._self_test_synthetic()
        self.assertFalse(synthetic["distinct_from_native_and_instrumented"])
        self.assertEqual(synthetic["status"], "unsupported")

    def test_default_distributions_isolates_corrupt_preserves_first_and_filters_versions(
        self,
    ) -> None:
        class _BrokenDist:
            @property
            def metadata(self):
                raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "bad")

            @property
            def version(self):
                return "1.0.0"

        class _NoneMetaDist:
            metadata = None
            version = "1.0.0"

        class _FakeDist:
            def __init__(self, name: str, version: str) -> None:
                self.metadata = {"Name": name}
                self.version = version

        fake_dists = [
            _BrokenDist(),
            _NoneMetaDist(),
            _FakeDist("opentelemetry-api", "1.45.2"),
            _FakeDist("opentelemetry-api", "1.20.0"),
            _FakeDist("opentelemetry-sdk", "1.0.0+dev." + "a" * 40),
            _FakeDist("opentelemetry-sdk", "1.0.0"),
        ]
        with mock.patch.object(
            tc.importlib.metadata, "distributions", return_value=fake_dists
        ):
            found = tc._default_distributions()
        self.assertEqual(found, {"opentelemetry-api": "1.45.2"})

    def test_non_utf8_subprocess_output_and_environ_path_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "repo")
            repo.mkdir()
            self._init_repo(repo)
            bad_file = os.path.join(os.fsencode(repo), b"bad\xffname")
            with open(bad_file, "wb") as handle:
                handle.write(b"x\n")
            clean_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            subprocess.run(
                ["git", "config", "core.quotepath", "false"],
                cwd=repo,
                env=clean_env,
                check=True,
            )
            record = tc.probe_environment(
                "codex_cloud",
                repo_root=repo,
                now=datetime(2026, 12, 31, 3, 0, 0, tzinfo=UTC),
                environ={"PATH": os.environ.get("PATH", "")},
                distributions=dict,
            )
            tc.validate_record(record)
            self.assertFalse(record["working_tree_clean"])

            no_path_record = tc.probe_environment(
                "codex_cloud",
                repo_root=repo,
                now=datetime(2026, 12, 31, 3, 0, 0, tzinfo=UTC),
                environ={"PATH": ""},
                distributions=dict,
            )
            tc.validate_record(no_path_record)
            self.assertFalse(no_path_record["signals"]["tools_present"]["git"])

            def raise_decode(*_args, **_kwargs):
                raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "bad")

            self.assertIsNone(
                tc._safe_run(raise_decode, ["git"], env={"LC_ALL": "C"}, timeout=5)
            )

    def test_empty_compose_partial_git_and_failed_synthetic_probe(self) -> None:
        sha = "b" * 40

        def fake_run(cmd, **_kwargs):
            if cmd[0] == "docker" and "info" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
            if cmd[0] == "docker" and "compose" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout="   \n", stderr="")
            if cmd[0] == "git" and "rev-parse" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout=sha + "\n", stderr="")
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="failed")

        real_make_payload = tc._make_otlp_payload

        def bad_resource_payload(spans: list[dict], observation_kind: str) -> dict:
            payload = real_make_payload(spans, observation_kind)
            payload["resourceSpans"][0]["resource"]["attributes"] = [
                {
                    "key": "uncharted_xo.observation_kind",
                    "value": {"stringValue": "native"},
                }
            ]
            return payload

        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(
                tc, "_make_otlp_payload", side_effect=bad_resource_payload
            ),
        ):
            record = tc.probe_environment(
                "codex_cloud",
                repo_root=Path(tmp),
                now=datetime(2026, 12, 31, 3, 0, 0, tzinfo=UTC),
                environ={},
                which=lambda name: f"/bin/{name}" if name in ("git", "docker") else None,
                distributions=dict,
                run_cmd=fake_run,
            )

        tc.validate_record(record)
        self.assertFalse(record["runtime"]["docker_daemon_reachable"])
        self.assertFalse(record["runtime"]["docker_compose_present"])
        self.assertEqual(record["tested_revision"], sha)
        self.assertIsNone(record["working_tree_clean"])
        self.assertTrue(
            record["fallback"]["level_1_standard_evidence"]["git_revision_ok"]
        )
        self.assertEqual(record["observations"]["synthetic"]["status"], "unsupported")
        self.assertFalse(
            record["observations"]["synthetic"]["distinct_from_native_and_instrumented"]
        )


class InventoryAndRenderTests(unittest.TestCase):
    def test_write_record_fsync_order(self) -> None:
        events: list[str] = []
        in_dir_fsync = False
        real_fsync = os.fsync
        real_replace = os.replace
        real_fsync_dir = tc._fsync_dir

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "nested" / "antigravity_remote_agent.json"

            def spy_fsync(fd: int) -> None:
                if not in_dir_fsync:
                    events.append("file_fsync")
                real_fsync(fd)

            def spy_replace(src: Path | str, dst: Path | str) -> None:
                events.append("replace")
                real_replace(src, dst)

            def spy_fsync_dir(directory: Path) -> None:
                nonlocal in_dir_fsync
                events.append(f"dir_fsync:{Path(directory).name}")
                in_dir_fsync = True
                try:
                    real_fsync_dir(directory)
                finally:
                    in_dir_fsync = False

            with (
                mock.patch.object(tc.os, "fsync", side_effect=spy_fsync),
                mock.patch.object(tc.os, "replace", side_effect=spy_replace),
                mock.patch.object(tc, "_fsync_dir", side_effect=spy_fsync_dir),
            ):
                tc.write_record(target, _valid_record("antigravity_remote_agent"))

        self.assertEqual(
            events,
            ["file_fsync", "replace", "dir_fsync:nested", f"dir_fsync:{root.name}"],
        )

    def test_write_record_validates_before_touching_disk_and_roundtrips(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_path = Path(tmp, "nested", "bad.json")
            bad = _valid_record()
            bad["backend_required"] = True
            with self.assertRaises(tc.InvalidRecord):
                tc.write_record(bad_path, bad)
            self.assertFalse(bad_path.exists())
            self.assertFalse(bad_path.parent.exists())

            good_path = Path(tmp, "inv", "antigravity_remote_agent.json")
            rec = _valid_record("antigravity_remote_agent")
            tc.write_record(good_path, rec)
            self.assertTrue(good_path.is_file())
            self.assertEqual(list(good_path.parent.glob("*.tmp*")), [])
            raw = good_path.read_text(encoding="utf-8")
            self.assertTrue(raw.endswith("\n"))
            self.assertEqual(json.loads(raw), rec)

    def test_load_inventory_isolates_bad_files_without_leaking_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inv = Path(tmp, "inv")
            inv.mkdir()
            good = _valid_record("antigravity_remote_agent")
            tc.write_record(inv / "antigravity_remote_agent.json", good)
            (inv / ".ignored.json").write_text("SECRET_DOTFILE", encoding="utf-8")
            (inv / "a_not_object.json").write_text('["SECRET_ARR"]', encoding="utf-8")
            (inv / "b_malformed.json").write_text("{SECRET_JSON", encoding="utf-8")
            (inv / "c_dup_key.json").write_text(
                '{"platform":"codex_cloud","platform":"codex_cloud","s":"SECRET_DUP"}',
                encoding="utf-8",
            )
            (inv / "d_nan.json").write_text(
                json.dumps(good).replace("1.25", "NaN"), encoding="utf-8"
            )
            (inv / "e_huge_int.json").write_text(
                '{"schema_version": ' + ("9" * 5000) + "}", encoding="utf-8"
            )
            (inv / "f_deep.json").write_text(
                ("[" * 1200) + ("]" * 1200), encoding="utf-8"
            )
            (inv / "g_bad_utf8.json").write_bytes(b"\xff\xfeSECRET_BYTES")
            missing_field = _valid_record("claude_code_cloud")
            del missing_field["fallback"]
            (inv / "h_missing_field.json").write_text(
                json.dumps(missing_field), encoding="utf-8"
            )
            wrong_type = _valid_record("codex_cloud")
            wrong_type["runtime"]["os"] = 12345
            (inv / "i_wrong_type.json").write_text(
                json.dumps(wrong_type), encoding="utf-8"
            )
            outside = Path(tmp, "claude_code_cloud.json")
            tc.write_record(outside, _valid_record("claude_code_cloud"))
            (inv / "claude_code_cloud.json").symlink_to(outside)
            (inv / "j_oversized.json").write_bytes(
                b" " * (tc.MAX_RECORD_BYTES + 1)
            )
            wrong_stem = _valid_record("codex_cloud")
            tc.write_record(inv / "wrong_name.json", wrong_stem)

            result = tc.load_inventory(inv)

        self.assertEqual(list(result.records.keys()), ["antigravity_remote_agent"])
        self.assertEqual(
            result.missing_platforms, ("claude_code_cloud", "codex_cloud")
        )
        error_files = {err.filename for err in result.errors}
        self.assertEqual(
            error_files,
            {
                "a_not_object.json",
                "b_malformed.json",
                "c_dup_key.json",
                "claude_code_cloud.json",
                "d_nan.json",
                "e_huge_int.json",
                "f_deep.json",
                "g_bad_utf8.json",
                "h_missing_field.json",
                "i_wrong_type.json",
                "j_oversized.json",
                "wrong_name.json",
            },
        )
        joined = " ".join(err.reason for err in result.errors)
        for secret in (
            "SECRET_ARR",
            "SECRET_JSON",
            "SECRET_DUP",
            "SECRET_BYTES",
            "SECRET_DOTFILE",
        ):
            self.assertNotIn(secret, joined)

    def test_load_inventory_on_missing_directory_reports_all_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = tc.load_inventory(Path(tmp, "absent"))
        self.assertEqual(result.records, {})
        self.assertEqual(result.errors, [])
        self.assertEqual(result.missing_platforms, tc.PLATFORMS)

    def test_render_markdown_is_deterministic_for_partial_and_complete_inventories(self) -> None:
        partial = tc.InventoryResult(
            records={"antigravity_remote_agent": _valid_record("antigravity_remote_agent")},
            errors=[],
            missing_platforms=("claude_code_cloud", "codex_cloud"),
        )
        md_partial = tc.render_markdown(partial)
        self.assertEqual(md_partial, tc.render_markdown(partial))
        self.assertIn(
            "1 of 3 cloud environments probed; pending: Claude Code Cloud, Codex Cloud",
            md_partial,
        )
        self.assertIn("Pending live probe", md_partial)
        self.assertIn("--platform claude_code_cloud", md_partial)
        self.assertIn("--platform codex_cloud", md_partial)
        self.assertIn("native", md_partial)
        self.assertIn("instrumented", md_partial)
        self.assertIn("synthetic", md_partial)
        self.assertIn("unknown", md_partial)

        complete = tc.InventoryResult(
            records={p: _valid_record(p) for p in tc.PLATFORMS},
            errors=[],
            missing_platforms=(),
        )
        md_complete = tc.render_markdown(complete)
        self.assertIn("3 of 3 cloud environments probed", md_complete)
        self.assertNotIn("Pending live probe", md_complete)

    def test_render_markdown_handles_none_upstream_ref_and_escapes_error_cells(
        self,
    ) -> None:
        rec = _valid_record("antigravity_remote_agent")
        rec["observations"]["native"]["upstream_reference"] = None
        inv = tc.InventoryResult(
            records={"antigravity_remote_agent": rec},
            errors=[tc.InventoryError("bad|`name`\n.json", "bad|`reason`\nline")],
            missing_platforms=("claude_code_cloud", "codex_cloud"),
        )
        md = tc.render_markdown(inv)
        self.assertNotIn("[None](None)", md)
        self.assertIn("upstream context: none", md)
        self.assertIn(r"| `bad\|'name' .json` | bad\|'reason' line |", md)

    def test_load_inventory_isolates_oversized_integer_duration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inv = Path(tmp, "inv")
            inv.mkdir()
            tc.write_record(
                inv / "antigravity_remote_agent.json",
                _valid_record("antigravity_remote_agent"),
            )
            tc.write_record(
                inv / "claude_code_cloud.json",
                _valid_record("claude_code_cloud"),
            )
            bad = _valid_record("codex_cloud")
            bad["observations"]["synthetic"]["probe_duration_ms"] = 10**400
            (inv / "codex_cloud.json").write_text(
                json.dumps(bad, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )

            result = tc.load_inventory(inv)

        self.assertEqual(
            sorted(result.records),
            ["antigravity_remote_agent", "claude_code_cloud"],
        )
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(result.errors[0].filename, "codex_cloud.json")
        self.assertIn("probe_duration_ms", result.errors[0].reason)
        self.assertEqual(result.missing_platforms, ("codex_cloud",))

    def test_load_inventory_handles_fifo_dir_infinity_and_unreadable_entries(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inv = Path(tmp, "inv")
            inv.mkdir()
            tc.write_record(
                inv / "antigravity_remote_agent.json",
                _valid_record("antigravity_remote_agent"),
            )
            (inv / "dir.json").mkdir()
            inf_rec = _valid_record("codex_cloud")
            inf_rec["observations"]["synthetic"]["probe_duration_ms"] = "INF_MARKER"
            (inv / "inf.json").write_text(
                json.dumps(inf_rec).replace('"INF_MARKER"', "Infinity"),
                encoding="utf-8",
            )
            neg_inf = json.dumps(inf_rec).replace('"INF_MARKER"', "-Infinity")
            (inv / "neginf.json").write_text(neg_inf, encoding="utf-8")
            expected = {"dir.json", "inf.json", "neginf.json"}
            if hasattr(os, "mkfifo"):
                os.mkfifo(inv / "fifo.json")
                expected.add("fifo.json")

            unreadable_file = inv / "unreadable.json"
            check_perms = hasattr(os, "geteuid") and os.geteuid() != 0
            if check_perms:
                unreadable_file.write_text("SECRET_NO_PERM", encoding="utf-8")
                unreadable_file.chmod(0o000)
                expected.add("unreadable.json")
            try:
                result = tc.load_inventory(inv)
            finally:
                if check_perms:
                    unreadable_file.chmod(0o600)

            self.assertEqual(list(result.records.keys()), ["antigravity_remote_agent"])
            by_name = {err.filename: err.reason for err in result.errors}
            self.assertEqual(set(by_name), expected)
            if check_perms:
                self.assertEqual(by_name["unreadable.json"], "permission denied")
            if "fifo.json" in expected:
                self.assertEqual(by_name["fifo.json"], "not a regular file")

            if check_perms:
                locked = Path(tmp, "locked")
                locked.mkdir()
                locked.chmod(0o000)
                try:
                    locked_result = tc.load_inventory(locked)
                    locked_child_result = tc.load_inventory(locked / "inv")
                finally:
                    locked.chmod(0o700)
                self.assertEqual(locked_result.records, {})
                self.assertEqual(
                    locked_result.errors,
                    [tc.InventoryError(".", "inventory directory unreadable")],
                )
                self.assertEqual(locked_child_result.records, {})
                self.assertEqual(
                    locked_child_result.errors,
                    [tc.InventoryError(".", "inventory directory unreadable")],
                )

            plain_file = Path(tmp, "not_a_dir.txt")
            plain_file.write_text("x\n", encoding="utf-8")
            file_result = tc.load_inventory(plain_file)
            self.assertEqual(file_result.records, {})
            self.assertEqual(
                file_result.errors,
                [tc.InventoryError(".", "inventory directory unreadable")],
            )

    def test_write_record_cleans_temp_on_replace_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp, "antigravity_remote_agent.json")
            target.write_text("EXISTING\n", encoding="utf-8")
            with (
                mock.patch.object(
                    tc.os, "replace", side_effect=OSError("disk full")
                ),
                self.assertRaisesRegex(OSError, "disk full"),
            ):
                tc.write_record(target, _valid_record("antigravity_remote_agent"))
            self.assertEqual(target.read_text(encoding="utf-8"), "EXISTING\n")
            self.assertEqual(list(Path(tmp).glob("*.tmp")), [])

    def test_render_markdown_sorts_signal_keys_and_notes_pre_hardening_revisions(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            in_mem = tc.probe_environment(
                "antigravity_remote_agent",
                repo_root=Path(tmp),
                now=datetime(2026, 12, 31, 3, 0, 0, tzinfo=UTC),
                environ={},
                which=lambda name: (
                    f"/bin/{name}" if name in ("python3", "git", "docker", "uv") else None
                ),
                distributions=lambda: {
                    "opentelemetry-api": "1.45.2",
                    "google-antigravity": "0.1.0",
                },
                run_cmd=lambda cmd, **_kw: subprocess.CompletedProcess(
                    cmd, 0, stdout="ok\n", stderr=""
                ),
            )
            path = Path(tmp, "antigravity_remote_agent.json")
            tc.write_record(path, in_mem)
            loaded = tc.load_inventory(Path(tmp)).records["antigravity_remote_agent"]

        md_mem = tc.render_markdown(
            tc.InventoryResult(
                records={"antigravity_remote_agent": in_mem},
                errors=[],
                missing_platforms=("claude_code_cloud", "codex_cloud"),
            )
        )
        md_loaded = tc.render_markdown(
            tc.InventoryResult(
                records={"antigravity_remote_agent": loaded},
                errors=[],
                missing_platforms=("claude_code_cloud", "codex_cloud"),
            )
        )
        self.assertEqual(md_mem, md_loaded)
        self.assertNotIn("Probe code version skew", md_mem)

        older = _valid_record("codex_cloud")
        older["tested_revision"] = "66c46e298a78395f4f8d8c2e1c6eeb3cac271199"
        md_skew = tc.render_markdown(
            tc.InventoryResult(
                records={"codex_cloud": older},
                errors=[],
                missing_platforms=("claude_code_cloud", "antigravity_remote_agent"),
            )
        )
        self.assertIn("Probe code version skew", md_skew)
        self.assertIn("Codex Cloud", md_skew)


class CliTests(unittest.TestCase):
    SCRIPT = Path(__file__).with_name("trace_capabilities.py")

    def _run_cli(self, *args: str, env: dict[str, str] | None = None):
        base_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        if env is not None:
            base_env.update(env)
        return subprocess.run(
            [sys.executable, "-B", str(self.SCRIPT), *args],
            env=base_env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def test_probe_check_and_render_workflow_with_caller_git_dir_isolated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            caller = Path(tmp, "caller")
            inv = Path(tmp, "inv")
            md_path = Path(tmp, "report.md")
            caller.mkdir()
            clean_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            subprocess.run(
                ["git", "init", "-q", "-b", "main"],
                cwd=caller,
                env=clean_env,
                check=True,
            )
            caller_git = caller / ".git"
            before = {p: p.read_bytes() for p in caller_git.rglob("*") if p.is_file()}
            caller_env = {
                "GIT_DIR": str(caller_git),
                "GIT_INDEX_FILE": str(caller_git / "index"),
                "OTEL_EXPORTER_OTLP_HEADERS": "Bearer SECRET_CLI_TOKEN",
            }

            probed = self._run_cli(
                "probe",
                "--platform",
                "antigravity_remote_agent",
                "--repo",
                str(caller),
                "--output",
                str(inv / "antigravity_remote_agent.json"),
                env=caller_env,
            )
            self.assertEqual(probed.returncode, 0, probed.stderr)
            self.assertNotIn("SECRET_CLI_TOKEN", probed.stdout + probed.stderr)
            written = (inv / "antigravity_remote_agent.json").read_text(encoding="utf-8")
            self.assertNotIn("SECRET_CLI_TOKEN", written)

            # Partial inventory fails strict check, passes --allow-partial
            strict = self._run_cli("check", str(inv))
            self.assertEqual(strict.returncode, 1)
            self.assertIn("claude_code_cloud", strict.stderr)
            self.assertIn("codex_cloud", strict.stderr)

            partial = self._run_cli("check", "--allow-partial", str(inv))
            self.assertEqual(partial.returncode, 0, partial.stderr)

            # Render writes markdown cleanly
            rendered = self._run_cli("render", str(inv), "--output", str(md_path))
            self.assertEqual(rendered.returncode, 0, rendered.stderr)
            self.assertIn("1 of 3 cloud environments probed", md_path.read_text(encoding="utf-8"))

            # Empty directory fails even with --allow-partial
            empty = Path(tmp, "empty")
            empty.mkdir()
            empty_check = self._run_cli("check", "--allow-partial", str(empty))
            self.assertEqual(empty_check.returncode, 1)

            # Invalid file causes check failure and prevents render --output overwrite
            (inv / "bad.json").write_text('{"x": "SECRET_BAD_BODY"}', encoding="utf-8")
            bad_check = self._run_cli("check", "--allow-partial", str(inv))
            self.assertEqual(bad_check.returncode, 1)
            self.assertIn("bad.json", bad_check.stderr)
            self.assertNotIn("SECRET_BAD_BODY", bad_check.stderr)

            prev_md = md_path.read_text(encoding="utf-8")
            bad_render = self._run_cli("render", str(inv), "--output", str(md_path))
            self.assertEqual(bad_render.returncode, 1)
            self.assertEqual(md_path.read_text(encoding="utf-8"), prev_md)
            self.assertNotIn("SECRET_BAD_BODY", bad_render.stderr)

            missing_render = self._run_cli(
                "render", str(Path(tmp, "absent")), "--output", str(md_path)
            )
            self.assertEqual(missing_render.returncode, 1)
            self.assertIn("not found", missing_render.stderr)
            self.assertEqual(md_path.read_text(encoding="utf-8"), prev_md)

            empty_render = self._run_cli("render", str(empty), "--output", str(md_path))
            self.assertEqual(empty_render.returncode, 1)
            self.assertIn("no valid capability records", empty_render.stderr)
            self.assertEqual(md_path.read_text(encoding="utf-8"), prev_md)

            if hasattr(os, "geteuid") and os.geteuid() != 0:
                locked = Path(tmp, "locked")
                locked.mkdir()
                locked.chmod(0o000)
                try:
                    locked_render = self._run_cli(
                        "render", str(locked), "--output", str(md_path)
                    )
                    locked_child_render = self._run_cli(
                        "render", str(locked / "inv"), "--output", str(md_path)
                    )
                finally:
                    locked.chmod(0o700)
                self.assertEqual(locked_render.returncode, 1)
                self.assertIn("unreadable", locked_render.stderr)
                self.assertEqual(locked_child_render.returncode, 1)
                self.assertIn("unreadable", locked_child_render.stderr)
                self.assertEqual(md_path.read_text(encoding="utf-8"), prev_md)

            plain_file = Path(tmp, "not_a_dir.txt")
            plain_file.write_text("x\n", encoding="utf-8")
            file_render = self._run_cli("render", str(plain_file), "--output", str(md_path))
            self.assertEqual(file_render.returncode, 1)
            self.assertIn("unreadable", file_render.stderr)
            self.assertEqual(md_path.read_text(encoding="utf-8"), prev_md)

            after = {p: p.read_bytes() for p in caller_git.rglob("*") if p.is_file()}
            self.assertEqual(before, after)

    def test_probe_stdout_and_bad_platform_exit_code(self) -> None:
        bad = self._run_cli("probe", "--platform", "invalid_platform")
        self.assertEqual(bad.returncode, 2)

        with tempfile.TemporaryDirectory() as tmp:
            ok = self._run_cli("probe", "--platform", "codex_cloud", "--repo", tmp)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        parsed = json.loads(ok.stdout)
        tc.validate_record(parsed)
        self.assertEqual(parsed["platform"], "codex_cloud")

    def test_check_rejects_verified_native_field_without_runtime_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inv = Path(tmp, "inv")
            inv.mkdir()
            tc.write_record(
                inv / "antigravity_remote_agent.json",
                _valid_record("antigravity_remote_agent"),
            )
            tc.write_record(
                inv / "claude_code_cloud.json",
                _valid_record("claude_code_cloud"),
            )
            bad = _valid_record("codex_cloud")
            bad["observations"]["native"]["status"] = "unknown"
            bad["observations"]["native"]["assurance"] = "declared"
            bad["observations"]["native"]["evidence_method"] = "upstream_source"
            bad["observations"]["native"]["fields"]["trace_id"] = {
                "available": True,
                "assurance": "verified",
            }
            (inv / "codex_cloud.json").write_text(
                json.dumps(bad, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )

            strict = self._run_cli("check", str(inv))

        self.assertEqual(strict.returncode, 1)
        self.assertIn("codex_cloud.json", strict.stderr)
        self.assertIn("native.fields.trace_id", strict.stderr)


class CommittedInventoryTests(unittest.TestCase):
    def test_committed_m7_trace_capabilities_match_rendered_markdown(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        inv_dir = repo_root / "docs" / "evidence" / "m7" / "trace-capabilities"
        md_path = repo_root / "docs" / "evidence" / "m7" / "trace-capabilities.md"

        inventory = tc.load_inventory(inv_dir)

        self.assertEqual(inventory.errors, [])
        self.assertEqual(inventory.missing_platforms, ())
        self.assertEqual(set(inventory.records), set(tc.PLATFORMS))
        self.assertEqual(
            md_path.read_text(encoding="utf-8"),
            tc.render_markdown(inventory),
        )


if __name__ == "__main__":
    unittest.main()
