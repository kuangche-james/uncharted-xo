"""Scratch live-scale data: a full synthetic 24h window built from one real Pulse Snapshot.

Used by the offline performance test and the M2 gate report script to time the readouts at
live station counts without waiting 24h. It writes only into a scratch folder, never `data/`.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import polars as pl

from analytics.engine import PULSE_FILENAME, pinned_scan, publish_pulse
from analytics.transforms import newest_snapshot

SNAPSHOT_SPACING = timedelta(seconds=60)


def build_scale_folder(
    source: Path,
    scratch_dir: Path,
    *,
    snapshots: int = 24 * 60,
    entity_multiplier: int = 1,
) -> Path:
    """Write `scratch_dir/taipei_pulse.parquet`: the newest Pulse Snapshot in `source` plus
    `snapshots - 1` copies of it, one minute apart (the poller's interval), before it, each labelled `is_synthetic`.

    `entity_multiplier=N` also adds N - 1 synthetic copies of every Entity to each snapshot,
    with distinct entity_ids, to stand in for a larger city.

    Raises FileExistsError, before reading anything, unless `scratch_dir` is new or empty, so
    it never overwrites a `data/` an engine has opened. Callers still pass a path separate
    from `data/`: an empty `data/` that no engine has opened yet is accepted.
    """
    if snapshots < 1:
        raise ValueError(f"snapshots must be >= 1, got {snapshots}")
    if scratch_dir.exists() and any(scratch_dir.iterdir()):
        raise FileExistsError(f"{scratch_dir} is not empty; build_scale_folder needs a fresh one")
    with pinned_scan(source) as stored:  # `source` may be live data/, mid-publish
        newest = newest_snapshot(stored).collect(engine="streaming")
    newest = pl.concat(
        [
            newest,
            *(
                newest.with_columns(
                    pl.col("entity_id") + f"#{copy}", is_synthetic=pl.lit(True)
                )
                for copy in range(1, entity_multiplier)
            ),
        ]
    )
    copies = [
        newest.with_columns(pl.col("captured_at") - SNAPSHOT_SPACING * k, is_synthetic=pl.lit(True))
        for k in reversed(range(1, snapshots))
    ]
    pulse = pl.concat([*copies, newest])
    scratch_dir.mkdir(parents=True, exist_ok=True)
    target = scratch_dir / PULSE_FILENAME
    publish_pulse(pulse, target)
    return target
