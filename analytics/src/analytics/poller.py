"""`python -m analytics.poller`: capture a Pulse Snapshot every 60 seconds.

    python -m analytics.poller                     # live feeds, forever
    python -m analytics.poller --fixtures --once   # one offline capture
    python -m analytics.poller --backfill-demo 12  # demo only: 12 synthetic earlier snapshots
"""

from __future__ import annotations

import argparse
import logging
import math
import os
import time
from collections.abc import Sequence
from pathlib import Path

from analytics.engine import (
    PulseConfig,
    PulseEngine,
    SnapshotReport,
    WriterLockedError,
    run_poller,
)

LOG = logging.getLogger("analytics.poller")


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        if args.fixtures:
            engine = PulseEngine.from_fixtures(args.data_dir)
        else:
            engine = PulseEngine.open(config=PulseConfig(data_dir=args.data_dir))
    except WriterLockedError as error:
        LOG.error("%s", error)
        return 1
    # Only this first capture carries the demo backfill; the loop captures authentic data only.
    try:
        print(_summary(engine.capture_snapshot(backfill_demo=args.backfill_demo)), flush=True)
    except RuntimeError as error:
        LOG.error("Pulse Snapshot skipped: %s", error)
        if args.backfill_demo:
            LOG.warning("--backfill-demo %d dropped with the failed capture", args.backfill_demo)
        if args.once:
            return 1
    if args.once:
        return 0
    try:
        # The first capture just happened, so the loop starts one interval later.
        time.sleep(args.interval)
        run_poller(engine, interval_seconds=args.interval)
    except KeyboardInterrupt:
        pass
    return 0


def _summary(report: SnapshotReport) -> str:
    layers = " ".join(
        f"{layer}={report.entity_counts[layer]}({origin})"
        for layer, origin in report.origins.items()
    )
    return (
        f"{report.captured_at.isoformat()} snapshots={report.snapshot_count} {layers} "
        f"{report.polars_ms:.1f} ms"
    )


def _non_negative(text: str) -> int:
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError(f"must be >= 0, got {value}")
    return value


def _positive_seconds(text: str) -> float:
    value = float(text)
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError(f"must be a finite number of seconds > 0, got {text}")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m analytics.poller", description="Capture a Pulse Snapshot every 60 seconds."
    )
    parser.add_argument("--once", action="store_true", help="capture one Pulse Snapshot and exit")
    parser.add_argument(
        "--fixtures", action="store_true", help="read the committed fixtures instead of live feeds"
    )
    parser.add_argument(
        "--backfill-demo",
        type=_non_negative,
        default=0,
        metavar="N",
        help="demo only: add N synthetic snapshots before the first real one (flagged is_synthetic)",
    )
    parser.add_argument(
        "--interval", type=_positive_seconds, default=60.0, help="seconds between captures"
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path(os.environ.get("TAIPEI_PULSE_DATA_DIR", "data")),
        help="where Parquet and state files live (default: $TAIPEI_PULSE_DATA_DIR, else data)",
    )
    return parser


if __name__ == "__main__":
    raise SystemExit(main())
