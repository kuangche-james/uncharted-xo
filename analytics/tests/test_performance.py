"""Performance targets from issues #3 and #16, measured as the best of several runs."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import polars as pl
import pytest

from analytics.engine import PulseConfig, PulseEngine
from analytics.scale import build_scale_folder
from conftest import FIXTURES_DIR, T0

SNAPSHOTS_PER_DAY = 24 * 60  # the 60s poller over the full 24h retention window
LIVE_SCALE = 20  # live Taipei has about 20x the fixture's Entities (1,400+ Bike Stations)


def best_ms(action: Callable[[], object], runs: int = 5) -> float:
    timings = []
    for _ in range(runs):
        started = time.perf_counter()
        action()
        timings.append((time.perf_counter() - started) * 1000)
    return min(timings)


@pytest.fixture
def day_of_snapshots(tmp_path: Path) -> PulseEngine:
    """An engine whose Parquet holds a full 24h of one-minute Pulse Snapshots."""
    engine = PulseEngine.from_fixtures(
        tmp_path / "data",
        fixtures_dir=FIXTURES_DIR,
        clock=lambda: T0,
    )
    engine.capture_snapshot()
    pulse_path, _ = engine.watch_paths
    one = pl.scan_parquet(pulse_path).collect(engine="streaming")
    day = pl.concat(
        one.with_columns(pl.col("captured_at") - timedelta(minutes=minute))
        for minute in range(SNAPSHOTS_PER_DAY)
    )
    day.write_parquet(pulse_path)
    return engine


def test_hud_readout_over_a_full_24h_window_takes_under_100ms(
    day_of_snapshots: PulseEngine,
) -> None:
    assert day_of_snapshots.hud_readout().snapshot_count == SNAPSHOTS_PER_DAY

    assert best_ms(day_of_snapshots.hud_readout) < 100


def test_set_state_takes_under_5ms(day_of_snapshots: PulseEngine) -> None:
    districts = iter(["大安區", "信義區"] * 5)

    assert best_ms(lambda: day_of_snapshots.set_state(district=next(districts))) < 5


@pytest.fixture
def live_scale_day(day_of_snapshots: PulseEngine, tmp_path: Path) -> PulseEngine:
    """A reader over 24h of one-minute Pulse Snapshots at about 20x the fixture's Entities."""
    pulse_path, _ = day_of_snapshots.watch_paths
    scratch = tmp_path / "scratch"
    build_scale_folder(pulse_path, scratch, entity_multiplier=LIVE_SCALE)
    return PulseEngine.open(config=PulseConfig(data_dir=scratch), read_only=True)


def test_hud_readout_at_live_scale_takes_under_100ms(live_scale_day: PulseEngine) -> None:
    assert live_scale_day.hud_readout().snapshot_count == SNAPSHOTS_PER_DAY

    assert best_ms(live_scale_day.hud_readout) < 100


def test_workbench_view_at_live_scale_takes_under_100ms(live_scale_day: PulseEngine) -> None:
    assert live_scale_day.workbench_view().history is not None

    assert best_ms(live_scale_day.workbench_view) < 100


def test_brushed_workbench_view_at_live_scale_takes_under_100ms(
    live_scale_day: PulseEngine,
) -> None:
    brushed = live_scale_day.workbench_view().entities["entity_id"].head(200).to_list()

    assert best_ms(lambda: live_scale_day.workbench_view(brushed_ids=brushed)) < 100
