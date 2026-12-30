"""PulseEngine: Pulse Snapshots, Surface State, and the HUD readout."""

from __future__ import annotations

import gzip
import json
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from analytics.engine import (
    LayerSource,
    PulseConfig,
    PulseEngine,
    RawLayerPayload,
)
from analytics.transforms import Layer, parse_youbike
from conftest import (
    FIXTURES_DIR,
    GRUVBOX_TOML,
    INACTIVE_STATION,
    T0,
    FlakySource,
    stations_by_district,
)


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
        clock=clock,
    )


def test_snapshot_one_ranks_districts_from_the_youbike_fixture(engine: PulseEngine) -> None:
    report = engine.capture_snapshot()
    hud = engine.hud_readout()

    assert report.snapshot_count == 1
    assert report.entity_counts == {"YouBike": 72, "Parking": 47, "AirBox": 24}
    assert report.origins == {"YouBike": "fixture", "Parking": "fixture", "AirBox": "fixture"}
    assert hud.captured_at == T0
    assert hud.citywide_bikes == 936
    assert len(hud.top_districts) == 8
    assert hud.top_districts[0].district == "中正區"
    assert hud.top_districts[0].rebalancing_urgency == pytest.approx(2 / 3)
    assert hud.top_districts[0].spatial_anomaly > 0


def test_snapshot_one_reports_citywide_parking_and_air_quality(engine: PulseEngine) -> None:
    engine.capture_snapshot()

    hud = engine.hud_readout()

    # Plain-Python sums over the fixtures: 47 usable lots, 24 Air Sensors in Taipei.
    assert hud.citywide_open_parking == 6242
    assert hud.citywide_avg_pm25 == pytest.approx(47.0 / 24)
    assert hud.citywide_avg_temp_c == pytest.approx(656.04 / 24)
    assert hud.degraded_layers == ()


def test_top_districts_are_ranked_by_the_active_layer(engine: PulseEngine) -> None:
    engine.capture_snapshot()
    engine.set_state(layer="Parking")

    top = engine.hud_readout().top_districts

    # Occupied over total spaces: 中正區 726/799, then 大安區 1254/1450.
    assert [pulse.district for pulse in top[:2]] == ["中正區", "大安區"]
    assert top[0].parking_saturation == pytest.approx(726 / 799)
    assert top[0].active_entities == 4  # Parking Lots


def test_hud_readout_is_safe_before_the_first_pulse_snapshot(engine: PulseEngine) -> None:
    hud = engine.hud_readout()

    assert hud.snapshot_count == 0
    assert hud.captured_at is None
    assert hud.citywide_bikes == 0
    assert hud.citywide_open_parking == 0
    assert hud.citywide_avg_pm25 is None
    assert hud.top_districts == ()
    assert hud.degraded_layers == ()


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
    engine.close()
    reopened = PulseEngine.from_fixtures(
        tmp_path / "data",
        fixtures_dir=FIXTURES_DIR,
        clock=clock,
    )
    assert reopened.hud_readout().state.district == "大安區"
    assert reopened.hud_readout().state.layer == "YouBike"



