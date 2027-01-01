"""Offline trace capability inventory and validator for M7 (#270).

Python 3.12 standard library only. Distinguishes native provider telemetry,
repository instrumentation, synthetic spans, and Level 1 standard-evidence
fallback without requiring a running collector or backend.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.metadata
import json
import math
import os
import platform as py_platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

SCHEMA_VERSION = 1
RECORD_TYPE = "trace_capability_inventory"
PLATFORMS = ("claude_code_cloud", "codex_cloud", "antigravity_remote_agent")
PLATFORM_LABELS = {
    "claude_code_cloud": "Claude Code Cloud",
    "codex_cloud": "Codex Cloud",
    "antigravity_remote_agent": "Antigravity Remote Agent",
}
PLATFORM_CLIS = {
    "claude_code_cloud": ("claude",),
    "codex_cloud": ("codex",),
    "antigravity_remote_agent": ("agy", "antigravity"),
}
MAX_RECORD_BYTES = 1_048_576
ASSURANCE_LEVELS = ("verified", "declared", "unknown", "disputed")
CAPABILITY_STATES = ("supported", "unsupported", "unknown")
EVIDENCE_METHODS = ("runtime_probe", "upstream_source", "owner_attestation")
FALLBACK_STRATEGIES = (
    "standard_evidence_and_repo_instrumentation",
    "standard_evidence_only",
    "repo_instrumentation_only",
    "none_available",
)
ALLOWED_OTEL_ENV_VARS = (
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
    "OTEL_EXPORTER_OTLP_HEADERS",
    "OTEL_EXPORTER_OTLP_PROTOCOL",
    "OTEL_TRACES_EXPORTER",
    "OTEL_SERVICE_NAME",
    "OTEL_RESOURCE_ATTRIBUTES",
    "OTEL_SDK_DISABLED",
)
ALLOWED_PLATFORM_ENV_MARKERS = (
    "ANTIGRAVITY_APP_DATA_DIR",
    "CLAUDECODE",
    "CLAUDE_CODE_REMOTE",
    "CODEX_CLOUD",
    "CODEX_SANDBOX",
    "JULES_SESSION_ID",
)
ALLOWED_TOOLS = (
    "python3",
    "git",
    "uv",
    "docker",
    "otelcol",
    "otelcol-contrib",
    "claude",
    "codex",
    "agy",
    "antigravity",
)
ALLOWED_PYTHON_PACKAGES = (
    "opentelemetry-api",
    "opentelemetry-sdk",
    "opentelemetry-exporter-otlp",
    "opentelemetry-exporter-otlp-proto-http",
    "google-antigravity",
)
NATIVE_FIELDS = (
    "native_otlp_export",
    "trace_id",
    "span_id",
    "parent_span_id",
    "model",
    "input_tokens",
    "cached_tokens",
    "output_tokens",
    "provider_cost_usd",
    "model_spans",
    "tool_spans",
    "provider_timings",
)

_TOP_LEVEL_KEYS = frozenset(
    {
        "schema_version",
        "record_type",
        "platform",
        "captured_at",
        "tested_revision",
        "working_tree_clean",
        "backend_required",
        "runtime",
        "signals",
        "observations",
        "fallback",
        "gaps",
        "limitations",
    }
)
_RUNTIME_KEYS = frozenset(
    {
        "os",
        "machine",
        "python_version",
        "docker_cli_present",
        "docker_daemon_reachable",
        "docker_compose_present",
    }
)
_SIGNAL_KEYS = frozenset(
    {
        "otel_env_present",
        "platform_env_present",
        "tools_present",
        "python_packages",
    }
)
_OBSERVATION_KEYS = frozenset({"native", "instrumented", "synthetic"})
_NATIVE_KEYS = frozenset(
    {
        "observation_kind",
        "status",
        "assurance",
        "evidence_method",
        "backend_independent",
        "duration_inferred_from_wall_clock",
        "upstream_reference",
        "fields",
    }
)
_NATIVE_FIELD_KEYS = frozenset({"available", "assurance"})
_INSTRUMENTED_KEYS = frozenset(
    {
        "observation_kind",
        "status",
        "assurance",
        "evidence_method",
        "backend_independent",
        "monotonic_clock_ok",
        "local_otlp_json_roundtrip_ok",
        "atomic_write_ok",
        "probe_duration_ms",
    }
)
_SYNTHETIC_KEYS = frozenset(
    {
        "observation_kind",
        "status",
        "assurance",
        "evidence_method",
        "backend_independent",
        "distinct_from_native_and_instrumented",
        "root_and_child_linkage_ok",
        "timestamp_precision_ns_ok",
        "allowlist_only_ok",
        "probe_duration_ms",
    }
)
_FALLBACK_KEYS = frozenset({"level_1_standard_evidence", "strategy"})
_LEVEL_1_KEYS = frozenset(
    {
        "status",
        "assurance",
        "evidence_method",
        "review_attempts_import_ok",
        "first_capture_import_ok",
        "git_revision_ok",
    }
)

_UTC_RE = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T([01][0-9]|2[0-3]):[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?Z"
)
_SHA_RE = re.compile(r"[0-9a-f]{40}")
_SAFE_TOKEN_RE = re.compile(r"[A-Za-z0-9._-]{1,32}")
_VERSION_RE = re.compile(r"[A-Za-z0-9.+_-]{1,40}")
_CODE_RE = re.compile(r"[a-z][a-z0-9_]{1,63}")
_UPSTREAM_ISSUE_RE = re.compile(
    r"https://github\.com/kuangche-james/uncharted-xo/issues/[1-9][0-9]{0,9}"
)


class InvalidRecord(ValueError):
    """Names the contract field/path and reason, never the rejected value."""


class InventoryError(NamedTuple):
    filename: str
    reason: str


class InventoryResult(NamedTuple):
    records: dict[str, dict]
    errors: list[InventoryError]
    missing_platforms: tuple[str, ...]


def _require_dict_keys(
    value: object, expected: frozenset[str] | set[str], path: str
) -> dict:
    if type(value) is not dict:
        raise InvalidRecord(f"{path}: expected object")
    if value.keys() - expected:
        raise InvalidRecord(f"{path}: unknown field")
    for key in sorted(expected):
        if key not in value:
            raise InvalidRecord(f"{path}.{key}: missing field")
    return value


def _require_bool(value: object, path: str) -> bool:
    if type(value) is not bool:
        raise InvalidRecord(f"{path}: expected boolean")
    return value


def _require_optional_bool(value: object, path: str) -> bool | None:
    if value is not None and type(value) is not bool:
        raise InvalidRecord(f"{path}: expected boolean or null")
    return value


def _require_enum(value: object, allowed: tuple[str, ...], path: str) -> str:
    if type(value) is not str or value not in allowed:
        raise InvalidRecord(f"{path}: invalid value")
    return value


def _require_time(value: object, path: str) -> str:
    if type(value) is not str or _UTC_RE.fullmatch(value) is None:
        raise InvalidRecord(f"{path}: invalid UTC timestamp")
    try:
        datetime.fromisoformat(value)
    except ValueError as exc:
        raise InvalidRecord(f"{path}: invalid UTC timestamp") from exc
    return value


def _require_duration_ms(value: object, path: str) -> int | float:
    if type(value) is int:
        if value < 0 or value >= 2**53:
            raise InvalidRecord(f"{path}: expected finite non-negative number")
        return value
    if type(value) is float:
        if not math.isfinite(value) or value < 0 or value >= 2**53:
            raise InvalidRecord(f"{path}: expected finite non-negative number")
        return value
    raise InvalidRecord(f"{path}: expected finite non-negative number")


def _require_code_list(value: object, path: str) -> None:
    if type(value) is not list:
        raise InvalidRecord(f"{path}: expected list")
    seen: set[str] = set()
    for index, item in enumerate(value):
        if type(item) is not str or _CODE_RE.fullmatch(item) is None:
            raise InvalidRecord(f"{path}[{index}]: invalid code")
        if item in seen:
            raise InvalidRecord(f"{path}: duplicate code")
        seen.add(item)


def _validate_runtime(runtime: object) -> None:
    data = _require_dict_keys(runtime, _RUNTIME_KEYS, "runtime")
    for key in ("os", "machine", "python_version"):
        if type(data[key]) is not str or _SAFE_TOKEN_RE.fullmatch(data[key]) is None:
            raise InvalidRecord(f"runtime.{key}: invalid token")
    cli = _require_bool(data["docker_cli_present"], "runtime.docker_cli_present")
    daemon = _require_bool(
        data["docker_daemon_reachable"], "runtime.docker_daemon_reachable"
    )
    compose = _require_bool(
        data["docker_compose_present"], "runtime.docker_compose_present"
    )
    if not cli and daemon:
        raise InvalidRecord(
            "runtime.docker_daemon_reachable: cannot be true without docker CLI"
        )
    if not cli and compose:
        raise InvalidRecord(
            "runtime.docker_compose_present: cannot be true without docker CLI"
        )


def _validate_signals(signals: object) -> None:
    data = _require_dict_keys(signals, _SIGNAL_KEYS, "signals")
    for section, allowed_keys in (
        ("otel_env_present", frozenset(ALLOWED_OTEL_ENV_VARS)),
        ("platform_env_present", frozenset(ALLOWED_PLATFORM_ENV_MARKERS)),
        ("tools_present", frozenset(ALLOWED_TOOLS)),
    ):
        mapping = _require_dict_keys(data[section], allowed_keys, f"signals.{section}")
        for key in allowed_keys:
            _require_bool(mapping[key], f"signals.{section}.{key}")
    pkgs = _require_dict_keys(
        data["python_packages"], frozenset(ALLOWED_PYTHON_PACKAGES), "signals.python_packages"
    )
    for key in ALLOWED_PYTHON_PACKAGES:
        version = pkgs[key]
        if version is not None and (
            type(version) is not str or _VERSION_RE.fullmatch(version) is None
        ):
            raise InvalidRecord(f"signals.python_packages.{key}: invalid version")


def _validate_evidence_method(
    assurance: str, method: object, path: str
) -> str | None:
    if method is not None:
        method = _require_enum(method, EVIDENCE_METHODS, f"{path}.evidence_method")
    if assurance == "unknown" and method is not None:
        raise InvalidRecord(f"{path}.evidence_method: must be null when unknown")
    if assurance == "verified" and method != "runtime_probe":
        raise InvalidRecord(
            f"{path}.evidence_method: must be runtime_probe when verified"
        )
    if assurance == "declared" and method not in ("upstream_source", "owner_attestation"):
        raise InvalidRecord(
            f"{path}.evidence_method: must be upstream_source or owner_attestation when declared"
        )
    if assurance == "disputed" and method is None:
        raise InvalidRecord(f"{path}.evidence_method: required when disputed")
    return method


def _validate_status_assurance(status: str, assurance: str, path: str) -> None:
    if assurance == "unknown" and status != "unknown":
        raise InvalidRecord(f"{path}.status: must be unknown when assurance is unknown")
    if assurance == "verified" and status == "unknown":
        raise InvalidRecord(
            f"{path}.status: cannot be unknown when assurance is verified"
        )


def _validate_native(native: object) -> None:
    data = _require_dict_keys(native, _NATIVE_KEYS, "observations.native")
    if data["observation_kind"] != "native":
        raise InvalidRecord("observations.native.observation_kind: must be native")
    status = _require_enum(data["status"], CAPABILITY_STATES, "observations.native.status")
    assurance = _require_enum(
        data["assurance"], ASSURANCE_LEVELS, "observations.native.assurance"
    )
    method = _validate_evidence_method(
        assurance, data["evidence_method"], "observations.native"
    )
    _validate_status_assurance(status, assurance, "observations.native")
    if _require_bool(
        data["backend_independent"], "observations.native.backend_independent"
    ) is not True:
        raise InvalidRecord("observations.native.backend_independent: must be true")
    if _require_bool(
        data["duration_inferred_from_wall_clock"],
        "observations.native.duration_inferred_from_wall_clock",
    ) is not False:
        raise InvalidRecord(
            "observations.native.duration_inferred_from_wall_clock: must be false"
        )
    upstream = data["upstream_reference"]
    if upstream is not None and (
        type(upstream) is not str or _UPSTREAM_ISSUE_RE.fullmatch(upstream) is None
    ):
        raise InvalidRecord("observations.native.upstream_reference: invalid reference")
    fields = _require_dict_keys(
        data["fields"], frozenset(NATIVE_FIELDS), "observations.native.fields"
    )
    for name in NATIVE_FIELDS:
        path = f"observations.native.fields.{name}"
        entry = _require_dict_keys(fields[name], _NATIVE_FIELD_KEYS, path)
        available = _require_optional_bool(entry["available"], f"{path}.available")
        field_assurance = _require_enum(
            entry["assurance"], ASSURANCE_LEVELS, f"{path}.assurance"
        )
        if available is None and field_assurance not in ("unknown", "disputed"):
            raise InvalidRecord(f"{path}: null availability requires unknown or disputed")
        if field_assurance == "unknown" and available is not None:
            raise InvalidRecord(f"{path}: unknown assurance requires null availability")
        if field_assurance == "verified" and not (
            assurance == "verified" and method == "runtime_probe"
        ):
            raise InvalidRecord(
                f"{path}: verified field requires runtime_probe native evidence"
            )
        if status == "unsupported" and field_assurance == "verified" and available is True:
            raise InvalidRecord(
                f"{path}: cannot mark field available when native status is unsupported"
            )


def _validate_instrumented(inst: object) -> None:
    data = _require_dict_keys(inst, _INSTRUMENTED_KEYS, "observations.instrumented")
    if data["observation_kind"] != "instrumented":
        raise InvalidRecord(
            "observations.instrumented.observation_kind: must be instrumented"
        )
    status = _require_enum(
        data["status"], CAPABILITY_STATES, "observations.instrumented.status"
    )
    assurance = _require_enum(
        data["assurance"], ASSURANCE_LEVELS, "observations.instrumented.assurance"
    )
    _validate_evidence_method(
        assurance, data["evidence_method"], "observations.instrumented"
    )
    _validate_status_assurance(status, assurance, "observations.instrumented")
    if _require_bool(
        data["backend_independent"], "observations.instrumented.backend_independent"
    ) is not True:
        raise InvalidRecord("observations.instrumented.backend_independent: must be true")
    flags = [
        _require_bool(data[key], f"observations.instrumented.{key}")
        for key in (
            "monotonic_clock_ok",
            "local_otlp_json_roundtrip_ok",
            "atomic_write_ok",
        )
    ]
    _require_duration_ms(
        data["probe_duration_ms"], "observations.instrumented.probe_duration_ms"
    )
    if status == "supported" and assurance == "verified" and not all(flags):
        raise InvalidRecord(
            "observations.instrumented: verified supported status requires all checks true"
        )


def _validate_synthetic(syn: object) -> None:
    data = _require_dict_keys(syn, _SYNTHETIC_KEYS, "observations.synthetic")
    if data["observation_kind"] != "synthetic":
        raise InvalidRecord("observations.synthetic.observation_kind: must be synthetic")
    status = _require_enum(
        data["status"], CAPABILITY_STATES, "observations.synthetic.status"
    )
    assurance = _require_enum(
        data["assurance"], ASSURANCE_LEVELS, "observations.synthetic.assurance"
    )
    _validate_evidence_method(
        assurance, data["evidence_method"], "observations.synthetic"
    )
    _validate_status_assurance(status, assurance, "observations.synthetic")
    if _require_bool(
        data["backend_independent"], "observations.synthetic.backend_independent"
    ) is not True:
        raise InvalidRecord("observations.synthetic.backend_independent: must be true")
    if _require_bool(
        data["distinct_from_native_and_instrumented"],
        "observations.synthetic.distinct_from_native_and_instrumented",
    ) is not True:
        raise InvalidRecord(
            "observations.synthetic.distinct_from_native_and_instrumented: must be true"
        )
    flags = [
        _require_bool(data[key], f"observations.synthetic.{key}")
        for key in (
            "root_and_child_linkage_ok",
            "timestamp_precision_ns_ok",
            "allowlist_only_ok",
        )
    ]
    _require_duration_ms(
        data["probe_duration_ms"], "observations.synthetic.probe_duration_ms"
    )
    if status == "supported" and assurance == "verified" and not all(flags):
        raise InvalidRecord(
            "observations.synthetic: verified supported status requires all checks true"
        )


def _expected_fallback_strategy(
    level1_status: str, instrumented_status: str
) -> str:
    level1_ok = level1_status == "supported"
    inst_ok = instrumented_status == "supported"
    if level1_ok and inst_ok:
        return "standard_evidence_and_repo_instrumentation"
    if level1_ok:
        return "standard_evidence_only"
    if inst_ok:
        return "repo_instrumentation_only"
    return "none_available"


def _validate_fallback(
    fallback: object, instrumented_status: str, has_revision: bool
) -> None:
    data = _require_dict_keys(fallback, _FALLBACK_KEYS, "fallback")
    strategy = _require_enum(data["strategy"], FALLBACK_STRATEGIES, "fallback.strategy")
    level1 = _require_dict_keys(
        data["level_1_standard_evidence"],
        _LEVEL_1_KEYS,
        "fallback.level_1_standard_evidence",
    )
    status = _require_enum(
        level1["status"], CAPABILITY_STATES, "fallback.level_1_standard_evidence.status"
    )
    assurance = _require_enum(
        level1["assurance"],
        ASSURANCE_LEVELS,
        "fallback.level_1_standard_evidence.assurance",
    )
    _validate_evidence_method(
        assurance, level1["evidence_method"], "fallback.level_1_standard_evidence"
    )
    _validate_status_assurance(status, assurance, "fallback.level_1_standard_evidence")
    review_ok = _require_bool(
        level1["review_attempts_import_ok"],
        "fallback.level_1_standard_evidence.review_attempts_import_ok",
    )
    capture_ok = _require_bool(
        level1["first_capture_import_ok"],
        "fallback.level_1_standard_evidence.first_capture_import_ok",
    )
    git_ok = _require_bool(
        level1["git_revision_ok"],
        "fallback.level_1_standard_evidence.git_revision_ok",
    )
    if git_ok != has_revision:
        raise InvalidRecord(
            "fallback.level_1_standard_evidence.git_revision_ok: must match tested_revision presence"
        )
    if status == "supported" and assurance == "verified" and not (review_ok and capture_ok):
        raise InvalidRecord(
            "fallback.level_1_standard_evidence: verified supported status requires imports ok"
        )
    expected = _expected_fallback_strategy(status, instrumented_status)
    if strategy != expected:
        raise InvalidRecord(
            "fallback.strategy: does not match level_1_standard_evidence and instrumented status"
        )


def validate_record(record: object) -> dict:
    """Validate one capability record and return a deep copy, or raise InvalidRecord."""
    data = _require_dict_keys(record, _TOP_LEVEL_KEYS, "record")
    if type(data["schema_version"]) is not int or data["schema_version"] != SCHEMA_VERSION:
        raise InvalidRecord("schema_version: unsupported version")
    if data["record_type"] != RECORD_TYPE:
        raise InvalidRecord("record_type: invalid type")
    _require_enum(data["platform"], PLATFORMS, "platform")
    _require_time(data["captured_at"], "captured_at")
    rev = data["tested_revision"]
    if rev is not None and (type(rev) is not str or _SHA_RE.fullmatch(rev) is None):
        raise InvalidRecord("tested_revision: expected 40-character lowercase SHA or null")
    clean = _require_optional_bool(data["working_tree_clean"], "working_tree_clean")
    if rev is None and clean is not None:
        raise InvalidRecord("working_tree_clean: must be null when tested_revision is null")
    if _require_bool(data["backend_required"], "backend_required") is not False:
        raise InvalidRecord("backend_required: must be false")
    _validate_runtime(data["runtime"])
    _validate_signals(data["signals"])
    observations = _require_dict_keys(data["observations"], _OBSERVATION_KEYS, "observations")
    _validate_native(observations["native"])
    _validate_instrumented(observations["instrumented"])
    _validate_synthetic(observations["synthetic"])
    _validate_fallback(
        data["fallback"], observations["instrumented"]["status"], rev is not None
    )
    _require_code_list(data["gaps"], "gaps")
    _require_code_list(data["limitations"], "limitations")
    return copy.deepcopy(data)


_UPSTREAM_ISSUE_206 = "https://github.com/kuangche-james/uncharted-xo/issues/206"
_PROBE_LIMITATIONS = [
    "no_live_collector_or_backend_tested",
    "unobserved_native_fields_left_unknown",
    "env_values_not_inspected_for_privacy",
    "single_platform_runtime_probe_only",
]
_ALLOWED_SYNTHETIC_SPAN_ATTRS = frozenset(
    {"uncharted_xo.observation_kind", "uncharted_xo.scenario"}
)


def _format_utc(moment: datetime) -> str:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise InvalidRecord("captured_at: expected timezone-aware UTC datetime")
    utc = moment.astimezone(UTC)
    if utc.microsecond:
        return utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _minimal_child_env(environ: Mapping[str, str]) -> dict[str, str]:
    return {
        "LC_ALL": "C",
        "PATH": environ.get("PATH", os.defpath),
    }


def _default_distributions() -> Mapping[str, str]:
    found: dict[str, str] = {}
    for dist in importlib.metadata.distributions():
        raw_name = dist.metadata["Name"]
        if not raw_name:
            continue
        normalized = re.sub(r"[-_.]+", "-", raw_name).lower()
        if normalized in ALLOWED_PYTHON_PACKAGES and dist.version:
            found[normalized] = dist.version
    return found


def _safe_run(
    run_cmd: Callable[..., subprocess.CompletedProcess],
    cmd: list[str],
    *,
    env: Mapping[str, str],
    timeout: int,
) -> subprocess.CompletedProcess | None:
    try:
        return run_cmd(
            cmd,
            env=dict(env),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def _probe_git(
    repo_root: Path,
    run_cmd: Callable[..., subprocess.CompletedProcess],
    clean_env: Mapping[str, str],
) -> tuple[str | None, bool | None]:
    rev_proc = _safe_run(
        run_cmd,
        ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
        env=clean_env,
        timeout=10,
    )
    if rev_proc is None or rev_proc.returncode != 0:
        return None, None
    revision = (rev_proc.stdout or "").strip()
    if _SHA_RE.fullmatch(revision) is None:
        return None, None
    status_proc = _safe_run(
        run_cmd,
        ["git", "--no-optional-locks", "-C", str(repo_root), "status", "--porcelain"],
        env=clean_env,
        timeout=10,
    )
    if status_proc is None or status_proc.returncode != 0:
        return revision, None
    return revision, not bool((status_proc.stdout or "").strip())


def _probe_docker(
    docker_cli_present: bool,
    run_cmd: Callable[..., subprocess.CompletedProcess],
    clean_env: Mapping[str, str],
) -> tuple[bool, bool]:
    if not docker_cli_present:
        return False, False
    info_proc = _safe_run(
        run_cmd,
        ["docker", "info", "--format", "{{.ServerVersion}}"],
        env=clean_env,
        timeout=5,
    )
    daemon_ok = (
        info_proc is not None
        and info_proc.returncode == 0
        and bool((info_proc.stdout or "").strip())
    )
    compose_proc = _safe_run(
        run_cmd,
        ["docker", "compose", "version"],
        env=clean_env,
        timeout=5,
    )
    compose_ok = compose_proc is not None and compose_proc.returncode == 0
    return daemon_ok, compose_ok


def _import_sibling(module_name: str):
    evidence_dir = str(Path(__file__).resolve().parent)
    added = False
    if evidence_dir not in sys.path:
        sys.path.insert(0, evidence_dir)
        added = True
    try:
        return __import__(module_name)
    finally:
        if added and evidence_dir in sys.path:
            sys.path.remove(evidence_dir)


_SELF_TEST_ERRORS = (ImportError, OSError, ValueError)


def _self_test_level_1(git_revision_ok: bool) -> dict:
    review_ok = False
    capture_ok = False
    clock = datetime(2026, 12, 31, 0, 0, 0, tzinfo=UTC)
    captured_ts = clock.strftime("%Y-%m-%dT%H:%M:%SZ")
    expires_ts = (clock + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        review_mod = _import_sibling("review_attempts")
        sample = {
            "schema_version": 1,
            "event_id": str(uuid.uuid4()),
            "event_type": "review_attempt",
            "captured_at": captured_ts,
            "classification": "operational_metadata",
            "expires_at": expires_ts,
            "repository": "kuangche-james/uncharted-xo",
            "milestone": 7,
            "issue": 270,
            "pull_request": 1,
            "head_sha": "0" * 40,
            "assignment_id": str(uuid.uuid4()),
            "reviewer": "claude",
            "primary_author": "antigravity",
            "reviewer_contributed": False,
            "attempt_id": str(uuid.uuid4()),
            "attempt_number": 1,
            "retry_of": None,
            "trigger": "owner_started",
            "execution_ref": None,
            "session_id": None,
            "environment": "cloud_session",
            "operator_id": None,
            "model": None,
            "subscription_basis": "included",
            "started_at": captured_ts,
            "ended_at": None,
            "status": "pending",
            "major_findings": None,
            "minor_findings": None,
            "trivial_findings": None,
            "input_tokens": None,
            "cached_tokens": None,
            "output_tokens": None,
            "requests": None,
            "quota_resets_at": None,
            "provenance": {
                field: {
                    "assurance": "declared" if val is not None else "unknown",
                    "declared": val,
                    "method": None,
                    "reference": None,
                    "verified_at": None,
                }
                for field, val in (
                    ("head_sha", "0" * 40),
                    ("reviewer", "claude"),
                    ("primary_author", "antigravity"),
                    ("reviewer_contributed", False),
                    ("model", None),
                    ("subscription_basis", "included"),
                    ("status", "pending"),
                )
            },
        }
        serialized = review_mod.write_jsonl([sample])
        roundtripped = review_mod.read_jsonl(serialized)
        review_ok = roundtripped == [sample]
    except _SELF_TEST_ERRORS:
        review_ok = False
    try:
        capture_mod = _import_sibling("first_capture")
        captured: list[list[dict]] = []
        batch = [
            {
                "schema_version": 1,
                "event_id": str(uuid.uuid4()),
                "captured_at": captured_ts,
                "expires_at": expires_ts,
                "classification": "operational_metadata",
                "event_type": "review_attempt",
                "provenance": "declared",
                "outcome": "succeeded",
                "retry_count": 0,
                "tokens": None,
            }
        ]
        capture_ok = bool(
            capture_mod.capture(batch, now=clock, emit=captured.append)
            and len(captured) == 1
            and len(captured[0]) == 1
        )
    except _SELF_TEST_ERRORS:
        capture_ok = False
    both_ok = review_ok and capture_ok
    return {
        "status": "supported" if both_ok else "unsupported",
        "assurance": "verified",
        "evidence_method": "runtime_probe",
        "review_attempts_import_ok": review_ok,
        "first_capture_import_ok": capture_ok,
        "git_revision_ok": git_revision_ok,
    }


def _make_otlp_payload(spans: list[dict], observation_kind: str) -> dict:
    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        {
                            "key": "service.name",
                            "value": {"stringValue": "uncharted-xo-capability-probe"},
                        },
                        {
                            "key": "uncharted_xo.observation_kind",
                            "value": {"stringValue": observation_kind},
                        },
                    ]
                },
                "scopeSpans": [
                    {
                        "scope": {"name": "tools.evidence.trace_capabilities"},
                        "spans": spans,
                    }
                ],
            }
        ]
    }


def _self_test_instrumented() -> dict:
    mono_start = time.monotonic_ns()
    start_ns = time.time_ns()
    trace_id = uuid.uuid4().hex
    span_id = uuid.uuid4().hex[:16]
    end_ns = max(start_ns, time.time_ns())
    payload = _make_otlp_payload(
        [
            {
                "traceId": trace_id,
                "spanId": span_id,
                "name": "capability_probe.instrumented",
                "startTimeUnixNano": str(start_ns),
                "endTimeUnixNano": str(end_ns),
                "attributes": [
                    {
                        "key": "uncharted_xo.observation_kind",
                        "value": {"stringValue": "instrumented"},
                    }
                ],
            }
        ],
        "instrumented",
    )
    roundtrip_ok = False
    atomic_ok = False
    try:
        text = json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n"
        expected_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        with tempfile.TemporaryDirectory() as scratch:
            scratch_dir = Path(scratch)
            final_path = scratch_dir / "probe.otlp.json"
            _write_atomic_text(final_path, text)
            raw = final_path.read_bytes()
            leftovers = list(scratch_dir.glob("*.tmp"))
            atomic_ok = (
                not leftovers
                and final_path.exists()
                and hashlib.sha256(raw).hexdigest() == expected_sha
            )
            decoded = json.loads(raw.decode("utf-8"))
            span = decoded["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
            roundtrip_ok = (
                span["traceId"] == trace_id
                and span["spanId"] == span_id
                and int(span["endTimeUnixNano"]) >= int(span["startTimeUnixNano"])
            )
    except _SELF_TEST_ERRORS:
        roundtrip_ok = False
        atomic_ok = False
    mono_end = time.monotonic_ns()
    monotonic_ok = mono_end >= mono_start
    duration_ms = round(max(0, mono_end - mono_start) / 1_000_000, 3)
    all_ok = monotonic_ok and roundtrip_ok and atomic_ok
    return {
        "observation_kind": "instrumented",
        "status": "supported" if all_ok else "unsupported",
        "assurance": "verified",
        "evidence_method": "runtime_probe",
        "backend_independent": True,
        "monotonic_clock_ok": monotonic_ok,
        "local_otlp_json_roundtrip_ok": roundtrip_ok,
        "atomic_write_ok": atomic_ok,
        "probe_duration_ms": duration_ms,
    }


def _self_test_synthetic() -> dict:
    mono_start = time.monotonic_ns()
    root_start = time.time_ns()
    child_start = max(root_start, time.time_ns())
    child_end = max(child_start, time.time_ns())
    root_end = max(child_end, time.time_ns())
    trace_id = uuid.uuid4().hex
    root_id = uuid.uuid4().hex[:16]
    child_id = uuid.uuid4().hex[:16]
    while child_id == root_id:
        child_id = uuid.uuid4().hex[:16]
    attrs = [
        {
            "key": "uncharted_xo.observation_kind",
            "value": {"stringValue": "synthetic"},
        },
        {
            "key": "uncharted_xo.scenario",
            "value": {"stringValue": "capability_probe"},
        },
    ]
    payload = _make_otlp_payload(
        [
            {
                "traceId": trace_id,
                "spanId": root_id,
                "name": "capability_probe.synthetic_root",
                "startTimeUnixNano": str(root_start),
                "endTimeUnixNano": str(root_end),
                "attributes": attrs,
            },
            {
                "traceId": trace_id,
                "spanId": child_id,
                "parentSpanId": root_id,
                "name": "capability_probe.synthetic_child",
                "startTimeUnixNano": str(child_start),
                "endTimeUnixNano": str(child_end),
                "attributes": attrs,
            },
        ],
        "synthetic",
    )
    distinct_ok = False
    linkage_ok = False
    precision_ok = False
    allowlist_ok = False
    try:
        decoded = json.loads(json.dumps(payload, separators=(",", ":"), sort_keys=True))
        resource_span = decoded["resourceSpans"][0]
        resource_attrs = {
            attr["key"]: attr["value"].get("stringValue")
            for attr in resource_span["resource"]["attributes"]
        }
        spans = resource_span["scopeSpans"][0]["spans"]
        by_id = {span["spanId"]: span for span in spans}
        root = by_id[root_id]
        child = by_id[child_id]
        distinct_ok = resource_attrs.get("uncharted_xo.observation_kind") == "synthetic" and all(
            {
                attr["key"]: attr["value"].get("stringValue")
                for attr in span["attributes"]
            }.get("uncharted_xo.observation_kind")
            == "synthetic"
            for span in spans
        )
        linkage_ok = (
            len(spans) == 2
            and root["traceId"] == trace_id
            and child["traceId"] == trace_id
            and child.get("parentSpanId") == root_id
            and root_id != child_id
        )
        precision_ok = (
            int(root["startTimeUnixNano"]) == root_start
            and int(root["endTimeUnixNano"]) == root_end
            and int(child["startTimeUnixNano"]) == child_start
            and int(child["endTimeUnixNano"]) == child_end
            and root_start <= child_start <= child_end <= root_end
        )
        allowlist_ok = all(
            {attr["key"] for attr in span["attributes"]} <= _ALLOWED_SYNTHETIC_SPAN_ATTRS
            for span in spans
        )
    except _SELF_TEST_ERRORS:
        distinct_ok = False
        linkage_ok = False
        precision_ok = False
        allowlist_ok = False
    mono_end = time.monotonic_ns()
    duration_ms = round(max(0, mono_end - mono_start) / 1_000_000, 3)
    all_ok = distinct_ok and linkage_ok and precision_ok and allowlist_ok
    return {
        "observation_kind": "synthetic",
        "status": "supported" if all_ok else "unsupported",
        "assurance": "verified",
        "evidence_method": "runtime_probe",
        "backend_independent": True,
        "distinct_from_native_and_instrumented": distinct_ok,
        "root_and_child_linkage_ok": linkage_ok,
        "timestamp_precision_ns_ok": precision_ok,
        "allowlist_only_ok": allowlist_ok,
        "probe_duration_ms": duration_ms,
    }


def probe_environment(
    platform: str,
    *,
    repo_root: Path | None = None,
    now: datetime | None = None,
    environ: Mapping[str, str] | None = None,
    which: Callable[[str], str | None] | None = None,
    distributions: Callable[[], Mapping[str, str]] | None = None,
    run_cmd: Callable[..., subprocess.CompletedProcess] | None = None,
) -> dict:
    """Probe the current host offline and return a validated capability record.

    Inspects environment variable names only (except reading PATH to forward to
    child git/docker probes) and leaves unobserved native provider fields unknown.
    """
    _require_enum(platform, PLATFORMS, "platform")
    root = repo_root if repo_root is not None else Path(__file__).resolve().parents[2]
    captured_at = _format_utc(now if now is not None else datetime.now(UTC))
    env = os.environ if environ is None else environ
    child_env = _minimal_child_env(env)
    lookup = shutil.which if which is None else which
    dist_lookup = _default_distributions if distributions is None else distributions
    runner = subprocess.run if run_cmd is None else run_cmd

    env_names = frozenset(env.keys())
    otel_env = {name: (name in env_names) for name in ALLOWED_OTEL_ENV_VARS}
    platform_env = {name: (name in env_names) for name in ALLOWED_PLATFORM_ENV_MARKERS}
    tools_present = {name: lookup(name) is not None for name in ALLOWED_TOOLS}
    found_pkgs = dist_lookup()
    python_packages = {
        name: found_pkgs.get(name) for name in ALLOWED_PYTHON_PACKAGES
    }

    if tools_present["git"]:
        tested_revision, working_tree_clean = _probe_git(root, runner, child_env)
    else:
        tested_revision, working_tree_clean = None, None
    docker_cli = tools_present["docker"]
    docker_daemon, docker_compose = _probe_docker(docker_cli, runner, child_env)

    level1 = _self_test_level_1(tested_revision is not None)
    instrumented = _self_test_instrumented()
    synthetic = _self_test_synthetic()

    gaps = ["native_provider_spans_unobserved"]
    if not any(otel_env.values()):
        gaps.append("native_otlp_env_not_configured")
    if python_packages["opentelemetry-sdk"] is None:
        gaps.append("opentelemetry_sdk_not_installed")
    if not (tools_present["otelcol"] or tools_present["otelcol-contrib"]):
        gaps.append("otel_collector_not_installed")
    if not any(tools_present[name] for name in PLATFORM_CLIS[platform]):
        gaps.append("provider_cli_not_installed")
    if not docker_cli:
        gaps.append("docker_cli_not_installed")
    else:
        if not docker_daemon:
            gaps.append("docker_daemon_unavailable")
        if not docker_compose:
            gaps.append("docker_compose_unavailable")
    if tested_revision is None:
        gaps.append("git_revision_unavailable")
    if level1["status"] != "supported":
        gaps.append("level_1_standard_evidence_unavailable")
    if instrumented["status"] != "supported":
        gaps.append("repo_instrumentation_self_test_failed")
    if synthetic["status"] != "supported":
        gaps.append("synthetic_span_self_test_failed")

    strategy = _expected_fallback_strategy(level1["status"], instrumented["status"])
    record = {
        "schema_version": SCHEMA_VERSION,
        "record_type": RECORD_TYPE,
        "platform": platform,
        "captured_at": captured_at,
        "tested_revision": tested_revision,
        "working_tree_clean": working_tree_clean,
        "backend_required": False,
        "runtime": {
            "os": py_platform.system() or "unknown",
            "machine": py_platform.machine() or "unknown",
            "python_version": py_platform.python_version(),
            "docker_cli_present": docker_cli,
            "docker_daemon_reachable": docker_daemon,
            "docker_compose_present": docker_compose,
        },
        "signals": {
            "otel_env_present": otel_env,
            "platform_env_present": platform_env,
            "tools_present": tools_present,
            "python_packages": python_packages,
        },
        "observations": {
            "native": {
                "observation_kind": "native",
                "status": "unknown",
                "assurance": "unknown",
                "evidence_method": None,
                "backend_independent": True,
                "duration_inferred_from_wall_clock": False,
                "upstream_reference": _UPSTREAM_ISSUE_206,
                "fields": {
                    name: {"available": None, "assurance": "unknown"}
                    for name in NATIVE_FIELDS
                },
            },
            "instrumented": instrumented,
            "synthetic": synthetic,
        },
        "fallback": {
            "level_1_standard_evidence": level1,
            "strategy": strategy,
        },
        "gaps": gaps,
        "limitations": list(_PROBE_LIMITATIONS),
    }
    return validate_record(record)


def _fsync_dir(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_atomic_text(path: Path, text: str) -> None:
    target = Path(path)
    parent = target.parent
    missing_parents: list[Path] = []
    probe_dir = parent
    while not probe_dir.exists():
        missing_parents.append(probe_dir)
        if probe_dir == probe_dir.parent:
            break
        probe_dir = probe_dir.parent
    if missing_parents:
        parent.mkdir(parents=True, exist_ok=True)
    tmp_path = parent / f".{target.name}.{uuid.uuid4().hex}.tmp"
    encoded = text.encode("utf-8")
    try:
        with open(tmp_path, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    _fsync_dir(parent)
    for created in missing_parents:
        _fsync_dir(created.parent)


def write_record(path: Path, record: dict) -> None:
    """Validate and atomically write one capability record JSON file."""
    validated = validate_record(record)
    text = json.dumps(validated, indent=2, sort_keys=True) + "\n"
    _write_atomic_text(Path(path), text)


def _unique_keys(pairs: list[tuple[str, object]]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise InvalidRecord("duplicate JSON key")
    return obj


def _reject_constant(_token: str) -> None:
    raise InvalidRecord("non-standard JSON numeric constant")


def _load_one_record(file_path: Path) -> dict:
    try:
        fd = os.open(file_path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        raise InvalidRecord("not a regular file") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise InvalidRecord("not a regular file")
        if info.st_size > MAX_RECORD_BYTES:
            raise InvalidRecord("record exceeds maximum size")
        with os.fdopen(fd, "rb") as handle:
            fd = -1
            data = handle.read(MAX_RECORD_BYTES + 1)
    except InvalidRecord:
        raise
    except OSError as exc:
        raise InvalidRecord("file read failed") from exc
    finally:
        if fd >= 0:
            os.close(fd)
    if len(data) > MAX_RECORD_BYTES:
        raise InvalidRecord("record exceeds maximum size")
    try:
        raw = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InvalidRecord("invalid UTF-8 encoding") from exc
    try:
        parsed = json.loads(
            raw, object_pairs_hook=_unique_keys, parse_constant=_reject_constant
        )
    except InvalidRecord:
        raise
    except RecursionError as exc:
        raise InvalidRecord("JSON nesting too deep") from exc
    except (ValueError, TypeError, OverflowError) as exc:
        raise InvalidRecord("malformed JSON") from exc
    validated = validate_record(parsed)
    if file_path.stem != validated["platform"]:
        raise InvalidRecord("filename does not match platform")
    return validated


def load_inventory(directory: Path) -> InventoryResult:
    """Load all capability records in directory with per-file fault isolation."""
    folder = Path(directory)
    records: dict[str, dict] = {}
    errors: list[InventoryError] = []
    if folder.is_dir():
        for file_path in sorted(folder.glob("*.json")):
            if file_path.name.startswith("."):
                continue
            try:
                record = _load_one_record(file_path)
            except InvalidRecord as exc:
                errors.append(InventoryError(file_path.name, str(exc)))
                continue
            records[record["platform"]] = record
    missing = tuple(platform for platform in PLATFORMS if platform not in records)
    return InventoryResult(records=records, errors=errors, missing_platforms=missing)


_LIMITATION_TEXT = {
    "no_live_collector_or_backend_tested": (
        "No live OpenTelemetry Collector or backend was tested; this inventory covers "
        "local capability probing only."
    ),
    "unobserved_native_fields_left_unknown": (
        "All native provider telemetry fields without direct runtime proof remain "
        "explicitly unknown."
    ),
    "env_values_not_inspected_for_privacy": (
        "Non-`PATH` environment variable values were never read or stored; only presence "
        "booleans for allowlisted variable names are recorded (`PATH` is read solely to "
        "invoke `git` and `docker`)."
    ),
    "single_platform_runtime_probe_only": (
        "Each JSON record reflects a single point-in-time run in its own cloud "
        "environment; repeat runs, drift, outage, and quota behavior were not measured."
    ),
}
_COMMIT_URL_PREFIX = "https://github.com/kuangche-james/uncharted-xo/commit/"


def _short_rev(rev: str | None) -> str:
    return f"[`{rev[:7]}`]({_COMMIT_URL_PREFIX}{rev})" if rev else "`unknown`"


def _escape_md_cell(text: str) -> str:
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("`", "'").replace("\n", " ")


def _yes_no(value: bool) -> str:
    return "yes" if value else "no"


def _docker_cell(runtime: dict) -> str:
    if not runtime["docker_cli_present"]:
        return "CLI missing"
    daemon = "daemon up" if runtime["docker_daemon_reachable"] else "daemon down"
    compose = "compose ok" if runtime["docker_compose_present"] else "compose missing"
    return f"{daemon}, {compose}"


def render_markdown(inventory: InventoryResult) -> str:
    """Render a deterministic Markdown trace capability inventory report."""
    probed = len(inventory.records)
    total = len(PLATFORMS)
    if inventory.missing_platforms:
        pending_labels = ", ".join(
            PLATFORM_LABELS[p] for p in inventory.missing_platforms
        )
        coverage = f"**Coverage:** {probed} of {total} cloud environments probed; pending: {pending_labels}."
    else:
        coverage = f"**Coverage:** {probed} of {total} cloud environments probed."

    lines = [
        "# M7 · Trace Capability Inventory",
        "",
        (
            "[Issue #270](https://github.com/kuangche-james/uncharted-xo/issues/270) · "
            "[M7 spec #226](https://github.com/kuangche-james/uncharted-xo/issues/226) · "
            "[Upstream research #206](https://github.com/kuangche-james/uncharted-xo/issues/206) · "
            "[Validator & CLI](../../../tools/evidence/README.md#trace-capability-inventory)"
        ),
        "",
        coverage,
        "",
        "## Platform Capability Matrix",
        "",
        "| Platform | Record | Tested revision | Captured at (UTC) | Level 1 fallback | Level 2 instrumented | Synthetic spans | Level 3 native | Docker / Compose | Gaps |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for platform in PLATFORMS:
        label = PLATFORM_LABELS[platform]
        rec = inventory.records.get(platform)
        if rec is None:
            lines.append(
                f"| {label} | pending | — | — | unknown | unknown | unknown | unknown | unknown | pending live probe |"
            )
            continue
        obs = rec["observations"]
        fb = rec["fallback"]["level_1_standard_evidence"]
        lines.append(
            f"| {label} | probed | {_short_rev(rec['tested_revision'])} | "
            f"`{rec['captured_at']}` | "
            f"{fb['status']} ({fb['assurance']}) | "
            f"{obs['instrumented']['status']} ({obs['instrumented']['assurance']}) | "
            f"{obs['synthetic']['status']} ({obs['synthetic']['assurance']}) | "
            f"{obs['native']['status']} ({obs['native']['assurance']}) | "
            f"{_docker_cell(rec['runtime'])} | {len(rec['gaps'])} |"
        )

    lines.extend(
        [
            "",
            "## Observation Layer Separation",
            "",
            "| Layer | Kind | Backend required | What it proves | Boundary |",
            "| --- | --- | --- | --- | --- |",
            "| Level 1 standard evidence | `fallback` | no | Offline `review_attempts` and `first_capture` self-tests work without a collector. | Carries no provider spans or model timings; `first_capture` emits in memory only. |",
            "| Level 2 repository instrumentation | `instrumented` | no | Local monotonic clock, OTLP JSON serialization, and atomic temp-replace-fsync write work offline. | Measures repository-controlled steps only; never native model spans. |",
            "| Synthetic probe spans | `synthetic` | no | Dated root+child span linkage, nanosecond timestamp preservation, resource kind marking, and allowlist-only attributes round-trip locally in memory. | Proves pipeline shape only; never provider behavior, disk export, or spend. |",
            "| Level 3 native provider telemetry | `native` | no | Provider-emitted model/tool spans, token counts, and timings when directly verified at runtime. | Unobserved hosted fields remain explicitly `unknown` (`null`). Never inferred from wall-clock session duration. |",
            "",
            "## Per-Platform Capability Records",
        ]
    )

    for platform in PLATFORMS:
        label = PLATFORM_LABELS[platform]
        rec = inventory.records.get(platform)
        lines.extend(["", f"### {label} (`{platform}`)"])
        if rec is None:
            lines.extend(
                [
                    "",
                    "**Status:** Pending live probe in this cloud environment.",
                    "",
                    f"- Runtime fields: `unknown` (upstream source context in [#206]({_UPSTREAM_ISSUE_206}) is non-runtime only).",
                    "- Fallback until probed: Level 1 standard evidence contract (offline).",
                    f"- Probe command: `python3 -B tools/evidence/trace_capabilities.py probe --platform {platform} --output docs/evidence/m7/trace-capabilities/{platform}.json`",
                ]
            )
            continue

        rt = rec["runtime"]
        sig = rec["signals"]
        obs = rec["observations"]
        native = obs["native"]
        inst = obs["instrumented"]
        syn = obs["synthetic"]
        fb = rec["fallback"]
        clean_label = (
            "unknown"
            if rec["working_tree_clean"] is None
            else ("clean" if rec["working_tree_clean"] else "dirty")
        )
        otel_found = [k for k, v in sig["otel_env_present"].items() if v]
        platform_found = [k for k, v in sig["platform_env_present"].items() if v]
        tools_found = [k for k, v in sig["tools_present"].items() if v]
        pkgs_found = [
            f"`{k}=={v}`" for k, v in sig["python_packages"].items() if v is not None
        ]
        upstream_ref = native["upstream_reference"]
        upstream_cell = f"[{upstream_ref}]({upstream_ref})" if upstream_ref else "none"
        lines.extend(
            [
                "",
                f"- **Record file:** [`docs/evidence/m7/trace-capabilities/{platform}.json`](trace-capabilities/{platform}.json)",
                f"- **Tested revision:** {_short_rev(rec['tested_revision'])} (`working_tree`: {clean_label})",
                f"- **Captured at:** `{rec['captured_at']}`",
                f"- **Runtime:** `{rt['os']}` / `{rt['machine']}` / Python `{rt['python_version']}` / Docker: {_docker_cell(rt)}",
                f"- **Backend required:** `{str(rec['backend_required']).lower()}`",
                f"- **Fallback strategy:** `{fb['strategy']}` (Level 1: `{fb['level_1_standard_evidence']['status']}`, assurance `{fb['level_1_standard_evidence']['assurance']}`, method `{fb['level_1_standard_evidence']['evidence_method']}`)",
                f"- **Allowlisted OTEL env names present (values never read):** {', '.join(f'`{k}`' for k in otel_found) if otel_found else 'none'}",
                f"- **Allowlisted platform env markers present (values never read):** {', '.join(f'`{k}`' for k in platform_found) if platform_found else 'none'}",
                f"- **Allowlisted tools present:** {', '.join(f'`{k}`' for k in tools_found) if tools_found else 'none'}",
                f"- **Allowlisted Python packages:** {', '.join(pkgs_found) if pkgs_found else 'none'}",
                f"- **Instrumented self-test:** `{inst['status']}` (`{inst['assurance']}`, monotonic `{_yes_no(inst['monotonic_clock_ok'])}`, OTLP JSON round-trip `{_yes_no(inst['local_otlp_json_roundtrip_ok'])}`, atomic write `{_yes_no(inst['atomic_write_ok'])}`, duration `{inst['probe_duration_ms']} ms`)",
                f"- **Synthetic root+child self-test:** `{syn['status']}` (`{syn['assurance']}`, distinct `{_yes_no(syn['distinct_from_native_and_instrumented'])}`, linkage `{_yes_no(syn['root_and_child_linkage_ok'])}`, ns precision `{_yes_no(syn['timestamp_precision_ns_ok'])}`, allowlist only `{_yes_no(syn['allowlist_only_ok'])}`, duration `{syn['probe_duration_ms']} ms`)",
                f"- **Native provider telemetry:** `{native['status']}` (assurance `{native['assurance']}`, evidence method `{native['evidence_method'] or 'none'}`, wall-clock inference `{str(native['duration_inferred_from_wall_clock']).lower()}`, upstream context: {upstream_cell})",
                f"- **Recorded gaps:** {', '.join(f'`{g}`' for g in rec['gaps']) if rec['gaps'] else 'none'}",
                "",
                "| Native field | Available | Assurance |",
                "| --- | --- | --- |",
            ]
        )
        for field_name in NATIVE_FIELDS:
            entry = native["fields"][field_name]
            avail = "unknown" if entry["available"] is None else str(entry["available"]).lower()
            lines.append(f"| `{field_name}` | {avail} | `{entry['assurance']}` |")

    if inventory.errors:
        lines.extend(
            [
                "",
                "## Validation Errors",
                "",
                "| File | Reason |",
                "| --- | --- |",
            ]
        )
        for err in inventory.errors:
            lines.append(
                f"| `{_escape_md_cell(err.filename)}` | {_escape_md_cell(err.reason)} |"
            )

    limitations_seen: list[str] = []
    for platform in PLATFORMS:
        rec = inventory.records.get(platform)
        if rec is None:
            continue
        for code in rec["limitations"]:
            if code not in limitations_seen:
                limitations_seen.append(code)
    if not limitations_seen:
        limitations_seen = list(_PROBE_LIMITATIONS)

    lines.extend(
        [
            "",
            "## Repeat the Check",
            "",
            "Run on a clean checkout of the target revision in each cloud environment (`--allow-partial` is only for incremental collection before all three records exist):",
            "",
            "```bash",
            "python3 -B tools/evidence/trace_capabilities.py probe --platform <platform> --output docs/evidence/m7/trace-capabilities/<platform>.json",
            "python3 -B tools/evidence/trace_capabilities.py render docs/evidence/m7/trace-capabilities --output docs/evidence/m7/trace-capabilities.md",
            "python3 -B tools/evidence/trace_capabilities.py check --allow-partial docs/evidence/m7/trace-capabilities",
            "python3 -B tools/evidence/trace_capabilities.py check docs/evidence/m7/trace-capabilities",
            "python3 -B -m unittest discover -s tools/evidence -v",
            "```",
            "",
            "## Limitations",
            "",
        ]
    )
    for code in limitations_seen:
        desc = _LIMITATION_TEXT.get(code, code)
        lines.append(f"- `{code}`: {desc}")
    lines.extend(
        [
            "- **Interpreter scope:** Python version and package presence reflect the interpreter running the probe, not necessarily `analytics/.venv`.",
            "- **Docker readiness:** `docker info` and `docker compose version` do not prove container execution, image pulls, networking, CPU/memory, or disk capacity (left to [#272](https://github.com/kuangche-james/uncharted-xo/issues/272)).",
            "- **No active native probe:** No provider-CLI or live-session telemetry capture was attempted, even where `claude` or `codex` CLIs are installed; native fields stay `unknown` until directly verified in [#271](https://github.com/kuangche-james/uncharted-xo/issues/271)+.",
            "- **Platform label provenance:** When no allowlisted platform env marker is present (for example `codex_cloud`), platform identity is caller-declared via `--platform`.",
            "- **Standard-field bundle scope:** Per-platform inventory of full #226 bundle metadata (`identity`, `role`, `issue`, `PR`, `GitHub references`, `tests`, `review outcomes`) and disk-exported OTLP bundles is deferred to [#271](https://github.com/kuangche-james/uncharted-xo/issues/271); CI and unit-test verification links live on [#270](https://github.com/kuangche-james/uncharted-xo/issues/270) and the corresponding PR.",
            "",
        ]
    )
    return "\n".join(lines)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Offline trace capability inventory and validator (#270)."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    probe_cmd = sub.add_parser(
        "probe", help="Probe the current cloud environment offline."
    )
    probe_cmd.add_argument("--platform", required=True, choices=PLATFORMS)
    probe_cmd.add_argument("--repo", type=Path, default=None)
    probe_cmd.add_argument("--output", type=Path, default=None)

    check_cmd = sub.add_parser(
        "check", help="Validate all capability records in a directory."
    )
    check_cmd.add_argument("directory", type=Path)
    check_cmd.add_argument(
        "--allow-partial",
        action="store_true",
        help="Exit 0 when at least one valid record exists and no file fails validation.",
    )

    render_cmd = sub.add_parser(
        "render", help="Render the Markdown inventory from a directory of records."
    )
    render_cmd.add_argument("directory", type=Path)
    render_cmd.add_argument("--output", type=Path, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "probe":
        record = probe_environment(args.platform, repo_root=args.repo)
        if args.output is not None:
            write_record(args.output, record)
        else:
            sys.stdout.write(json.dumps(record, indent=2, sort_keys=True) + "\n")
        return 0

    inventory = load_inventory(args.directory)
    if args.command == "check":
        failed = False
        for err in inventory.errors:
            sys.stderr.write(f"{err.filename}: {err.reason}\n")
            failed = True
        if not inventory.records:
            sys.stderr.write("no valid capability records found\n")
            failed = True
        if not args.allow_partial and inventory.missing_platforms:
            missing_list = ", ".join(inventory.missing_platforms)
            sys.stderr.write(f"missing platforms: {missing_list}\n")
            failed = True
        if failed:
            return 1
        sys.stdout.write(
            f"OK: {len(inventory.records)} of {len(PLATFORMS)} platforms valid\n"
        )
        return 0

    # Refuse missing directories or errored batches so render never overwrites a good report.
    if not args.directory.is_dir():
        sys.stderr.write("inventory directory not found\n")
        return 1
    if inventory.errors:
        for err in inventory.errors:
            sys.stderr.write(f"{err.filename}: {err.reason}\n")
        return 1
    markdown = render_markdown(inventory)
    if args.output is not None:
        _write_atomic_text(args.output, markdown)
    else:
        sys.stdout.write(markdown)
    return 0


if __name__ == "__main__":
    sys.exit(main())
