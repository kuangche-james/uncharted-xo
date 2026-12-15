"""Headless smoke tests for the Marimo Workbench (`analytics/src/analytics/workbench.py`)."""

from __future__ import annotations

import ast
from datetime import timedelta
from pathlib import Path

import altair as alt
import polars as pl
import pytest

from analytics import workbench
from analytics.engine import PulseConfig, PulseEngine
from conftest import FIXTURES_DIR, T0, DownSource

WORKBENCH_SOURCE = Path(workbench.__file__).read_text(encoding="utf-8")


def captured_data(tmp_path: Path, snapshots: int, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fixture-filled data folder the Workbench is pointed at, with no Omarchy theme."""
    data_dir = tmp_path / "data"
    engine = PulseEngine.from_fixtures(data_dir, fixtures_dir=FIXTURES_DIR, clock=lambda: T0)
    for minute in range(snapshots):
        engine.capture_snapshot(now=T0 + timedelta(minutes=minute))
    monkeypatch.setenv("TAIPEI_PULSE_DATA_DIR", str(data_dir))
    return data_dir


def test_snapshot_one_runs_clean_and_shows_the_collecting_history_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured_data(tmp_path, snapshots=1, monkeypatch=monkeypatch)

    _, defs = workbench.app.run()

    assert defs["view"].snapshot_count == 1
    assert defs["view"].entities.height == 72
    assert "Collecting history" in defs["trend_panel"].text


def fallback_data(tmp_path: Path, snapshots: int, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A data folder whose every Layer fell back to the fixtures, for the Workbench."""
    data_dir = tmp_path / "data"
    config = PulseConfig(data_dir=data_dir, fixtures_dir=FIXTURES_DIR)
    engine = PulseEngine.open(config=config, source=DownSource(), clock=lambda: T0)
    for minute in range(snapshots):
        engine.capture_snapshot(now=T0 + timedelta(minutes=minute))
    engine.close()
    monkeypatch.setenv("TAIPEI_PULSE_DATA_DIR", str(data_dir))
    return data_dir


def test_fallback_captures_keep_the_workbench_collecting_live_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fallback_data(tmp_path, snapshots=3, monkeypatch=monkeypatch)

    _, defs = workbench.app.run()

    assert "0 of 3 live Pulse Snapshots" in defs["trend_panel"].text


def test_the_header_names_each_layer_not_from_its_primary_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fallback_data(tmp_path, snapshots=1, monkeypatch=monkeypatch)

    _, defs = workbench.app.run()

    assert defs["view"].layer_origins == dict.fromkeys(("YouBike", "Parking", "AirBox"), "fixture")
    assert (
        "Degraded Layers: YouBike (fixture) · Parking (fixture) · AirBox (fixture)"
        in defs["header"].text
    )


def test_the_header_names_no_degraded_layer_when_every_layer_is_from_its_primary_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured_data(tmp_path, snapshots=1, monkeypatch=monkeypatch)

    _, defs = workbench.app.run()

    assert "Degraded" not in defs["header"].text


def test_snapshot_three_runs_clean_and_shows_the_trend_chart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured_data(tmp_path, snapshots=3, monkeypatch=monkeypatch)

    _, defs = workbench.app.run()

    assert defs["view"].snapshot_count == 3
    assert isinstance(defs["trend_panel"], alt.TopLevelMixin)


def test_opening_the_workbench_leaves_the_surface_state_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = captured_data(tmp_path, snapshots=1, monkeypatch=monkeypatch)
    state_path = data_dir / "surface_state.json"
    saved = state_path.read_bytes()

    workbench.app.run()

    assert state_path.read_bytes() == saved


def test_the_workbench_styles_its_charts_with_the_theme_palette(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured_data(tmp_path, snapshots=1, monkeypatch=monkeypatch)

    _, defs = workbench.app.run()

    assert alt.theme.active == f"omarchy-{defs['view'].palette.name}"


@pytest.mark.parametrize(
    "raw_access", ["scan_parquet", "read_parquet", "tomllib", "colors.toml", "read_json"]
)
def test_the_workbench_reads_data_only_through_pulse_engine(raw_access: str) -> None:
    assert raw_access not in WORKBENCH_SOURCE


def test_the_workbench_imports_nothing_from_transforms() -> None:
    imported = set()
    for node in ast.walk(ast.parse(WORKBENCH_SOURCE)):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported |= {f"{node.module}.{alias.name}" for alias in node.names}
    assert not {name for name in imported if "transforms" in name}
    assert "transforms" not in WORKBENCH_SOURCE  # also catches dynamic imports


BRUSHED = pl.DataFrame({"entity_id": ["500101001", "500101002"], "lat": [25.04, 25.05]})
NOTHING_BRUSHED = BRUSHED.clear()


@pytest.mark.parametrize("selections", [{}, {"select_interval": {}}])
def test_no_brush_on_the_map_selects_everything(selections: dict) -> None:
    assert workbench.brushed_entity_ids(selections, NOTHING_BRUSHED) is None


def test_a_brush_over_an_empty_area_selects_nothing() -> None:
    brush = {"select_interval": {"lon": [121.46, 121.47], "lat": [24.96, 24.97]}}

    assert workbench.brushed_entity_ids(brush, NOTHING_BRUSHED) == []


def test_a_brush_selects_the_entities_it_covers() -> None:
    brush = {"select_interval": {"lon": [121.50, 121.55], "lat": [25.03, 25.06]}}

    assert workbench.brushed_entity_ids(brush, BRUSHED) == ["500101001", "500101002"]


def test_the_header_promises_the_brush_filters_only_the_bar_chart_and_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured_data(tmp_path, snapshots=3, monkeypatch=monkeypatch)

    _, defs = workbench.app.run()

    assert "brush the map to filter the bar chart and table below" in defs["header"].text