def test_theme_reload_rereads_colors_toml_and_bumps_theme_version(
    home: Path, engine: PulseEngine
) -> None:
    assert engine.theme().is_fallback is True

    theme_file = home / ".local/state/omarchy/current/theme/colors.toml"  # Omarchy's active theme
    theme_file.parent.mkdir(parents=True)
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

    # 72 Bike Stations + 47 Parking Lots + 24 Air Sensors.
    assert pl.scan_parquet(pulse_path).collect(engine="streaming").height == 143
    assert json.loads(state_path.read_text(encoding="utf-8"))["district"] == "信義區"
    assert sorted(p.name for p in (tmp_path / "data").iterdir()) == [
        ".writer.lock",
        "surface_log.jsonl",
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


def live_engine(
    tmp_path: Path, source: LayerSource, clock: Clock, fixtures_dir: Path = FIXTURES_DIR
) -> PulseEngine:
    config = PulseConfig(
        data_dir=tmp_path / "data", fixtures_dir=fixtures_dir
    )
    return PulseEngine.open(config=config, source=source, clock=clock)


class FreshSource(FlakySource):
    """Keep healthy Layers current at T0 so these tests isolate fallback behavior."""

    def fetch_layer(self, layer: Layer) -> RawLayerPayload:
        raw = super().fetch_layer(layer)
        if layer == "YouBike":
            stations = json.loads(raw.primary)
            stations[0]["updateTime"] = "2026-12-06 16:00:00"
            return RawLayerPayload(layer, json.dumps(stations).encode())
        if layer == "Parking":
            lots = json.loads(raw.primary)
            lots["data"]["UPDATETIME"] = "Sun Dec 06 16:00:00 CST 2026"
            return RawLayerPayload(layer, json.dumps(lots).encode(), raw.secondary)
        air = json.loads(gzip.decompress(raw.primary))
        air["version"] = "2026-12-06T08:00:00Z"
        return RawLayerPayload(layer, json.dumps(air).encode())


def test_a_failing_layer_falls_back_to_its_last_good_payload(tmp_path: Path, clock: Clock) -> None:
    source = FreshSource()
    engine = live_engine(tmp_path, source, clock)
    engine.capture_snapshot()

    source.failing = {"Parking"}
    clock.advance(timedelta(minutes=1))
    report = engine.capture_snapshot()

    assert report.origins == {"YouBike": "live", "Parking": "last_good", "AirBox": "live"}
    hud = engine.hud_readout()
    assert hud.captured_at == T0 + timedelta(minutes=1)
    assert hud.citywide_open_parking == 6242
    assert hud.degraded_layers == ("Parking",)

    source.failing = set()
    clock.advance(timedelta(minutes=1))
    engine.capture_snapshot()
    assert engine.hud_readout().degraded_layers == ()


def test_a_failing_layer_without_last_good_falls_back_to_its_fixture(
    tmp_path: Path, clock: Clock
) -> None:
    source = FreshSource()
    source.failing = {"AirBox"}
    engine = live_engine(tmp_path, source, clock)

    report = engine.capture_snapshot()

    assert report.origins["AirBox"] == "fixture"
    assert report.entity_counts["AirBox"] == 24
    assert engine.hud_readout().degraded_layers == ("AirBox",)


def test_a_layer_that_fails_everywhere_is_left_empty(tmp_path: Path, clock: Clock) -> None:
    source = FreshSource()
    source.failing = {"AirBox"}
    engine = live_engine(tmp_path, source, clock, fixtures_dir=tmp_path / "no-fixtures")

    report = engine.capture_snapshot()

    assert report.origins == {"YouBike": "live", "Parking": "live", "AirBox": "empty"}
    assert report.entity_counts["AirBox"] == 0
    hud = engine.hud_readout()
    assert hud.citywide_avg_pm25 is None
    assert hud.degraded_layers == ("AirBox",)


def test_each_pulse_snapshot_stores_where_every_layer_came_from(
    tmp_path: Path, clock: Clock
) -> None:
    source = FreshSource()
    source.failing = {"AirBox"}  # with no fixtures and no last good payload: empty
    engine = live_engine(tmp_path, source, clock, fixtures_dir=tmp_path / "no-fixtures")
    engine.capture_snapshot()
    assert engine.hud_readout().layer_origins == {
        "YouBike": "live",
        "Parking": "live",
        "AirBox": "empty",
    }

    source.failing = {"Parking", "AirBox"}
    clock.advance(timedelta(minutes=1))
    engine.capture_snapshot()
    engine.close()

    # A new process reads the origins back from the stored Pulse Snapshot.
    reopened = live_engine(tmp_path, source, clock, fixtures_dir=tmp_path / "no-fixtures")
    hud = reopened.hud_readout()
    assert hud.layer_origins == {"YouBike": "live", "Parking": "last_good", "AirBox": "empty"}
    assert hud.degraded_layers == ("Parking", "AirBox")


def test_a_pulse_file_stored_before_origins_were_recorded_still_reads_and_grows(
    tmp_path: Path, clock: Clock
) -> None:
    engine = live_engine(tmp_path, FlakySource(), clock)
    engine.capture_snapshot()
    engine.close()
    pulse_path = engine.watch_paths[0]
    # Rewrite the file as an older Writer stored it: no origin column.
    pl.read_parquet(pulse_path).drop("origin").write_parquet(pulse_path)

    reopened = live_engine(tmp_path, FlakySource(), clock)
    assert reopened.hud_readout().layer_origins == dict.fromkeys(("YouBike", "Parking", "AirBox"))

    clock.advance(timedelta(minutes=1))
    report = reopened.capture_snapshot()

    assert report.snapshot_count == 2
    hud = reopened.hud_readout()
    assert hud.live_snapshot_count == 2
    assert hud.layer_origins == {"YouBike": "live", "Parking": "live", "AirBox": "live"}


def test_a_capture_where_every_layer_fails_everywhere_raises_and_keeps_stored_data(
    tmp_path: Path, clock: Clock
) -> None:
    source = FlakySource()
    engine = live_engine(tmp_path, source, clock, fixtures_dir=tmp_path / "no-fixtures")
    engine.capture_snapshot()

    # A fresh engine has no last-good payloads to fall back on.
    engine.close()
    reopened = live_engine(tmp_path, source, clock, fixtures_dir=tmp_path / "no-fixtures")
    source.failing = {"YouBike", "Parking", "AirBox"}
    clock.advance(timedelta(minutes=1))
    with pytest.raises(RuntimeError, match="every Layer"):
        reopened.capture_snapshot()

    hud = reopened.hud_readout()
    assert (hud.captured_at, hud.citywide_bikes) == (T0, 936)


@pytest.mark.parametrize(
    "payload",
    [json.dumps([INACTIVE_STATION], ensure_ascii=False), "[]"],
    ids=["no-active-station", "empty-list"],
)
def test_a_payload_without_usable_stations_counts_as_a_failure(
    tmp_path: Path, clock: Clock, payload: str
) -> None:
    source = FlakySource()
    engine = live_engine(tmp_path, source, clock)
    engine.capture_snapshot()

    source.payloads = {"YouBike": payload.encode("utf-8")}
    clock.advance(timedelta(minutes=1))
    report = engine.capture_snapshot()

    assert report.origins["YouBike"] == "last_good"
    assert engine.hud_readout().citywide_bikes == 936


class RendezvousSource(FlakySource):
    """Each fetch waits until all three Layers are being fetched at once."""

    def __init__(self) -> None:
        super().__init__()
        self._all_three = threading.Barrier(3, timeout=5)

    def fetch_layer(self, layer: Layer) -> RawLayerPayload:
        self._all_three.wait()  # BrokenBarrierError if the fetches ran one after another
        return super().fetch_layer(layer)


def test_the_three_layers_are_fetched_concurrently(tmp_path: Path, clock: Clock) -> None:
    engine = live_engine(tmp_path, RendezvousSource(), clock)

    report = engine.capture_snapshot()

    assert report.origins == {"YouBike": "live", "Parking": "live", "AirBox": "live"}


def test_reopening_reloads_the_theme_and_bumps_theme_version(
    tmp_path: Path, engine: PulseEngine, clock: Clock
) -> None:
    theme_file = tmp_path / "no-theme" / "colors.toml"
    theme_file.parent.mkdir()
    theme_file.write_text(GRUVBOX_TOML, encoding="utf-8")

    engine.close()
    reopened = PulseEngine.from_fixtures(
        tmp_path / "data", fixtures_dir=FIXTURES_DIR, theme_path=theme_file, clock=clock
    )

    assert reopened.theme().background == "#282828"
    assert reopened.hud_readout().state.theme_version == 1


def two_stations(stressed: int) -> bytes:
    """Two active Bike Stations in 大安區, the first `stressed` of them bike-starved."""
    return stations_by_district({"大安區": (stressed, 2)})


def test_top_districts_tied_on_the_metric_are_ordered_by_district_name(
    tmp_path: Path, clock: Clock
) -> None:
    source = FlakySource()
    # Eight Districts tie at Rebalancing Urgency 0.5 across places 3 to 10, listed here (and
    # in TAIPEI_DISTRICTS) out of name order, so only a name tie-break picks the same six.
    source.payloads = {
        "YouBike": stations_by_district(
            {
                "萬華區": (1, 1),
                "文山區": (2, 3),
                **dict.fromkeys(
                    ("中正區", "大同區", "中山區", "松山區", "大安區", "信義區", "士林區", "北投區"),
                    (1, 2),
                ),
                "內湖區": (0, 1),
                "南港區": (0, 1),
            }
        )
    }
    engine = live_engine(tmp_path, source, clock)
    engine.capture_snapshot()

    reads = [[pulse.district for pulse in engine.hud_readout().top_districts] for _ in range(5)]

    # The tied six by code point: 中山 U+4E2D U+5C71, 中正 U+4E2D U+6B63, 信 U+4FE1,
    # 北 U+5317, 士 U+58EB, 大同 U+5927 U+540C; 大安 U+5927 U+5B89 and 松 U+677E miss out.
    expected = ["萬華區", "文山區", "中山區", "中正區", "信義區", "北投區", "士林區", "大同區"]
    assert reads == [expected] * 5


def test_temporal_history_activates_at_the_third_pulse_snapshot(
    tmp_path: Path, clock: Clock
) -> None:
    source = FlakySource()
    engine = live_engine(tmp_path, source, clock)
    for stressed in (0, 1):
        source.payloads = {"YouBike": two_stations(stressed)}
        engine.capture_snapshot()
        clock.advance(timedelta(minutes=1))

    warming = engine.hud_readout()
    assert (warming.has_temporal_history, warming.sparkline) == (False, ())

    source.payloads = {"YouBike": two_stations(2)}
    engine.capture_snapshot()

    hud = engine.hud_readout()
    assert hud.has_temporal_history is True
    # Citywide Rebalancing Urgency per Pulse Snapshot, oldest first.
    assert hud.sparkline == (0.0, 0.5, 1.0)


def test_fallback_only_captures_never_activate_temporal_history(
    tmp_path: Path, clock: Clock
) -> None:
    source = FlakySource()
    source.failing = {"YouBike", "Parking", "AirBox"}
    engine = live_engine(tmp_path, source, clock)
    for _ in range(3):
        engine.capture_snapshot()
        clock.advance(timedelta(minutes=1))

    hud = engine.hud_readout()

    assert hud.snapshot_count == 3
    assert hud.live_snapshot_count == 0
    assert (hud.has_temporal_history, hud.sparkline) == (False, ())


def test_the_sparkline_leaves_out_snapshots_whose_active_layer_fell_back(
    tmp_path: Path, clock: Clock
) -> None:
    source = FlakySource()
    engine = live_engine(tmp_path, source, clock)
    source.payloads = {"YouBike": two_stations(0)}
    engine.capture_snapshot()
    clock.advance(timedelta(minutes=1))
    source.failing = {"YouBike"}  # Parking and AirBox stay live
    engine.capture_snapshot()
    clock.advance(timedelta(minutes=1))
    source.failing = set()
    source.payloads = {"YouBike": two_stations(1)}
    engine.capture_snapshot()

    # The middle snapshot's YouBike rows are the last good payload: not live for YouBike.
    warming = engine.hud_readout()
    assert (warming.live_snapshot_count, warming.has_temporal_history) == (2, False)

    clock.advance(timedelta(minutes=1))
    source.payloads = {"YouBike": two_stations(2)}
    engine.capture_snapshot()

    hud = engine.hud_readout()
    assert (hud.live_snapshot_count, hud.has_temporal_history) == (3, True)
    assert hud.sparkline == (0.0, 0.5, 1.0)


def test_the_live_count_follows_the_active_layer(tmp_path: Path, clock: Clock) -> None:
    source = FlakySource()
    source.failing = {"AirBox"}  # falls back to its fixture every time
    engine = live_engine(tmp_path, source, clock)
    for _ in range(3):
        engine.capture_snapshot()
        clock.advance(timedelta(minutes=1))

    engine.set_state(layer="AirBox")
    airbox = engine.hud_readout()
    engine.set_state(layer="YouBike")
    youbike = engine.hud_readout()

    assert (airbox.live_snapshot_count, airbox.has_temporal_history, airbox.sparkline) == (
        0,
        False,
        (),
    )
    assert (youbike.live_snapshot_count, youbike.has_temporal_history) == (3, True)
    assert len(youbike.sparkline) == 3


def test_backfill_demo_adds_flagged_synthetic_snapshots_before_the_real_one(
    engine: PulseEngine,
) -> None:
    report = engine.capture_snapshot(backfill_demo=3)

    assert report.snapshot_count == 4
    hud = engine.hud_readout()
    assert hud.captured_at == T0
    # Opt-in demo points plot at once (ADR-0003) but are never counted as live.
    assert hud.live_snapshot_count == 1
    assert hud.has_temporal_history is True
    assert len(hud.sparkline) == 4
    pulse = pl.scan_parquet(engine.watch_paths[0]).collect(engine="streaming")
    flags = pulse.group_by("captured_at").agg(pl.col("is_synthetic").all()).sort("captured_at")
    assert flags["captured_at"].to_list() == [T0 - timedelta(minutes=m) for m in (15, 10, 5, 0)]
    assert flags["is_synthetic"].to_list() == [True, True, True, False]


def test_a_later_capture_without_backfill_keeps_plotting_the_seeded_points(
    engine: PulseEngine,
) -> None:
    engine.capture_snapshot(now=T0, backfill_demo=3)

    engine.capture_snapshot(now=T0 + timedelta(minutes=1))

    hud = engine.hud_readout()
    assert hud.live_snapshot_count == 2
    assert hud.has_temporal_history is True
    assert len(hud.sparkline) == 5  # seeded points stay until 24h retention drops them


def test_seeded_points_stay_visible_even_when_the_real_capture_fell_back(
    tmp_path: Path, clock: Clock
) -> None:
    source = FlakySource()
    source.failing = {"AirBox"}
    engine = live_engine(tmp_path, source, clock)
    engine.set_state(layer="AirBox")

    engine.capture_snapshot(backfill_demo=3)

    hud = engine.hud_readout()
    assert hud.live_snapshot_count == 0
    assert hud.has_temporal_history is True
    assert len(hud.sparkline) == 3  # the 3 seeded points; the fallback capture is left out


def test_the_trend_waits_until_the_selected_district_has_three_points(
    tmp_path: Path, clock: Clock
) -> None:
    source = FlakySource()
    source.payloads = {"YouBike": two_stations(1)}  # both stations are in 大安區
    engine = live_engine(tmp_path, source, clock)
    for _ in range(3):
        engine.capture_snapshot()
        clock.advance(timedelta(minutes=1))

    engine.set_state(district="中正區")
    hud = engine.hud_readout()

    assert hud.live_snapshot_count == 3  # counted citywide for the Layer
    assert (hud.has_temporal_history, hud.sparkline) == (False, ())
    assert engine.workbench_view().history is None


def test_snapshots_are_authentic_unless_backfill_is_requested(engine: PulseEngine) -> None:
    engine.capture_snapshot()

    pulse = pl.scan_parquet(engine.watch_paths[0]).collect(engine="streaming")

    assert not pulse["is_synthetic"].any()


def test_demo_backfill_never_replaces_an_authentic_snapshot(engine: PulseEngine) -> None:
    engine.capture_snapshot()  # authentic at T0

    engine.capture_snapshot(now=T0 + timedelta(minutes=5), backfill_demo=1)  # synthetic at T0

    pulse = pl.scan_parquet(engine.watch_paths[0]).collect(engine="streaming")
    at_t0 = pulse.filter(pl.col("captured_at") == T0)
    assert at_t0.height == 143
    assert not at_t0["is_synthetic"].any()


def test_the_capture_report_times_layer_parsing(tmp_path: Path, clock: Clock) -> None:
    stations = json.loads((FIXTURES_DIR / "youbike_immediate.json").read_bytes())
    # About 100x the fixture's stations, so parsing clearly outweighs the timer's noise.
    big = [
        {**station, "sno": f"{copy:03d}{station['sno']}"}
        for copy in range(100)
        for station in stations
    ]
    payload = json.dumps(big, ensure_ascii=False).encode("utf-8")
    parse_ms = min(_parse_ms(payload) for _ in range(3))
    source = FlakySource()
    source.payloads["YouBike"] = payload

    report = live_engine(tmp_path, source, clock).capture_snapshot()

    assert report.polars_ms >= 0.8 * parse_ms


def test_the_capture_report_times_a_parse_that_fails(tmp_path: Path, clock: Clock) -> None:
    stations = json.loads((FIXTURES_DIR / "youbike_immediate.json").read_bytes())
    # Every station lacks Quantity, so parsing fails only after reading the whole payload.
    broken = [
        {key: value for key, value in station.items() if key != "Quantity"}
        | {"sno": f"{copy:03d}{station['sno']}"}
        for copy in range(200)
        for station in stations
    ]
    payload = json.dumps(broken, ensure_ascii=False).encode("utf-8")
    parse_ms = min(_parse_ms(payload) for _ in range(3))
    source = FlakySource()
    source.payloads["YouBike"] = payload

    report = live_engine(tmp_path, source, clock).capture_snapshot()

    assert report.origins["YouBike"] == "fixture"
    assert report.polars_ms >= 0.8 * parse_ms


def _parse_ms(payload: bytes) -> float:
    started = time.perf_counter()
    try:
        parse_youbike(payload, T0)
    except pl.exceptions.PolarsError:
        pass  # a broken payload still costs its parse time
    return (time.perf_counter() - started) * 1000


@pytest.mark.parametrize(
    ("stamp", "tag"),
    [
        ("2026-12-06 00:15:00", "old 2026-12-06"),  # still Dec 5 in UTC
        ("2026-12-06 15:00:01", None),
        ("2026-12-06 15:00:00", None),
        ("2026-12-06 14:59:59", "old 2026-12-06"),
        ("2026-12-06 16:00:01", None),
        (None, "time unknown"),
        ("bad", "time unknown"),
    ],
)
def test_feed_age_at_capture_is_advisory(
    tmp_path: Path, clock: Clock, stamp: str | None, tag: str | None
) -> None:
    source = FlakySource()
    station = {**INACTIVE_STATION, "act": "1"}
    if stamp is not None:
        station["updateTime"] = stamp
    source.payloads["YouBike"] = json.dumps([station]).encode()
    with closing(live_engine(tmp_path, source, clock)) as engine:
        engine.capture_snapshot()
        clock.advance(timedelta(days=1))
        hud = engine.hud_readout()

    assert hud.layer_origins["YouBike"] == "live"
    assert hud.citywide_bikes == 5
    assert hud.live_snapshot_count == 1
    assert hud.layer_tags["YouBike"] == tag
    assert ("YouBike" in hud.degraded_layers) == (tag is not None)


def test_legacy_snapshots_without_feed_times_keep_their_original_status(
    tmp_path: Path, clock: Clock
) -> None:
    with closing(live_engine(tmp_path, FlakySource(), clock)) as writer:
        writer.capture_snapshot()
        path, _ = writer.watch_paths
    pl.read_parquet(path).drop("feed_at", "feed_time_missing").write_parquet(path)

    with closing(live_engine(tmp_path, FlakySource(), clock)) as reopened:
        assert reopened.hud_readout().degraded_layers == ()
        assert reopened.workbench_view().degraded_layers == ()
        clock.advance(timedelta(minutes=1))
        assert reopened.capture_snapshot().snapshot_count == 2
        assert reopened.hud_readout().degraded_layers == ("YouBike", "Parking", "AirBox")


@pytest.mark.parametrize("field", ["available_rent_bikes", "latitude"])
def test_mostly_malformed_youbike_falls_back_to_the_fixture(
    tmp_path: Path, clock: Clock, field: str
) -> None:
    stations = json.loads((FIXTURES_DIR / "youbike_immediate.json").read_bytes())
    for station in stations[1:]:
        station[field] = "x"
    source = FlakySource()
    source.payloads["YouBike"] = json.dumps(stations).encode()
    with closing(live_engine(tmp_path, source, clock)) as engine:
        report = engine.capture_snapshot()
        hud = engine.hud_readout()

    assert report.origins == {"YouBike": "fixture", "Parking": "live", "AirBox": "live"}
    assert report.entity_counts["YouBike"] == 72
    assert hud.layer_tags["YouBike"] == "fixture"
    assert hud.citywide_bikes == 936


@pytest.mark.parametrize(("usable", "origin"), [(1, "fixture"), (2, "fixture"), (3, "live")])
def test_youbike_majority_counts_only_active_stations_and_accepts_zero_bikes(
    tmp_path: Path, clock: Clock, usable: int, origin: str
) -> None:
    stations = json.loads(stations_by_district({"大安區": (1, 4)}))
    for station in stations:
        station["sna"] = []
    for station in stations[usable:]:
        station["available_rent_bikes"] = -1
    source = FlakySource()
    source.payloads["YouBike"] = json.dumps(
        [*stations, INACTIVE_STATION, INACTIVE_STATION]
    ).encode()
    with closing(live_engine(tmp_path, source, clock)) as engine:
        report = engine.capture_snapshot()
        assert report.origins["YouBike"] == origin
        if origin == "live":
            assert report.entity_counts["YouBike"] == 4
            assert engine.hud_readout().citywide_bikes == 10


@pytest.mark.parametrize("field", ["s_d0", "gps_lat"])
def test_mostly_malformed_airbox_falls_back_to_the_fixture(
    tmp_path: Path, clock: Clock, field: str
) -> None:
    air = json.loads(gzip.decompress((FIXTURES_DIR / "airbox_taipei.json.gz").read_bytes()))
    taipei = [sensor for sensor in air["feeds"] if sensor["area"] == "taipei"]
    for sensor in taipei[1:]:
        sensor[field] = "x"
    source = FlakySource()
    source.payloads["AirBox"] = gzip.compress(json.dumps(air).encode())
    with closing(live_engine(tmp_path, source, clock)) as engine:
        report = engine.capture_snapshot()
        hud = engine.hud_readout()

    assert report.origins == {"YouBike": "live", "Parking": "live", "AirBox": "fixture"}
    assert report.entity_counts["AirBox"] == 24
    assert hud.layer_tags["AirBox"] == "fixture"
    assert hud.citywide_avg_pm25 == pytest.approx(47 / 24)


@pytest.mark.parametrize(("usable", "origin"), [(1, "fixture"), (2, "fixture"), (3, "live")])
def test_airbox_majority_accepts_zero_pm25_and_ignores_bad_temperature(
    tmp_path: Path, clock: Clock, usable: int, origin: str
) -> None:
    sensors = [
        {
            "area": "taipei",
            "device_id": i,
            "gps_lat": 25.03,
            "gps_lon": 121.54,
            "s_d0": value if i < usable else "x",
            "s_t0": [],
        }
        for i, value in enumerate([0, 6, 3, 12])
    ]
    source = FlakySource()
    source.payloads["AirBox"] = json.dumps({"feeds": sensors}).encode()
    with closing(live_engine(tmp_path, source, clock)) as engine:
        report = engine.capture_snapshot()
        assert report.origins["AirBox"] == origin
        if origin == "live":
            assert report.entity_counts["AirBox"] == 4
            assert engine.hud_readout().citywide_avg_pm25 == 3


@pytest.mark.parametrize(
    ("change", "origin"),
    [
        ({"gps_lat": 24.211, "gps_lon": 120.609}, "live"),
        ({"gps_lat": 25.0558, "gps_lon": 121.4611, "s_d0": "bad"}, "live"),
        ({"area": "new_taipei"}, "live"),
        ({"area": "newtaipei"}, "live"),
        ({"area": "NA"}, "fixture"),
        ({"gps_lon": 999}, "fixture"),
        ({"device_id": []}, "fixture"),
    ],
)
def test_airbox_excludes_only_confirmed_out_of_city_sensors(
    tmp_path: Path, clock: Clock, change: dict[str, object], origin: str
) -> None:
    sensor = {"area": "taipei", "device_id": "a", "gps_lat": 25.03, "gps_lon": 121.54, "s_d0": 8}
    other = {**sensor, "device_id": "b", **change}
    source = FlakySource()
    source.payloads["AirBox"] = json.dumps({"feeds": [sensor, other]}).encode()
    with closing(live_engine(tmp_path, source, clock)) as engine:
        assert engine.capture_snapshot().origins["AirBox"] == origin


def test_a_rejected_feed_never_replaces_last_good_and_the_next_good_capture_recovers(
    tmp_path: Path, clock: Clock
) -> None:
    source = FlakySource()
    sensor = {"device_id": "a", "area": "taipei", "gps_lat": 25.03, "gps_lon": 121.54, "s_d0": 17}
    source.payloads = {
        "YouBike": stations_by_district({"大安區": (0, 1)}),
        "AirBox": json.dumps(
            {"feeds": [sensor, {**sensor, "device_id": "b", "s_d0": None}]}
        ).encode(),
    }
    with closing(live_engine(tmp_path, source, clock)) as engine:
        assert engine.capture_snapshot().origins == {
            "YouBike": "live",
            "Parking": "live",
            "AirBox": "live",
        }
        # Exactly half are usable, including records that would disappear before aggregation.
        stations = json.loads(stations_by_district({"大安區": (2, 2)}))
        source.payloads = {
            "YouBike": json.dumps([*stations, None, {**stations[0], "sno": []}]).encode(),
            "AirBox": json.dumps(
                {"feeds": [{**sensor, "s_d0": 4}, {**sensor, "area": None}]}
            ).encode(),
        }
        for _ in (1, 2):
            clock.advance(timedelta(minutes=1))
            report = engine.capture_snapshot()
            assert report.origins == {
                "YouBike": "last_good",
                "Parking": "live",
                "AirBox": "last_good",
            }
            hud = engine.hud_readout()
            assert (hud.citywide_bikes, hud.citywide_avg_pm25) == (5, 17)
            assert hud.layer_tags["YouBike"] == "last good"
            assert engine.workbench_view().layer_tags["AirBox"] == "last good"
            source.failing = {"YouBike", "AirBox"}

        source.failing.clear()
        source.payloads.clear()
        clock.advance(timedelta(minutes=1))
        assert engine.capture_snapshot().origins == {
            "YouBike": "live",
            "Parking": "live",
            "AirBox": "live",
        }
        hud = engine.hud_readout()
        assert hud.citywide_bikes == 936
        assert hud.citywide_avg_pm25 == pytest.approx(47 / 24)


def test_primary_fixtures_keep_partially_usable_rows_even_at_half(
    tmp_path: Path, clock: Clock
) -> None:
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    stations = json.loads(stations_by_district({"大安區": (0, 2)}))
    stations[1]["available_rent_bikes"] = "x"
    (fixtures / "youbike_immediate.json").write_bytes(json.dumps(stations).encode())
    sensor = {"area": "taipei", "device_id": "a", "gps_lat": 25.03, "gps_lon": 121.54, "s_d0": 8}
    air = {"feeds": [sensor, {**sensor, "device_id": "b", "s_d0": "x"}]}
    (fixtures / "airbox_taipei.json.gz").write_bytes(gzip.compress(json.dumps(air).encode()))

    with closing(
        PulseEngine.from_fixtures(tmp_path / "data", fixtures_dir=fixtures, clock=clock)
    ) as engine:
        report = engine.capture_snapshot()
        for layer in ("YouBike", "AirBox"):
            assert report.origins[layer] == "fixture"
            assert report.entity_counts[layer] == 2
        hud = engine.hud_readout()
        assert (hud.citywide_bikes, hud.citywide_avg_pm25) == (5, 8)
