"""Exercise capture-time expiry and clean recovery using disposable synthetic traces."""

import json
import signal
import time
from subprocess import SubprocessError
from http.client import HTTPException
import shutil
import tempfile
from pathlib import Path

if __package__:
    from . import trace_bundle, trace_replay
else:
    import trace_bundle, trace_replay

DAY = 86_400 * trace_bundle.NS
check = trace_replay.check
Jaeger = trace_replay.Jaeger


class Retention:
    """A private, single-writer set of synthetic bundles on a controlled clock."""

    def __init__(self, root, platform, revision, now_ns):
        self.root = root
        self.platform = platform
        self.revision = revision
        self.now_ns = now_ns
        self._copies = {}
        self._pending = set()

    def capture(self, *, diagnostic=False):
        # Only the shorter lifetime is simulated. Never collect diagnostic content.
        folder = Path(tempfile.mkdtemp(dir=self.root))
        path = folder / "bundle"
        receipt = trace_bundle.capture(
            path, platform=self.platform, revision=self.revision, captured_ns=self.now_ns,
        )
        _, payload = trace_bundle.verified_batch(path, now_ns=self.now_ns)
        trace = json.loads(payload)["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["traceId"]
        lifetime = 7 * DAY if diagnostic else trace_bundle.LIFETIME
        self._copies[trace] = (folder, receipt, self.now_ns + lifetime)
        return trace

    def advance(self, now_ns, *, revoked=(), erased=()):
        if type(now_ns) is not int or now_ns < self.now_ns:
            raise ValueError("invalid clock")
        self.now_ns = now_ns
        # Remember the whole exclusion set before attempting any deletion.
        self._pending.update(
            trace for trace, (_, _, deadline) in self._copies.items()
            if now_ns >= deadline or trace in revoked or trace in erased
        )
        for trace in sorted(self._pending):
            folder, _, _ = self._copies[trace]
            shutil.rmtree(folder)
            del self._copies[trace]
            self._pending.remove(trace)

    def inventory(self):
        if self._pending:
            raise ValueError("incomplete removal")
        batches = {}
        for trace, (folder, receipt, _) in self._copies.items():
            verified, payload = trace_bundle.verified_batch(folder / "bundle", now_ns=self.now_ns)
            if verified != receipt:
                raise ValueError("changed bundle")
            batches[trace] = payload
        return batches


def restore(source, destination, *, previous):
    """Compare the entire new store with the verified, eligible inventory."""
    instance = destination.instance
    if not isinstance(instance, str) or not instance.strip() or instance == previous or not destination.empty():
        raise ValueError("expected a fresh, empty destination")
    expected = source.inventory()
    for payload in expected.values():
        if destination.instance != instance or source.inventory() != expected:
            raise ValueError("destination or inventory changed")
        destination.submit(payload)
    if source.inventory() != expected:
        raise ValueError("inventory changed before readback")
    observed = destination.read_all()
    # A partial read cannot prove that excluded traces stayed out of the new store.
    if (destination.instance != instance or source.inventory() != expected
            or not isinstance(observed, list) or len(observed) != len(expected)):
        raise ValueError("destination or inventory changed")
    spans = events = 0
    for position, resource in enumerate(observed, 1):
        try:
            rows = resource["scopeSpans"][0]["spans"]
            payload = expected.pop(rows[0]["traceId"])
            result = trace_replay.reconcile(payload, {"resourceSpans": [resource]})
        except (KeyError, IndexError, TypeError, ValueError):
            raise ValueError(f"invalid resource {position}") from None
        if result["state"] != "verified":
            raise ValueError(f"readback mismatch at resource {position}")
        spans += len(rows)
        events += len(result["history"])
    return {"traces": len(observed), "spans": spans, "events": events}


def demonstrate(binary, platform, revision):
    with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="xo-rebuild-") as root:
        start = time.time_ns() - DAY
        source = Retention(root, platform, revision, start)
        diagnostic = source.capture(diagnostic=True)
        old = source.capture()
        source.advance(start + DAY)
        revoked = source.capture()
        erased = source.capture()
        keep = source.capture()

        def run(previous):
            def exercise(ingest, query, writer, reader):
                store = Jaeger(ingest, query, writer, reader)
                counts = restore(source, store, previous=previous)
                return dict(counts, instance=store.instance)

            return check.run(binary, exercise=exercise)

        original = run(None)
        previous = original.pop("instance")
        # The first process and its disposable store are gone. Advance only
        # the fixture clock while neither deployment is running.
        remaining = {diagnostic, old, revoked, erased, keep}
        removed = {}
        for reason, trace, days, exclusions in (
            ("diagnostic", diagnostic, 7, {}),
            ("revoked", revoked, 8, {"revoked": {revoked}}),
            ("erased", erased, 9, {"erased": {erased}}),
            ("telemetry", old, 30, {}),
        ):
            now = start + days * DAY
            source.advance(now - 1)
            if set(source.inventory()) != remaining:
                raise ValueError("premature exclusion")
            source.advance(now, **exclusions)
            remaining.remove(trace)
            if set(source.inventory()) != remaining or len(list(Path(root).iterdir())) != len(remaining):
                raise ValueError("incomplete exclusion")
            removed[reason] = 1
        rebuilt = run(previous)
        rebuilt.pop("instance")
    return dict(state="verified", platform=platform, tested_revision=revision,
                original=original, rebuilt=rebuilt, removed=removed)


def main(argv=None):
    parser = trace_replay.Command(description=__doc__)
    parser.add_argument("--jaeger", required=True, type=Path)
    parser.add_argument("--platform", required=True, choices=trace_bundle.PLATFORMS)
    parser.add_argument("--revision", required=True)
    try:
        args = parser.parse_args(argv)
        for sig in check.SIGNALS:
            signal.signal(sig, check.interrupted)
        result = demonstrate(args.jaeger.resolve(), args.platform, args.revision)
    except (OSError, ValueError, RuntimeError, SubprocessError, HTTPException, ImportError, StopIteration):
        result = {"state": "failed"}
    print(json.dumps(result, sort_keys=True))
    return 0 if result["state"] == "verified" else 1


if __name__ == "__main__":
    raise SystemExit(main())
