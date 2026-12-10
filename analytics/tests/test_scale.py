"""The scratch live-scale folder: a full synthetic 24h built from one real Pulse Snapshot."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import polars as pl
import pytest

from analytics.engine import PulseConfig, PulseEngine
from analytics.scale import build_scale_folder
from conftest import FIXTURES_DIR, T0

FIXTURE_ENTITIES = 72 + 47 + 40  # Bike Stations, Parking Lots, Air Sensors


@pytest.fixture
def live_data(tmp_path: Path) -> Path:
    """A real data folder holding one captured Pulse Snapshot at T0."""
    data_dir = tmp_path / "data"
    PulseEngine.from_fixtures(data_dir, fixtures_dir=FIXTURES_DIR, clock=lambda: T0).capture_snapshot()
    return data_dir


def test_builds_a_day_of_one_minute_snapshots_ending_at_the_real_one(
    live_data: Path, tmp_path: Path
) -> None:
    scratch = tmp_path / "scratch"

    build_scale_folder(live_data / "taipei_pulse.parquet", scratch, snapshots=1440)

    pulse = pl.read_parquet(scratch / "taipei_pulse.parquet")
    times = pulse["captured_at"].unique().sort()
    assert times.len() == 1440
    assert times.max() == T0
    assert times.min() == T0 - timedelta(minutes=1439)
    assert pulse.height == 1440 * FIXTURE_ENTITIES


def test_labels_every_copy_synthetic_and_keeps_the_real_snapshot_as_captured(
    live_data: Path, tmp_path: Path
) -> None:
    scratch = tmp_path / "scratch"

    build_scale_folder(live_data / "taipei_pulse.parquet", scratch, snapshots=3)

    pulse = pl.read_parquet(scratch / "taipei_pulse.parquet")
    real = pl.read_parquet(live_data / "taipei_pulse.parquet")
    newest = pulse.filter(pl.col("captured_at") == T0)
    assert newest.sort("entity_id").equals(real.sort("entity_id"))
    assert pulse.filter(pl.col("captured_at") < T0)["is_synthetic"].all()


def test_entity_multiplier_adds_synthetic_entities_to_every_snapshot(
    live_data: Path, tmp_path: Path
) -> None:
    scratch = tmp_path / "scratch"

    build_scale_folder(live_data / "taipei_pulse.parquet", scratch, snapshots=2, entity_multiplier=20)

    newest = pl.read_parquet(scratch / "taipei_pulse.parquet").filter(pl.col("captured_at") == T0)
    assert newest.height == 20 * FIXTURE_ENTITIES
    assert newest["entity_id"].n_unique() == 20 * FIXTURE_ENTITIES
    assert newest["is_synthetic"].sum() == 19 * FIXTURE_ENTITIES


def test_a_reader_opened_on_the_scratch_folder_sees_the_full_window(
    live_data: Path, tmp_path: Path
) -> None:
    scratch = tmp_path / "scratch"
    build_scale_folder(live_data / "taipei_pulse.parquet", scratch, snapshots=1440)

    reader = PulseEngine.open(config=PulseConfig(data_dir=scratch), read_only=True)

    assert reader.hud_readout().snapshot_count == 1440


def test_refuses_a_folder_that_already_holds_a_pulse_file(live_data: Path) -> None:
    real = live_data / "taipei_pulse.parquet"
    before = real.read_bytes()

    with pytest.raises(FileExistsError):
        build_scale_folder(real, live_data, snapshots=3)

    assert real.read_bytes() == before


def test_refuses_a_data_folder_before_its_first_capture(tmp_path: Path, live_data: Path) -> None:
    fresh = tmp_path / "fresh"
    PulseEngine.from_fixtures(fresh, fixtures_dir=FIXTURES_DIR, clock=lambda: T0)

    with pytest.raises(FileExistsError):
        build_scale_folder(live_data / "taipei_pulse.parquet", fresh, snapshots=3)

    assert not (fresh / "taipei_pulse.parquet").exists()


def test_refuses_a_window_of_no_snapshots(live_data: Path, tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        build_scale_folder(live_data / "taipei_pulse.parquet", tmp_path / "scratch", snapshots=0)
