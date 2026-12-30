"""The HUD and the Workbench give the same answer about one Pulse Snapshot (#243).

Recorded Feed payloads go through a live Writer into one data folder. The HUD's side is the
`GET /kpi` body it draws; the Workbench's side is what its Marimo app renders. The
values each fix decides are literals from the recorded payloads, so agreeing on a wrong one
fails too.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import altair as alt
import marimo as mo
import polars as pl
import pytest

from analytics import workbench
from analytics.engine import PulseConfig, PulseEngine, dispatch_http
from analytics.transforms import TAIPEI_DISTRICTS
from conftest import FIXTURES_DIR, INACTIVE_STATION, T0, FlakySource

STATION = {**INACTIVE_STATION, "act": "1"}
# The live label of the NTU campus stations (#193), in 大安區. This one is full, so it also
# moves the District's Rebalancing Urgency.
CAMPUS = STATION | {
    "sno": "campus",
    "sarea": "臺大公館校區",
    "available_rent_bikes": 10,
    "latitude": 25.01493,
    "longitude": 121.53044,
}
# A label nobody has seen, on 北投區's centre.
UNFAMILIAR = STATION | {
    "sno": "unfamiliar",
    "sarea": "新園區",
    "latitude": 25.1324,
    "longitude": 121.5014,
}


@dataclass(frozen=True)
class Surfaces:
    """One look at both Surfaces: the HUD's readout and what the Workbench drew."""

    kpi: dict[str, object]
    header: str
    map: pl.DataFrame
    table: pl.DataFrame
    bars: pl.DataFrame
    trend: pl.DataFrame | None  # None while the Workbench shows a notice instead


