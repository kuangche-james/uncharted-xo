"""Exercise capture-time expiry and clean recovery using disposable synthetic traces."""

import json
import shutil
import signal
import tempfile
import time
from contextlib import ExitStack
from http.client import HTTPException
from pathlib import Path
from subprocess import SubprocessError

if __package__:
    from . import trace_bundle, trace_replay
else:
    import trace_bundle, trace_replay

DAY = 86_400 * trace_bundle.NS
check = trace_replay.check
Jaeger = trace_replay.Jaeger


class Gap(ValueError):
    """Only record positions, never payloads or upstream errors, may leave the trial."""

    def __init__(self, state, records=(), *, observation=None):
        super().__init__(", ".join(records))
        self.result = {"state": state}
        if observation:
            self.result["observation"] = observation
        if records:
            self.result["records"] = records


def _trace_id(resource):
    return resource["scopeSpans"][0]["spans"][0]["traceId"]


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
        with ExitStack() as rollback:
            folder = Path(tempfile.mkdtemp(dir=self.root))
            rollback.callback(shutil.rmtree, folder)
            path = folder / "bundle"
            receipt = trace_bundle.capture(
                path, platform=self.platform, revision=self.revision, captured_ns=self.now_ns,
            )
            _, payload = trace_bundle.verified_batch(path, now_ns=self.now_ns)
            trace = _trace_id(json.loads(payload)["resourceSpans"][0])
            lifetime = 7 * DAY if diagnostic else trace_bundle.LIFETIME
            self._copies[trace] = (folder, receipt, self.now_ns + lifetime)
            rollback.pop_all()
        return trace

    def advance(self, now_ns, *, revoked=(), erased=()):
        if type(now_ns) is not int or now_ns < self.now_ns:
            raise ValueError("invalid clock")
        excluded = set(revoked).union(erased)
        self.now_ns = now_ns
        # Remember the whole exclusion set before attempting any deletion.
        self._pending.update(
            trace for trace, (_, _, deadline) in self._copies.items()
            if now_ns >= deadline or trace in excluded
        )
        for trace in sorted(self._pending):
            folder, _, _ = self._copies[trace]
            shutil.rmtree(folder)
            del self._copies[trace]
            self._pending.remove(trace)

    def inventory(self):
        if self._pending:
            raise ValueError("incomplete removal")
        batches, bad = {}, []
        for i, (trace, (folder, receipt, _)) in enumerate(self._copies.items(), 1):
            try:
                verified, payload = trace_bundle.verified_batch(folder / "bundle", now_ns=self.now_ns)
            except ValueError:
                bad.append(f"bundle {i}")
                continue
            if verified != receipt:
                bad.append(f"bundle {i}")
            else:
                batches[trace] = verified, payload
        # A partial inventory could make a lost trace look deliberately excluded.
        if bad:
            raise Gap("failed", bad)
        return batches


def _compare(expected, observed):
    if not isinstance(observed, list):
        raise Gap("unverifiable")
    count = len(expected)
    spans = events = 0
    bad = []
    for position, resource in enumerate(observed, 1):
        try:
            trace = _trace_id(resource)
            _, payload = expected[trace]
            result = trace_replay.reconcile(payload, {"resourceSpans": [resource]})
        except (KeyError, IndexError, TypeError, ValueError):
            bad.append(f"resource {position}")
            continue
        if result["state"] != "verified":
            bad.append(f"resource {position}")
            continue
        del expected[trace]
        spans += len(resource["scopeSpans"][0]["spans"])
        events += len(result["history"])
    if bad or expected:
        observation = None
        if count != len(observed):
            observation = f"expected {count} traces, read {len(observed)} resources"
        raise Gap("partial", bad, observation=observation)
    return {"traces": len(observed), "spans": spans, "events": events}


def _read(query, stage):
    try:
        return query()
    except TimeoutError:
        raise Gap("unverifiable", observation=f"{stage} timed out") from None
    except trace_replay.UnexpectedService:
        raise Gap("partial") from None
    except (OSError, ValueError, HTTPException):
        raise Gap("unverifiable") from None


def restore(source, destination, *, previous):
    """Compare the entire new store with the verified, eligible inventory."""
    instance = destination.instance
    if (not isinstance(instance, str) or not instance.strip() or instance == previous
            or destination.ledger or not _read(destination.empty, "empty store check")):
        raise ValueError("expected a fresh, empty destination")
    expected = source.inventory()
    key = instance, destination.namespace

    def check_current():
        if (destination.instance, destination.namespace) != key or source.inventory() != expected:
            raise ValueError("destination or inventory changed")

    for receipt, payload in expected.values():
        check_current()
        batch = trace_replay.prepare_batch(receipt, payload, destination)
        trace_replay.reserve(destination, batch, batch[1]["span_ids"])
        destination.submit(payload)
    check_current()
    try:
        observed = _read(destination.read_all, "inventory read")
        check_current()
        counts = _compare(expected, observed)
    except Gap as error:
        for row in destination.ledger:
            row["state"] = error.result["state"]
        raise
    for row in destination.ledger:
        row["state"] = "verified"
    return counts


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
    except Gap as error:
        result = error.result
    except (OSError, ValueError, RuntimeError, SubprocessError, HTTPException, ImportError, StopIteration):
        result = {"state": "failed"}
    print(json.dumps(result, sort_keys=True))
    return 0 if result["state"] == "verified" else 1


if __name__ == "__main__":
    raise SystemExit(main())
