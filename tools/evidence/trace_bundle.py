"""Offline, synthetic review and follow-up for #271. No provider or collector."""

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

if __package__:
    from .trace_capabilities import PLATFORMS
else:
    from trace_capabilities import PLATFORMS


SCENARIOS = ("completed", "outage", "quota")
NS = 1_000_000_000
LIFETIME = 30 * 86400 * NS
REPO = "kuangche-james/uncharted-xo"


def _line(record):
    return (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _spans(trace_id, captured_ns):
    # Synthetic source clock. Keep sub-microsecond detail through OTLP JSON.
    start = captured_ns - 20_000_001
    root, child = (
        {
            "name": name,
            "traceId": trace_id,
            "spanId": uuid.uuid5(uuid.UUID(trace_id), name).hex[:16],
            "startTimeUnixNano": str(begin),
            "endTimeUnixNano": str(end),
        }
        for name, begin, end in (
            ("review", start, captured_ns),
            ("follow_up", start + 5_000_003, captured_ns - 1),
        )
    )
    child["parentSpanId"] = root["spanId"]
    return [root, child]


def _inventory(spans):
    return {
        "trace_count": 1,
        "span_count": len(spans),
        "spans": [
            {
                "trace_id": span["traceId"],
                "span_id": span["spanId"],
                "parent_span_id": span.get("parentSpanId"),
                "start_ns": span["startTimeUnixNano"],
                "end_ns": span["endTimeUnixNano"],
            }
            for span in spans
        ],
    }


def _utc(ns):
    seconds, fraction = divmod(ns, NS)
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%S") + f".{fraction:09d}Z"


def _attributes(values):
    return [
        {"key": "uncharted_xo." + key, "value": {"stringValue": str(value)}}
        for key, value in values.items() if value is not None
    ]


def _history(spans, reviewer, scenario):
    """A published finding, superseded verification and retry on the new head."""
    root, child = spans
    namespace = uuid.UUID(root["traceId"])
    events = []
    root["events"], child["events"] = [], []
    before, after = "a" * 40, "b" * 40  # Synthetic PR heads, distinct from the tool revision.

    def emit(kind, head, attempt, **links):
        span = root if not events else child
        index = len(events)
        event_id = uuid.uuid5(namespace, f"event-{index}").hex
        timestamp = int(span["startTimeUnixNano"]) + index * 1_000_001
        row = {
            "schema_version": 1,
            "event_id": event_id,
            "event_type": kind,
            "time_ns": str(timestamp),
            "trace_id": span["traceId"],
            "span_id": span["spanId"],
            "observation_kind": "synthetic",
            "repository": REPO,
            "pr": 300,
            "head_sha": head,
            "reviewer": reviewer,
            "assignment_id": uuid.uuid5(namespace, head).hex,
            "attempt_id": uuid.uuid5(namespace, attempt).hex,
            "policy_version": "synthetic-v1",
            "finding_id": events[0]["event_id"] if events else event_id,
            "previous_event_id": events[-1]["event_id"] if events else None,
            **links,
        }
        events.append(row)
        span["events"].append({
            "name": kind, "timeUnixNano": str(timestamp), "attributes": _attributes(row),
        })
        return row

    finding = emit("finding", before, "review", github_ref="pull_request_review/81",
                   outcome="completed")
    emit("reply", before, "review", github_ref="issue_comment/82")
    old = emit("verification_requested", before, "old")
    emit("push", before, "old", new_head_sha=after)
    emit("stale", before, "old", invalidates=finding["event_id"])
    emit("cancelled", before, "old", request_id=old["event_id"], reason="superseded",
         outcome="cancelled")
    request = emit("verification_requested", after, "new")
    link = {"request_id": request["event_id"]}
    outage = emit("provider_unavailable", after, "new", **link, outcome="failed",
                  reason="provider_outage")
    if scenario == "outage":
        return events
    link["retry_of"] = outage["attempt_id"]
    emit("retry", after, "retry", **link)
    if scenario == "quota":
        emit("quota_stop", after, "retry", **link, outcome="stopped", reason="quota_exhausted")
    else:
        emit("verified", after, "retry", **link, outcome="completed", reason="fixed", tests="passed")
    return events


def _files(platform, revision, scenario, trace_id, captured_ns):
    if not (
        type(platform) is str and platform in PLATFORMS
        and type(scenario) is str and scenario in SCENARIOS
        and type(revision) is str and re.fullmatch("[0-9a-f]{40}", revision)
        and revision != "0" * 40
        and isinstance(trace_id, str)
        and re.fullmatch("[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}", trace_id)
        and 20_000_001 < captured_ns < 2**64 - LIFETIME
    ):
        raise ValueError("invalid synthetic capture parameters")
    manifest = {
        "schema_version": 1,
        "bundle_id": trace_id,
        "observation_kind": "synthetic",
        "classification": "operational_metadata",
        "platform": platform,
        "tested_revision": revision,
        "repository": REPO,
        "milestone": 7,
        "issue": 271,
        "captured_at": _utc(captured_ns),
        "captured_ns": str(captured_ns),
        "expires_at": _utc(captured_ns + LIFETIME),
        "submitted_at": None,
        "ingested_at": None,
        "replayed_at": None,
    }
    identity = {
        "agent": platform.split("_")[0],
        "role": "reviewer",
        "environment": platform,
        "assurance": "declared",
        "session_id": uuid.uuid5(uuid.UUID(trace_id), "session").hex,
        "execution_id": trace_id,
    }
    coverage = {
        "synthetic": "available",
        "instrumented": "not_collected",
        "native": "unknown",
        "model": None,
        "input_tokens": None,
        "cached_tokens": None,
        "output_tokens": None,
        "cost_usd": None,
        "model_duration_ns": None,
    }
    spans = _spans(trace_id, captured_ns)
    events = _history(spans, identity["agent"], scenario)
    manifest.update(
        scenario=scenario,
        event_count=len(events),
        unresolved_requests=[] if scenario == "completed" else [events[-1]["request_id"]],
    )
    resource = {
        "resource": {"attributes": _attributes({
            "observation_kind": "synthetic",
            "platform": platform,
            "tested_revision": revision,
            "issue": manifest["issue"],
            "milestone": manifest["milestone"],
            "scenario": scenario,
            "role": identity["role"],
            "execution_id": identity["execution_id"],
            "session_id": identity["session_id"],
            "assurance": identity["assurance"],
        })},
        "scopeSpans": [{"scope": {"name": "uncharted_xo.review", "version": "1"}, "spans": spans}],
    }
    return {
        "manifest.json": _line(manifest),
        "events.jsonl": b"".join(map(_line, events)),
        "identity.json": _line(identity),
        "coverage.json": _line(coverage),
        "traces.otlp.jsonl": _line({"resourceSpans": [resource]}),
        "replay.json": _line(_inventory(spans)),
    }


def _checksums(files):
    return "".join(
        f"{hashlib.sha256(files[name]).hexdigest()}  {name}\n"
        for name in sorted(files)
    ).encode()


def _read_bundle(path):
    names = {
        "manifest.json", "identity.json", "coverage.json", "events.jsonl",
        "traces.otlp.jsonl", "replay.json", "checksums.sha256",
    }
    limit = 1_048_576
    files = {}
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.name not in names or entry.name in files:
                    raise ValueError("unexpected file")
                flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                fd = os.open(entry.name, flags, dir_fd=directory)
                try:
                    if not stat.S_ISREG(os.fstat(fd).st_mode):
                        raise ValueError("expected regular file")
                    with os.fdopen(fd, "rb", closefd=False) as stream:
                        data = stream.read(limit + 1)
                finally:
                    os.close(fd)
                if len(data) > limit:
                    raise ValueError("bundle file exceeds size limit")
                files[entry.name] = data
    finally:
        os.close(directory)
    if files.keys() != names:
        raise ValueError("incomplete bundle")
    return files


def verify(path, *, now_ns=None):
    """Verify an offline bundle and return a metadata-only receipt."""
    receipt, _ = verified_batch(path, now_ns=now_ns)
    return receipt


def verified_batch(path, *, now_ns=None):
    """Return the receipt and the exact OTLP bytes checked in the same read."""
    try:
        files = _read_bundle(Path(path))
    except OSError:
        raise ValueError("cannot read bundle files") from None
    checksums = files.pop("checksums.sha256")
    if checksums != _checksums(files):
        raise ValueError("checksum mismatch")
    # V1 is a closed synthetic fixture. Regenerate every allowed byte from its
    # seed, including nested OTLP attributes, before trusting any receipt field.
    try:
        manifest = json.loads(files["manifest.json"])
        expected = _files(
            manifest["platform"], manifest["tested_revision"], manifest["scenario"],
            manifest["bundle_id"], int(manifest["captured_ns"]),
        )
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError, OSError):
        raise ValueError("invalid manifest") from None
    if files != expected:
        raise ValueError("not a canonical synthetic review bundle")
    captured = int(manifest["captured_ns"])
    now = time.time_ns() if now_ns is None else now_ns
    if not captured <= now < captured + LIFETIME:
        raise ValueError("future or expired bundle")
    return {
        "checksums_sha256": hashlib.sha256(checksums).hexdigest(),
        "tested_revision": manifest["tested_revision"],
        "platform": manifest["platform"],
        "scenario": manifest["scenario"],
        "captured_at": manifest["captured_at"],
        "event_count": manifest["event_count"],
        "span_count": json.loads(files["replay.json"])["span_count"],
    }, files["traces.otlp.jsonl"]


