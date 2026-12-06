"""PulseEngine.workbench_view: what the Marimo Workbench reads."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from analytics.engine import PulseEngine

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"
T0 = datetime(2026, 12, 6, 8, 0, tzinfo=UTC)


@pytest.fixture
def engine(tmp_path: Path) -> PulseEngine:
    return PulseEngine.from_fixtures(
        tmp_path / "data",
        fixtures_dir=FIXTURES_DIR,
        theme_path=tmp_path / "no-theme" / "colors.toml",
        clock=lambda: T0,
    )


def test_the_view_is_safe_before_the_first_pulse_snapshot(engine: PulseEngine) -> None:
    view = engine.workbench_view()

    assert (view.captured_at, view.snapshot_count, view.history) == (None, 0, None)
    assert view.entities.height == 0
    assert view.district_pulses.height == 0
    assert view.palette.is_fallback is True


def test_snapshot_one_shows_every_district_for_the_default_youbike_layer(
    engine: PulseEngine,
) -> None:
    engine.capture_snapshot()

    view = engine.workbench_view()

    assert (view.captured_at, view.snapshot_count) == (T0, 1)
    assert view.entities.height == 72  # Bike Stations in the fixture
    assert view.district_pulses.height == 12
    assert view.history is None  # collecting history below 3 snapshots


def test_the_view_follows_the_surface_state_layer_and_district(engine: PulseEngine) -> None:
    engine.capture_snapshot()
    engine.set_state(district="中正區", layer="Parking")

    view = engine.workbench_view()

    assert view.state.district == "中正區"
    assert sorted(view.entities["entity_id"]) == ["TPE0011", "TPE0047", "TPE0085", "TPE0107"]
    assert view.district_pulses["district"].to_list() == ["中正區"]
    assert view.district_pulses["parking_saturation"].item() == pytest.approx(726 / 799)


def test_history_appears_at_the_third_pulse_snapshot(engine: PulseEngine) -> None:
    engine.capture_snapshot(now=T0)
    engine.capture_snapshot(now=T0 + timedelta(minutes=1))
    assert engine.workbench_view().history is None

    engine.capture_snapshot(now=T0 + timedelta(minutes=2))

    history = engine.workbench_view().history
    assert history is not None
    assert history["captured_at"].to_list() == [T0 + timedelta(minutes=m) for m in range(3)]
