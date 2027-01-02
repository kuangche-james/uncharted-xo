"""PulseEngine.workbench_view: what the Marimo Workbench reads."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import polars as pl
import pytest

from analytics.engine import PulseConfig, PulseEngine
from analytics.transforms import summarize_district_pulses
from conftest import FIXTURES_DIR, GRUVBOX_TOML, T0, DownSource


@pytest.fixture
def engine(tmp_path: Path) -> PulseEngine:
    return PulseEngine.from_fixtures(
        tmp_path / "data",
        fixtures_dir=FIXTURES_DIR,
        clock=lambda: T0,
    )


def test_the_view_is_safe_before_the_first_pulse_snapshot(engine: PulseEngine) -> None:
    view = engine.workbench_view()

    assert (view.captured_at, view.snapshot_count, view.history) == (None, 0, None)
    # Nothing is captured yet, so nothing is degraded: the same as GET /kpi.
    assert view.degraded_layers == ()
    assert view.layer_origins == dict.fromkeys(("YouBike", "Parking", "AirBox"), "empty")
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


def test_history_waits_for_three_live_pulse_snapshots(tmp_path: Path) -> None:
    config = PulseConfig(data_dir=tmp_path / "data", fixtures_dir=FIXTURES_DIR)
    engine = PulseEngine.open(config=config, source=DownSource(), clock=lambda: T0)
    for minute in range(3):
        engine.capture_snapshot(now=T0 + timedelta(minutes=minute))

    view = engine.workbench_view()

    assert (view.snapshot_count, view.live_snapshot_count, view.history) == (3, 0, None)


def anomaly_scores(district_pulses: pl.DataFrame) -> dict[str, float]:
    return dict(district_pulses.select("district", "spatial_anomaly").iter_rows())


def test_brushed_entities_narrow_the_view_but_keep_citywide_scores(engine: PulseEngine) -> None:
    engine.capture_snapshot()
    citywide = engine.workbench_view()
    first_by_district = citywide.entities.group_by("district").agg(
        entity_id=pl.col("entity_id").min()
    )
    picks = first_by_district.sort("district").head(2)
    brushed_ids = picks["entity_id"].to_list()

    view = engine.workbench_view(brushed_ids=brushed_ids)

    assert sorted(view.entities["entity_id"]) == sorted(brushed_ids)
    assert sorted(view.district_pulses["district"]) == sorted(picks["district"])
    # Scores come from all twelve Districts before the brush applies. Polars adds floats in any
    # order across its threads, so two reads of one snapshot can differ in the last digits (#434).
    citywide_scores = anomaly_scores(citywide.district_pulses)
    expected = {
        district: pytest.approx(citywide_scores[district], rel=0, abs=1e-9)
        for district in picks["district"]
    }
    assert anomaly_scores(view.district_pulses) == expected
    # The same comparison catches scores worked out from the brushed Districts alone.
    brushed_only = pl.scan_parquet(engine.watch_paths[0]).filter(
        pl.col("district").is_in(picks["district"].to_list())
    )
    recomputed = anomaly_scores(summarize_district_pulses(brushed_only, active_layer="YouBike"))
    for district, score in expected.items():
        assert recomputed[district] != score


def test_an_empty_brush_selects_nothing(engine: PulseEngine) -> None:
    engine.capture_snapshot()

    view = engine.workbench_view(brushed_ids=[])

    assert (view.entities.height, view.district_pulses.height) == (0, 0)


def test_zooming_out_to_all_districts_leaves_the_surface_state_untouched(
    engine: PulseEngine,
) -> None:
    engine.capture_snapshot()
    engine.set_state(district="中正區")
    _, state_path = engine.watch_paths
    saved = state_path.read_bytes()

    view = engine.workbench_view(all_districts=True)

    assert view.entities.height == 72
    assert view.district_pulses.height == 12
    assert view.state.district == "中正區"  # the saved selection the HUD still follows
    assert state_path.read_bytes() == saved
    assert engine.workbench_view().entities["district"].unique().to_list() == ["中正區"]


def test_the_view_follows_surface_state_changes_made_by_another_engine(tmp_path: Path) -> None:
    theme_file = tmp_path / "theme" / "colors.toml"

    hud = PulseEngine.from_fixtures(  # e.g. the Writer behind the HUD
        tmp_path / "data", fixtures_dir=FIXTURES_DIR, theme_path=theme_file, clock=lambda: T0
    )
    workbench = PulseEngine.open(
        config=PulseConfig(data_dir=tmp_path / "data", theme_path=theme_file),
        clock=lambda: T0,
        read_only=True,
    )

    hud.set_state(district="大安區", layer="AirBox")
    theme_file.parent.mkdir()
    theme_file.write_text(GRUVBOX_TOML, encoding="utf-8")
    hud.set_state(reload_theme=True)

    view = workbench.workbench_view()
    assert (view.state.district, view.state.layer) == ("大安區", "AirBox")
    assert view.state.theme_version == hud.hud_readout().state.theme_version
    assert view.palette.background == "#282828"


def test_a_read_only_engine_never_writes_the_surface_state(tmp_path: Path) -> None:
    writer = PulseEngine.from_fixtures(tmp_path / "data", fixtures_dir=FIXTURES_DIR)
    writer.set_state(district="中正區")
    _, state_path = writer.watch_paths
    saved = state_path.read_bytes()

    reader = PulseEngine.open(
        config=PulseConfig(data_dir=tmp_path / "data"),
        read_only=True,
    )

    assert state_path.read_bytes() == saved
    assert reader.workbench_view().state.district == "中正區"
    assert state_path.read_bytes() == saved


def test_a_read_only_engine_on_an_empty_folder_writes_nothing(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"

    reader = PulseEngine.open(config=PulseConfig(data_dir=data_dir), read_only=True)

    assert reader.workbench_view().snapshot_count == 0
    assert not data_dir.exists()


@pytest.mark.parametrize(
    "write",
    [
        lambda engine: engine.capture_snapshot(),
        lambda engine: engine.set_state(district="大安區"),
        lambda engine: engine.set_state(reload_theme=True),
    ],
    ids=["capture", "filter", "theme-reload"],
)
def test_a_read_only_engine_refuses_writes(tmp_path: Path, write: object) -> None:
    reader = PulseEngine.open(
        config=PulseConfig(data_dir=tmp_path / "data"),
        read_only=True,
    )

    with pytest.raises(RuntimeError, match="read-only"):
        write(reader)  # type: ignore[operator]

    assert not (tmp_path / "data").exists()


def test_the_view_recovers_the_theme_once_colors_toml_becomes_readable(tmp_path: Path) -> None:
    theme_file = tmp_path / "theme" / "colors.toml"
    config = PulseConfig(data_dir=tmp_path / "data", theme_path=theme_file)
    PulseEngine.from_fixtures(tmp_path / "data", fixtures_dir=FIXTURES_DIR, theme_path=theme_file)
    reader = PulseEngine.open(config=config, read_only=True)
    assert reader.workbench_view().palette.is_fallback is True  # colors.toml unreadable

    theme_file.parent.mkdir()
    theme_file.write_text(GRUVBOX_TOML, encoding="utf-8")  # repaired, no theme_version bump

    assert reader.workbench_view().palette.background == "#282828"


def test_the_view_names_the_active_layers_metrics_and_chart_titles(engine: PulseEngine) -> None:
    engine.set_state(layer="Parking")

    view = engine.workbench_view()

    display = view.layer_display
    assert (display.entity_metric, display.entity_title) == (
        "parking_saturation",
        "Parking Saturation",
    )
    assert (display.district_metric, display.district_title) == (
        "parking_saturation",
        "Parking Saturation",
    )
    engine.set_state(layer="AirBox")
    display = engine.workbench_view().layer_display
    assert (display.entity_title, display.district_title) == (
        "PM2.5 (µg/m³)",
        "Average PM2.5 (µg/m³)",
    )


def test_the_view_carries_taipeis_map_bounds(engine: PulseEngine) -> None:
    assert engine.workbench_view().map_bounds == ((24.95, 25.22), (121.45, 121.67))
