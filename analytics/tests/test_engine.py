"""PulseEngine: Pulse Snapshots, Surface State, and the HUD readout."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from analytics.engine import PulseEngine

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"
T0 = datetime(2026, 12, 6, 8, 0, tzinfo=UTC)


class Clock:
    """Injected clock the tests advance by hand."""

    def __init__(self, now: datetime = T0) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, delta: timedelta) -> None:
        self.now += delta


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def engine(tmp_path: Path, clock: Clock) -> PulseEngine:
    return PulseEngine.from_fixtures(
        tmp_path / "data",
        fixtures_dir=FIXTURES_DIR,
        theme_path=tmp_path / "no-theme" / "colors.toml",
        clock=clock,
    )


def test_snapshot_one_ranks_districts_from_the_youbike_fixture(engine: PulseEngine) -> None:
    report = engine.capture_snapshot()
    hud = engine.hud_readout()

    assert report.snapshot_count == 1
    assert report.entity_counts == {"YouBike": 72}
    assert hud.captured_at == T0
    assert hud.citywide_bikes == 936
    assert len(hud.top_districts) == 8
    assert hud.top_districts[0].district == "中正區"
    assert hud.top_districts[0].rebalancing_urgency == pytest.approx(2 / 3)
    assert hud.top_districts[0].spatial_anomaly > 0


def test_hud_readout_is_safe_before_the_first_pulse_snapshot(engine: PulseEngine) -> None:
    hud = engine.hud_readout()

    assert hud.snapshot_count == 0
    assert hud.captured_at is None
    assert hud.citywide_bikes == 0
    assert hud.top_districts == ()


def test_pulse_snapshots_older_than_24h_before_the_newest_are_pruned(
    engine: PulseEngine, clock: Clock
) -> None:
    engine.capture_snapshot()
    clock.advance(timedelta(hours=23))
    assert engine.capture_snapshot().snapshot_count == 2

    clock.advance(timedelta(hours=2))
    report = engine.capture_snapshot()

    assert report.snapshot_count == 2
    assert engine.hud_readout().snapshot_count == 2


def test_surface_state_starts_citywide_and_persists_a_district_selection(
    tmp_path: Path, engine: PulseEngine, clock: Clock
) -> None:
    initial = engine.hud_readout().state
    assert (initial.district, initial.layer, initial.theme_version) == (None, "YouBike", 0)

    update = engine.set_state(district="大安區")

    assert update.state.district == "大安區"
    assert engine.hud_readout().state.district == "大安區"
    reopened = PulseEngine.from_fixtures(
        tmp_path / "data",
        fixtures_dir=FIXTURES_DIR,
        theme_path=tmp_path / "no-theme" / "colors.toml",
        clock=clock,
    )
    assert reopened.hud_readout().state.district == "大安區"
    assert reopened.hud_readout().state.layer == "YouBike"


GRUVBOX_TOML = "\n".join(
    [
        'accent = "#d79921"',
        'foreground = "#ebdbb2"',
        'background = "#282828"',
        'muted = "#928374"',
        'red = "#cc241d"',
        *(f'color{i} = "#00000{i}"' for i in range(8)),
    ]
)


def test_theme_reload_rereads_colors_toml_and_bumps_theme_version(
    tmp_path: Path, engine: PulseEngine
) -> None:
    assert engine.theme().is_fallback is True

    theme_file = tmp_path / "no-theme" / "colors.toml"
    theme_file.parent.mkdir()
    theme_file.write_text(GRUVBOX_TOML, encoding="utf-8")
    update = engine.set_state(reload_theme=True)

    assert update.state.theme_version == 1
    assert update.palette.background == "#282828"
    assert engine.theme().background == "#282828"
    assert engine.hud_readout().state.theme_version == 1


def test_watch_paths_publish_complete_files_with_no_temp_files_left(
    tmp_path: Path, engine: PulseEngine
) -> None:
    engine.capture_snapshot()
    engine.set_state(district="信義區")
    pulse_path, state_path = engine.watch_paths

    assert pl.scan_parquet(pulse_path).collect(engine="streaming").height == 72
    assert json.loads(state_path.read_text(encoding="utf-8"))["district"] == "信義區"
    assert sorted(p.name for p in (tmp_path / "data").iterdir()) == [
        "surface_state.json",
        "taipei_pulse.parquet",
    ]


def test_capture_snapshot_can_be_stamped_with_an_explicit_time(engine: PulseEngine) -> None:
    stamped = T0 + timedelta(minutes=7)

    report = engine.capture_snapshot(now=stamped)

    assert report.captured_at == stamped
    assert engine.hud_readout().captured_at == stamped


def test_recapturing_the_same_time_replaces_that_snapshot(engine: PulseEngine) -> None:
    engine.capture_snapshot()
    engine.capture_snapshot()

    hud = engine.hud_readout()

    assert hud.snapshot_count == 1
    assert hud.citywide_bikes == 936


def test_retention_is_measured_from_the_newest_snapshot_even_out_of_order(
    engine: PulseEngine,
) -> None:
    engine.capture_snapshot(now=T0 + timedelta(hours=25))

    report = engine.capture_snapshot(now=T0)

    assert report.snapshot_count == 1
    assert engine.hud_readout().captured_at == T0 + timedelta(hours=25)


INACTIVE_STATION = {
    "sno": "x",
    "sna": "n",
    "sarea": "大安區",
    "Quantity": 10,
    "available_rent_bikes": 5,
    "available_return_bikes": 5,
    "latitude": 25.03,
    "longitude": 121.54,
    "mday": "",
    "act": "0",
}


@pytest.mark.parametrize(
    "payload",
    [json.dumps([INACTIVE_STATION], ensure_ascii=False), "[]"],
    ids=["no-active-station", "empty-list"],
)
def test_a_capture_without_usable_stations_is_rejected_and_keeps_stored_data(
    tmp_path: Path, clock: Clock, payload: str
) -> None:
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    youbike = fixtures / "youbike_immediate.json"
    youbike.write_bytes((FIXTURES_DIR / "youbike_immediate.json").read_bytes())
    engine = PulseEngine.from_fixtures(
        tmp_path / "data", fixtures_dir=fixtures, theme_path=tmp_path / "none.toml", clock=clock
    )
    engine.capture_snapshot()

    youbike.write_text(payload, encoding="utf-8")
    with pytest.raises(ValueError, match="no usable Bike Stations"):
        engine.capture_snapshot()

    assert engine.hud_readout().citywide_bikes == 936


def test_reopening_reloads_the_theme_and_bumps_theme_version(
    tmp_path: Path, engine: PulseEngine, clock: Clock
) -> None:
    theme_file = tmp_path / "no-theme" / "colors.toml"
    theme_file.parent.mkdir()
    theme_file.write_text(GRUVBOX_TOML, encoding="utf-8")

    reopened = PulseEngine.from_fixtures(
        tmp_path / "data", fixtures_dir=FIXTURES_DIR, theme_path=theme_file, clock=clock
    )

    assert reopened.theme().background == "#282828"
    assert reopened.hud_readout().state.theme_version == 1
