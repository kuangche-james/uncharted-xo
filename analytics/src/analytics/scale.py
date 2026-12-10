"""Scratch live-scale data: a full synthetic 24h window built from one real Pulse Snapshot.

Used by the offline performance test and the M2 gate report script to time the readouts at
live station counts without waiting 24h. It writes only into a scratch folder, never `data/`.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import polars as pl

from analytics.engine import PULSE_FILENAME, publish_pulse
from analytics.transforms import newest_snapshot


def build_scale_folder(
    source: Path,
    scratch_dir: Path,
    *,
    snapshots: int = 24 * 60,
    spacing: timedelta = timedelta(seconds=60),
    entity_multiplier: int = 1,
) -> Path:
    """Write `scratch_dir/taipei_pulse.parquet`: the newest Pulse Snapshot in `source` plus
    `snapshots - 1` copies of it, `spacing` apart, before it, each labelled `is_synthetic`.

    `entity_multiplier=N` also adds N - 1 synthetic copies of every Entity to each snapshot,
    with distinct entity_ids, to stand in for a larger city.

    Raises FileExistsError, before reading anything, if `scratch_dir` already holds a Pulse
    file, so it can never overwrite the real `data/`.
    """
    target = scratch_dir / PULSE_FILENAME
    if target.exists():
        raise FileExistsError(f"{target} exists; build_scale_folder needs a fresh scratch folder")
    newest = newest_snapshot(pl.scan_parquet(source)).collect()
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
        newest.with_columns(pl.col("captured_at") - spacing * k, is_synthetic=pl.lit(True))
        for k in reversed(range(1, snapshots))
    ]
    pulse = pl.concat([*copies, newest])
    scratch_dir.mkdir(parents=True, exist_ok=True)
    publish_pulse(pulse, target)
    return target