def capture(path, *, platform, revision, scenario="completed", captured_ns=None):
    """Publish once into a new directory and return this capture's verified receipt."""
    now = time.time_ns()
    captured_ns = now if captured_ns is None else captured_ns
    if type(captured_ns) is not int or not now - LIFETIME < captured_ns <= now:
        raise ValueError("future or expired capture")
    files = _files(platform, revision, scenario, uuid.uuid4().hex, captured_ns)
    files["checksums.sha256"] = _checksums(files)
    path = Path(path)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        stage = Path(tmp)
        for name, data in files.items():
            with (stage / name).open("xb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
        _sync_directory(stage)
        # mkdir reserves even an empty destination without replacement. Link
        # finalized files with checksums last. An interruption leaves a gap
        # that verify rejects. Cleanup owns only the private staging directory.
        path.mkdir(mode=0o700)
        directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for name in files:
                os.link(stage / name, name, dst_dir_fd=directory)
            os.fsync(directory)
        finally:
            os.close(directory)
        _sync_directory(path.parent)
    receipt = verify(path)
    if receipt["checksums_sha256"] != hashlib.sha256(files["checksums.sha256"]).hexdigest():
        raise ValueError("bundle changed during capture")
    return receipt


def _sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid arguments. See trace_bundle.py --help.\n")


def main(argv=None):
    parser = _Parser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("capture", help="write and check a new synthetic bundle")
    export.add_argument("--platform", choices=PLATFORMS, required=True)
    export.add_argument("--revision", required=True, help="full tested Git SHA")
    export.add_argument("--scenario", choices=SCENARIOS, default="completed")
    export.add_argument("--output", type=Path, required=True)
    check = commands.add_parser("check", help="verify one saved bundle without contacting a backend")
    check.add_argument("output", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "capture":
            receipt = capture(
                args.output, platform=args.platform, revision=args.revision, scenario=args.scenario,
            )
        else:
            receipt = verify(args.output)
    except FileExistsError:
        sys.exit("Output exists. Choose a new directory.")
    except (ValueError, OSError):
        sys.exit("Bundle unavailable or invalid. Check inputs, permissions, integrity and expiry.")
    print(json.dumps(receipt, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