@pytest.fixture
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The folder both Surfaces read."""
    path = tmp_path / "data"
    monkeypatch.setenv("TAIPEI_PULSE_DATA_DIR", str(path))
    monkeypatch.setenv("TAIPEI_PULSE_WRITER_PORT", "off")  # no Acknowledgements
    return path


@pytest.fixture
def feeds() -> FlakySource:
    """The recorded Feeds, served as if live."""
    return FlakySource()


@pytest.fixture
def writer(data_dir: Path, feeds: FlakySource) -> Iterator[PulseEngine]:
    config = PulseConfig(data_dir=data_dir, fixtures_dir=FIXTURES_DIR)
    with closing(PulseEngine.open(config=config, source=feeds, clock=lambda: T0)) as engine:
        yield engine


def look(writer: PulseEngine, layer: str, district: str | None = None) -> Surfaces:
    """Select `layer` and `district` as the HUD does, then read both Surfaces."""
    body = json.dumps({"layer": layer, "district": district}).encode()
    assert dispatch_http(writer, "POST", "/filter", body).status == 200
    outputs, defs = workbench.app.run()
    (table,) = (o for o in outputs if isinstance(o, mo.ui.table))
    (bars,) = (
        o.data for o in outputs if isinstance(o, alt.Chart) and o.mark.to_dict()["type"] == "bar"
    )
    trend = defs["trend_panel"]
    return Surfaces(
        # Through JSON, as the HUD receives it.
        kpi=json.loads(json.dumps(dispatch_http(writer, "GET", "/kpi").body)),
        header=defs["header"].text,
        map=defs["map_chart"].dataframe,
        table=table.data,
        bars=bars,
        trend=trend.data if isinstance(trend, alt.Chart) else None,
    )


def youbike_feed(*extra: dict[str, object], updated: object = "2026-12-06 15:59:00") -> bytes:
    """The recorded YouBike payload plus `extra` stations, last updated at `updated` Taipei
    time (by default one minute before T0)."""
    stations = json.loads((FIXTURES_DIR / "youbike_immediate.json").read_bytes()) + list(extra)
    return json.dumps([{**station, "updateTime": updated} for station in stations]).encode()


def test_both_surfaces_date_the_frozen_feeds_and_keep_their_rows(
    writer: PulseEngine, feeds: FlakySource
) -> None:
    feeds.payloads["YouBike"] = youbike_feed()
    writer.capture_snapshot(now=T0)

    parking = look(writer, "Parking")
    airbox = look(writer, "AirBox")

    for seen in (parking, airbox):
        assert seen.kpi["layer_tags"] == {
            "YouBike": None,
            "Parking": "old 2026-10-19",
            "AirBox": "old 2026-09-01",
        }
        assert "Degraded Layers: Parking (old 2026-10-19) · AirBox (old 2026-09-01)<" in seen.header
    assert parking.kpi["citywide_open_parking"] == 6242
    assert parking.map["available"].sum() == parking.table["available"].sum() == 6242
    assert (parking.map.height, airbox.map.height) == (47, 24)


@pytest.mark.parametrize(
    ("updated", "tag"),
    [
        ("2026-12-06 15:59:00", None),  # a minute before T0, 16:00 in Taipei
        ("2026-12-06 15:00:01", None),
        ("2026-12-06 15:00:00", None),  # one hour exactly
        ("2026-12-06 14:59:59", "old 2026-12-06"),
        ("2026-12-06 00:15:00", "old 2026-12-06"),  # still 5 December in UTC
        ("2026-12-08 16:00:00", None),  # the future is not old
        (None, "time unknown"),
        ("not a time", "time unknown"),
    ],
)
def test_both_surfaces_judge_a_feeds_age_alike(
    writer: PulseEngine, feeds: FlakySource, updated: str | None, tag: str | None
) -> None:
    feeds.payloads["YouBike"] = youbike_feed(updated=updated)
    writer.capture_snapshot(now=T0)

    seen = look(writer, "YouBike")

    assert seen.kpi["layer_tags"]["YouBike"] == tag
    assert ("YouBike" in seen.kpi["degraded_layers"]) == (tag is not None)
    assert (f"YouBike ({tag})" in seen.header) == (tag is not None)
    assert ("YouBike (" in seen.header) == (tag is not None)
    assert seen.kpi["citywide_bikes"] == seen.map["available"].sum() == 936


def test_neither_surface_calls_an_intentional_fixture_run_old(data_dir: Path) -> None:
    with closing(PulseEngine.from_fixtures(data_dir, clock=lambda: T0)) as writer:
        writer.capture_snapshot()
        seen = look(writer, "Parking")

    assert seen.kpi["layer_tags"] == {"YouBike": None, "Parking": None, "AirBox": None}
    assert "Degraded" not in seen.header
    assert seen.kpi["citywide_open_parking"] == seen.map["available"].sum() == 6242


def test_neither_surface_invents_a_date_for_a_snapshot_stored_without_one(writer: PulseEngine) -> None:
    writer.capture_snapshot(now=T0)
    path, _ = writer.watch_paths
    pl.read_parquet(path).drop("feed_at", "feed_time_missing").write_parquet(path)

    seen = look(writer, "Parking")

    assert seen.kpi["layer_tags"] == {"YouBike": None, "Parking": None, "AirBox": None}
    assert "Degraded" not in seen.header
    assert seen.kpi["citywide_open_parking"] == seen.map["available"].sum() == 6242


def capture_three(writer: PulseEngine) -> None:
    """Enough live Pulse Snapshots for both Surfaces to draw a trend."""
    for minute in range(3):
        writer.capture_snapshot(now=T0 + timedelta(minutes=minute))


def bar_values(seen: Surfaces, metric: str) -> dict[str, float | None]:
    return dict(seen.bars.select("district", metric).iter_rows())


def hud_values(seen: Surfaces, metric: str) -> dict[str, float | None]:
    return {row["district"]: row[metric] for row in seen.kpi["top_districts"]}


def test_both_surfaces_count_only_taipei_air_sensors(writer: PulseEngine) -> None:
    capture_three(writer)

    city = look(writer, "AirBox")
    wanhua = look(writer, "AirBox", "萬華區")

    # Two of the 26 sensors labelled taipei are outside the city (#325).
    assert city.map.height == city.table.height == city.bars["active_entities"].sum() == 24
    assert city.kpi["citywide_avg_pm25"] == pytest.approx(47 / 24)
    assert city.map["pm25"].mean() == pytest.approx(47 / 24)
    assert city.kpi["citywide_avg_temp_c"] == pytest.approx(656.04 / 24)
    assert city.map["temp_c"].mean() == pytest.approx(656.04 / 24)
    # The two Districts New Taipei's sensors used to distort most, at 74.7 and 18.6.
    bars, hud = bar_values(city, "avg_pm25"), hud_values(city, "avg_pm25")
    assert bars["南港區"] == 0.0
    assert bars["萬華區"] is None
    assert len(hud) == 8
    assert hud == {district: bars[district] for district in hud}
    humidity = bar_values(city, "avg_humidity_pct")
    assert hud_values(city, "avg_humidity_pct") == {d: humidity[d] for d in hud}
    assert city.kpi["sparkline"] == city.trend["value"].to_list() == pytest.approx([47 / 24] * 3)

    assert wanhua.map.is_empty() and wanhua.table.is_empty()
    assert wanhua.kpi["sparkline"] == []
    assert wanhua.trend is None


def test_both_surfaces_place_every_bike_station_in_one_district(
    writer: PulseEngine, feeds: FlakySource
) -> None:
    feeds.payloads["YouBike"] = youbike_feed(CAMPUS, UNFAMILIAR)
    capture_three(writer)

    city = look(writer, "YouBike")
    daan = look(writer, "YouBike", "大安區")

    # 72 recorded stations, six per District, and the two above, each counted once.
    assert city.map["entity_id"].n_unique() == city.map.height == city.table.height == 74
    stations = bar_values(city, "active_entities")
    assert stations == dict.fromkeys(TAIPEI_DISTRICTS, 6) | {"大安區": 7, "北投區": 7}
    assert hud_values(city, "active_entities") == {
        row["district"]: stations[row["district"]] for row in city.kpi["top_districts"]
    }
    # The recorded 936 bikes to rent, and 10 + 5 more.
    assert city.kpi["citywide_bikes"] == city.map["available"].sum() == 951
    assert city.table["available"].sum() == 951
    by_district = [look(writer, "YouBike", d).map["available"].sum() for d in TAIPEI_DISTRICTS]
    assert sum(by_district) == 951
    urgency = bar_values(city, "rebalancing_urgency")
    assert urgency["大安區"] == pytest.approx(3 / 7)
    hud = hud_values(city, "rebalancing_urgency")
    assert len(hud) == 8
    assert hud == {district: urgency[district] for district in hud}
    # 28 of the recorded stations are stressed, and the campus one.
    assert city.kpi["sparkline"] == city.trend["value"].to_list() == pytest.approx([29 / 74] * 3)

    assert daan.map.height == daan.table.height == 7
    assert "campus" in daan.map["entity_id"] and "campus" in daan.table["entity_id"]
    assert daan.kpi["sparkline"] == daan.trend["value"].to_list() == pytest.approx([3 / 7] * 3)


def test_pre_boundary_history_cannot_put_an_outside_sensor_back_on_either_surface(
    writer: PulseEngine,
) -> None:
    capture_three(writer)
    path, _ = writer.watch_paths
    day = pl.read_parquet(path)
    # Simulate a pre-#325 Writer that assigned a cross-river sensor to 萬華區.
    outside = day.filter(pl.col("entity_id") == "74DA38F7C616").with_columns(
        entity_id=pl.lit("across-river"),
        district=pl.lit("萬華區"),
        lat=pl.lit(25.0558),
        lon=pl.lit(121.4611),
        pm25=pl.lit(99.0),
    )
    pl.concat([day, outside]).write_parquet(path)

    city = look(writer, "AirBox")
    assert "across-river" not in city.map["entity_id"]
    assert city.kpi["sparkline"] == city.trend["value"].to_list() == pytest.approx([47 / 24] * 3)

    # The next Writer must publish checked history before serving, even without a new capture.
    writer.close()
    with closing(PulseEngine.from_fixtures(path.parent, fixtures_dir=FIXTURES_DIR)) as reopened:
        assert "across-river" not in pl.read_parquet(path)["entity_id"]
        wanhua = look(reopened, "AirBox", "萬華區")
        assert wanhua.kpi["sparkline"] == []
        assert wanhua.trend is None
