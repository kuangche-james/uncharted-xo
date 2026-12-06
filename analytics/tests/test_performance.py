"""Performance targets from issue #3, measured as the best of several runs."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from analytics.engine import PulseCockpit

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"
T0 = datetime(2026, 12, 6, 8, 0, tzinfo=UTC)
SNAPSHOTS_PER_DAY = 24 * 60  # the 60s poller over the full 24h retention window


def best_ms(action: Callable[[], object], runs: int = 5) -> float:
    timings = []
    for _ in range(runs):
        started = time.perf_counter()
        action()
        timings.append((time.perf_counter() - started) * 1000)
    return min(timings)


@pytest.fixture
def day_of_snapshots(tmp_path: Path) -> PulseCockpit:
    """A cockpit whose Parquet holds a full 24h of one-minute Pulse Snapshots."""
    cockpit = PulseCockpit.from_fixtures(
        tmp_path / "data",
        fixtures_dir=FIXTURES_DIR,
        theme_path=tmp_path / "none.toml",
        clock=lambda: T0,
    )
    cockpit.capture_snapshot()
    pulse_path, _ = cockpit.watch_paths
    one = pl.scan_parquet(pulse_path).collect(engine="streaming")
    day = pl.concat(
        one.with_columns(pl.col("captured_at") - timedelta(minutes=minute))
        for minute in range(SNAPSHOTS_PER_DAY)
    )
    day.write_parquet(pulse_path)
    return cockpit


def test_hud_readout_over_a_full_24h_window_takes_under_100ms(
    day_of_snapshots: PulseCockpit,
) -> None:
    assert day_of_snapshots.hud_readout().snapshot_count == SNAPSHOTS_PER_DAY

    assert best_ms(day_of_snapshots.hud_readout) < 100


def test_set_state_takes_under_5ms(day_of_snapshots: PulseCockpit) -> None:
    districts = iter(["大安區", "信義區"] * 5)

    assert best_ms(lambda: day_of_snapshots.set_state(district=next(districts))) < 5
