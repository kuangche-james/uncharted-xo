"""YouBike Layer transforms: Bike Fill, Station Stress, District Pulse metrics."""

from __future__ import annotations

import json
import sys
from datetime import timedelta

import polars as pl
import pytest

from analytics.transforms import (
    PULSE_SCHEMA,
    TAIPEI_DISTRICTS,
    Layer,
    parse_youbike,
    query_latest_entities,
    query_temporal_series,
    summarize_district_pulses,
)
from conftest import NESTED, OVERSIZED, T0, TOO_DEEP, nest, oversize


def station(
    sno: str,
    district: str = "大安區",
    *,
    docks: int = 10,
    bikes: int = 5,
    active: str = "1",
    lat: float = 25.03,
    lon: float = 121.54,
) -> dict[str, object]:
    return {
        "sno": sno,
        "sna": f"YouBike2.0_{sno}",
        "sarea": district,
        "Quantity": docks,
        "available_rent_bikes": bikes,
        "available_return_bikes": docks - bikes,
        "latitude": lat,
        "longitude": lon,
        "mday": "2026-12-06 16:00:00",
        "act": active,
    }


def youbike_payload(*stations: dict[str, object]) -> bytes:
    return json.dumps(list(stations), ensure_ascii=False).encode("utf-8")


def test_bike_fill_and_station_stress_at_both_starved_boundaries() -> None:
    frame = parse_youbike(
        youbike_payload(
            station("a", docks=10, bikes=1),  # 0.10: bike-starved
            station("b", docks=10, bikes=2),  # 0.20
            station("c", docks=20, bikes=10),  # 0.50
            station("d", docks=10, bikes=8),  # 0.80
            station("e", docks=10, bikes=9),  # 0.90: dock-starved
        ),
        T0,
    ).sort("entity_id")

    assert frame["bike_fill"].to_list() == [0.1, 0.2, 0.5, 0.8, 0.9]
    assert frame["station_stress"].to_list() == [True, False, False, False, True]


def test_only_active_bike_stations_inside_taipei_bounds_are_kept() -> None:
    frame = parse_youbike(
        youbike_payload(
            station("kept"),
            station("inactive", active="0"),
            station("no-docks", docks=0, bikes=0),
            station("south-of-taipei", lat=24.90),
            station("east-of-taipei", lon=121.70),
        ),
        T0,
    )

    assert frame["entity_id"].to_list() == ["kept"]


def test_rebalancing_urgency_is_the_stressed_share_of_each_district() -> None:
    snapshot = parse_youbike(
        youbike_payload(
            station("a1", "大安區", bikes=1),  # stressed
            station("a2", "大安區", bikes=5),
            station("a3", "大安區", bikes=5),
            station("a4", "大安區", bikes=9),  # stressed
            station("x1", "信義區", bikes=0),  # stressed
        ),
        T0,
    )

    pulses = summarize_district_pulses(snapshot.lazy(), active_layer="YouBike")
    by_district = {row["district"]: row for row in pulses.iter_rows(named=True)}

    assert set(by_district) == set(TAIPEI_DISTRICTS)
    assert by_district["大安區"]["rebalancing_urgency"] == 0.5
    assert by_district["大安區"]["active_entities"] == 4
    assert by_district["信義區"]["rebalancing_urgency"] == 1.0
    assert by_district["北投區"]["rebalancing_urgency"] is None
    assert by_district["北投區"]["active_entities"] == 0


def one_station_per_district(stressed: set[str]) -> bytes:
    return youbike_payload(
        *(
            station(f"s{i}", district, bikes=0 if district in stressed else 5)
            for i, district in enumerate(TAIPEI_DISTRICTS)
        )
    )


def test_spatial_anomaly_scores_each_district_against_all_twelve() -> None:
    snapshot = parse_youbike(one_station_per_district({"萬華區"}), T0)

    pulses = summarize_district_pulses(snapshot.lazy(), active_layer="YouBike")
    z = dict(zip(pulses["district"], pulses["spatial_anomaly"], strict=True))

    # Urgency is 1.0 in one District and 0.0 in eleven: mean 1/12, population std sqrt(11)/12.
    assert z["萬華區"] == pytest.approx(11**0.5)
    assert z["大安區"] == pytest.approx(-(11**-0.5))


def test_spatial_anomaly_is_zero_when_all_districts_are_equal() -> None:
    snapshot = parse_youbike(one_station_per_district(set()), T0)

    pulses = summarize_district_pulses(snapshot.lazy(), active_layer="YouBike")

    assert pulses["spatial_anomaly"].to_list() == [0.0] * 12


def test_selecting_a_district_keeps_its_citywide_spatial_anomaly() -> None:
    snapshot = parse_youbike(one_station_per_district({"萬華區"}), T0)

    pulses = summarize_district_pulses(
        snapshot.lazy(), active_layer="YouBike", selected_district="萬華區"
    )

    assert pulses["district"].to_list() == ["萬華區"]
    assert pulses["spatial_anomaly"].item() == pytest.approx(11**0.5)


def test_district_pulses_describe_only_the_newest_pulse_snapshot() -> None:
    older = parse_youbike(youbike_payload(station("a1", bikes=0)), T0)
    newer = parse_youbike(
        youbike_payload(station("a1", bikes=5)), T0 + timedelta(minutes=1)
    )

    pulses = summarize_district_pulses(
        pl.concat([older, newer]).lazy(), active_layer="YouBike", selected_district="大安區"
    )

    assert pulses["rebalancing_urgency"].item() == 0.0


def test_a_district_without_active_stations_scores_zero_spatial_anomaly() -> None:
    snapshot = parse_youbike(
        youbike_payload(station("a1", "大安區", bikes=0), station("x1", "信義區", bikes=5)),
        T0,
    )

    pulses = summarize_district_pulses(snapshot.lazy(), active_layer="YouBike")
    z = dict(zip(pulses["district"], pulses["spatial_anomaly"], strict=True))

    # Only 大安區 (1.0) and 信義區 (0.0) have data: mean 0.5, population std 0.5.
    assert (z["大安區"], z["信義區"]) == (1.0, -1.0)
    assert z["北投區"] == 0.0


def pulse_row(layer: Layer, district: str, entity_id: str, **metrics: object) -> dict[str, object]:
    """A Pulse Snapshot row with only the given metrics set."""
    row: dict[str, object] = dict.fromkeys(PULSE_SCHEMA)
    row.update(captured_at=T0, layer=layer, entity_id=entity_id, district=district)
    row.update(is_fallback=False, is_synthetic=False, **metrics)
    return row


def snapshot(*rows: dict[str, object]) -> pl.LazyFrame:
    return pl.DataFrame(list(rows), schema=PULSE_SCHEMA).lazy()


def test_district_pulses_combine_parking_saturation_pm25_and_temperature() -> None:
    pulse = snapshot(
        pulse_row("Parking", "大安區", "p1", capacity=100, available=25),
        pulse_row("Parking", "大安區", "p2", capacity=300, available=0),
        pulse_row("AirBox", "大安區", "a1", pm25=10.0, temp_c=20.0),
        pulse_row("AirBox", "大安區", "a2", pm25=20.0, temp_c=22.0),
        pulse_row("AirBox", "信義區", "a3", pm25=40.0, temp_c=25.0),
    )

    pulses = summarize_district_pulses(pulse, active_layer="Parking")
    by_district = {row["district"]: row for row in pulses.iter_rows(named=True)}

    # Occupied spaces over all spaces: (75 + 300) / 400, not the mean of 0.75 and 1.0.
    assert by_district["大安區"]["parking_saturation"] == 0.9375
    assert (by_district["大安區"]["avg_pm25"], by_district["大安區"]["avg_temp_c"]) == (15.0, 21.0)
    assert by_district["大安區"]["active_entities"] == 2  # Parking Lots, the active Layer
    assert by_district["信義區"]["parking_saturation"] is None
    assert by_district["信義區"]["active_entities"] == 0


def test_active_entities_count_the_active_layer() -> None:
    pulse = snapshot(
        pulse_row("Parking", "大安區", "p1", capacity=100, available=25),
        pulse_row("AirBox", "大安區", "a1", pm25=10.0),
        pulse_row("AirBox", "大安區", "a2", pm25=20.0),
    )

    pulses = summarize_district_pulses(pulse, active_layer="AirBox", selected_district="大安區")

    assert pulses["active_entities"].item() == 2


def one_reading_per_district(layer: Layer, outlier: str) -> pl.LazyFrame:
    def reading(i: int, district: str) -> dict[str, object]:
        high = district == outlier
        if layer == "Parking":
            return pulse_row(layer, district, f"e{i}", capacity=10, available=0 if high else 10)
        return pulse_row(layer, district, f"e{i}", pm25=35.0 if high else 5.0)

    return snapshot(*(reading(i, d) for i, d in enumerate(TAIPEI_DISTRICTS)))


@pytest.mark.parametrize("layer", ["Parking", "AirBox"])
def test_spatial_anomaly_follows_the_active_layers_metric(layer: Layer) -> None:
    pulses = summarize_district_pulses(one_reading_per_district(layer, "內湖區"), active_layer=layer)
    z = dict(zip(pulses["district"], pulses["spatial_anomaly"], strict=True))

    # One high District against eleven equal ones: z = sqrt(11) whatever the scale.
    assert z["內湖區"] == pytest.approx(11**0.5)
    assert z["大安區"] == pytest.approx(-(11**-0.5))


def test_temporal_series_tracks_the_selected_districts_metric_oldest_first() -> None:
    later = T0 + timedelta(minutes=1)
    pulse = pl.DataFrame(
        [
            {**pulse_row("Parking", "大安區", "p1", capacity=10, available=5), "captured_at": later},
            pulse_row("Parking", "大安區", "p1", capacity=10, available=10),
            pulse_row("Parking", "信義區", "p2", capacity=10, available=0),
        ],
        schema=PULSE_SCHEMA,
    ).lazy()

    citywide = query_temporal_series(pulse, active_layer="Parking")
    district = query_temporal_series(pulse, active_layer="Parking", selected_district="大安區")

    assert citywide["captured_at"].to_list() == [T0, later]
    assert citywide["value"].to_list() == [0.5, 0.5]  # 10 of 20 spaces, then 5 of 10
    assert district["value"].to_list() == [0.0, 0.5]


def test_an_overreporting_lot_cannot_push_saturation_outside_0_and_1() -> None:
    # 25 free spaces reported for a 10-space lot: it counts as empty, not as -1.5 full.
    pulse = snapshot(pulse_row("Parking", "大安區", "p1", capacity=10, available=25))

    district = summarize_district_pulses(pulse, active_layer="Parking", selected_district="大安區")
    series = query_temporal_series(pulse, active_layer="Parking")

    assert district["parking_saturation"].item() == 0.0
    assert series["value"].to_list() == [0.0]


def test_temporal_series_skips_snapshots_without_readings() -> None:
    later = T0 + timedelta(minutes=1)
    pulse = pl.DataFrame(
        [
            pulse_row("AirBox", "大安區", "a1", pm25=12.0),
            {**pulse_row("AirBox", "大安區", "a1", pm25=None), "captured_at": later},
        ],
        schema=PULSE_SCHEMA,
    ).lazy()

    series = query_temporal_series(pulse, active_layer="AirBox")

    assert series["captured_at"].to_list() == [T0]
    assert series["value"].to_list() == [12.0]


def test_latest_entities_are_the_newest_snapshot_rows_of_the_active_layer() -> None:
    later = T0 + timedelta(minutes=1)
    pulse = pl.DataFrame(
        [
            pulse_row("Parking", "大安區", "old", capacity=10, available=1),
            {**pulse_row("Parking", "大安區", "p1", capacity=10, available=5), "captured_at": later},
            {**pulse_row("Parking", "信義區", "p2", capacity=10, available=0), "captured_at": later},
            {**pulse_row("AirBox", "大安區", "a1", pm25=9.0), "captured_at": later},
        ],
        schema=PULSE_SCHEMA,
    ).lazy()

    entities = query_latest_entities(pulse, active_layer="Parking")

    assert sorted(entities["entity_id"]) == ["p1", "p2"]
    assert set(entities["captured_at"]) == {later}


def test_latest_entities_narrow_by_selected_district_and_brushed_ids() -> None:
    pulse = snapshot(
        pulse_row("YouBike", "大安區", "s1"),
        pulse_row("YouBike", "大安區", "s2"),
        pulse_row("YouBike", "信義區", "s3"),
    )

    in_district = query_latest_entities(pulse, active_layer="YouBike", selected_district="大安區")
    brushed = query_latest_entities(pulse, active_layer="YouBike", brushed_ids=["s2", "s3"])
    both = query_latest_entities(
        pulse, active_layer="YouBike", selected_district="大安區", brushed_ids=["s2", "s3"]
    )
    nothing_brushed = query_latest_entities(pulse, active_layer="YouBike", brushed_ids=[])

    assert sorted(in_district["entity_id"]) == ["s1", "s2"]
    assert sorted(brushed["entity_id"]) == ["s2", "s3"]
    assert both["entity_id"].to_list() == ["s2"]
    # An empty brush is a selection of nothing, not the absence of a brush.
    assert nothing_brushed.height == 0


def test_bike_fill_stays_within_0_and_1_when_a_station_overreports() -> None:
    # 12 bikes reported at a 10-dock station: it counts as full, not as 1.2.
    frame = parse_youbike(youbike_payload(station("over", docks=10, bikes=12)), T0)

    assert frame["bike_fill"].to_list() == [1.0]
    assert frame["station_stress"].to_list() == [True]  # a full station is dock-starved


def test_district_pulses_average_air_sensor_humidity() -> None:
    pulse = snapshot(
        pulse_row("AirBox", "大安區", "a1", pm25=10.0, humidity_pct=60.0),
        pulse_row("AirBox", "大安區", "a2", pm25=20.0, humidity_pct=80.0),
    )

    pulses = summarize_district_pulses(pulse, active_layer="AirBox", selected_district="大安區")

    assert pulses["avg_humidity_pct"].item() == 70.0


def test_youbike_uses_the_newest_readable_taipei_update_for_the_whole_layer() -> None:
    raw = youbike_payload(
        {**station("a"), "updateTime": "2026-12-06 12:00:00"},
        {**station("b"), "updateTime": "2026-12-06 15:59:00"},
        {**station("e"), "updateTime": "2026-12-06 14:00:00"},
        {**station("c"), "updateTime": {"bad": "time"}},
        station("d"),
    )

    frame = parse_youbike(raw, T0)
    assert frame.height == 5
    assert frame["feed_at"].unique().item() == T0 - timedelta(minutes=1)


def test_a_youbike_time_after_the_capture_does_not_hide_an_old_feed() -> None:
    raw = youbike_payload(
        {**station("a"), "updateTime": "2026-10-01 08:00:00"},
        {**station("b"), "updateTime": "2099-01-01 00:00:00"},
    )

    frame = parse_youbike(raw, T0)

    assert frame["entity_id"].to_list() == ["a", "b"]
    assert frame["feed_at"].unique().item().isoformat() == "2026-10-01T00:00:00+00:00"


def test_a_feed_clock_slightly_ahead_of_the_capture_does_not_make_the_feed_look_old() -> None:
    raw = youbike_payload(
        {**station("stuck"), "updateTime": "2026-10-01 08:00:00"},
        {**station("a"), "updateTime": "2026-12-06 16:00:09"},  # stamped after the capture began
    )

    assert parse_youbike(raw, T0)["feed_at"].unique().item() == T0 + timedelta(seconds=9)


@pytest.mark.parametrize(
    ("newest", "feed_at"),
    [
        ("2026-12-06 16:05:00", "2026-12-06T08:05:00+00:00"),
        ("2026-12-06 16:05:01", "2026-10-01T00:00:00+00:00"),
    ],
)
def test_a_feed_time_counts_up_to_five_minutes_after_the_capture(newest: str, feed_at: str) -> None:
    raw = youbike_payload(
        {**station("a"), "updateTime": "2026-10-01 08:00:00"},
        {**station("b"), "updateTime": newest},
    )

    assert parse_youbike(raw, T0)["feed_at"].unique().item().isoformat() == feed_at


def test_a_youbike_feed_with_only_wrong_future_times_keeps_the_newest() -> None:
    raw = youbike_payload(
        {**station("a"), "updateTime": "2098-01-01 08:00:00"},
        {**station("b"), "updateTime": "2099-01-01 08:00:00"},
    )

    feed_at = parse_youbike(raw, T0)["feed_at"].unique().item()
    assert feed_at.isoformat() == "2099-01-01T00:00:00+00:00"


@pytest.mark.parametrize(
    "dropped", [station("inactive", active="0"), station("outside", lat=24.0)], ids=["inactive", "outside"]
)
def test_the_youbike_feed_time_ignores_stations_that_are_dropped(dropped: dict[str, object]) -> None:
    raw = youbike_payload(
        {**dropped, "updateTime": "2026-12-06 15:59:00"},
        {**station("kept"), "updateTime": "2026-10-01 08:00:00"},
    )

    frame = parse_youbike(raw, T0)

    assert frame["entity_id"].to_list() == ["kept"]
    assert frame["feed_at"].item().isoformat() == "2026-10-01T00:00:00+00:00"


def test_a_null_record_preserves_the_valid_station_and_its_time() -> None:
    raw = json.dumps([{**station("a"), "updateTime": "2026-12-06 16:00:00"}, None]).encode()

    frame = parse_youbike(raw, T0)
    assert frame["entity_id"].to_list() == ["a"]
    assert frame["feed_at"].item() == T0


@pytest.mark.parametrize(
    "malformed",
    [
        "not an object",
        {k: v for k, v in station("bad").items() if k != "sno"},
        station("bad") | {"sno": None},
        station("bad") | {"sno": ["500101001"]},
        station("bad") | {"sno": "\ud800"},
        station("bad") | {"latitude": "abc"},
        station("bad") | {"longitude": {"lon": 121.54}},
        station("bad") | {"latitude": 10**400},
        station("bad") | {"latitude": float("nan")},
        station("bad") | {"Quantity": "x"},
        station("bad") | {"Quantity": 10**12},
        station("bad") | {"act": ["1"]},
    ],
)
def test_a_malformed_bike_station_costs_only_itself(malformed: object) -> None:
    raw = json.dumps([station("a"), malformed, station("b")]).encode()

    frame = parse_youbike(raw, T0, live=True)

    assert frame["entity_id"].to_list() == ["a", "b"]
    assert frame["bike_fill"].to_list() == [0.5, 0.5]
    assert dict(frame.schema) == PULSE_SCHEMA
    tied = json.dumps([station("a"), malformed]).encode()
    assert parse_youbike(tied, T0)["entity_id"].to_list() == ["a"]
    with pytest.raises(ValueError, match="1 of 2"):
        parse_youbike(tied, T0, live=True)


def test_a_live_youbike_feed_survives_an_oversized_integer_in_one_station() -> None:
    first, last = station("a", bikes=2), station("b", bikes=7)
    bad = station("bad") | {"Quantity": OVERSIZED}

    frame = parse_youbike(oversize(youbike_payload(first, bad, last)), T0, live=True)

    assert frame.select("entity_id", "bike_fill").rows() == [("a", 0.2), ("b", 0.7)]
    with pytest.raises(ValueError, match="1 of 2"):  # the bad station still counts as eligible
        parse_youbike(oversize(youbike_payload(first, bad)), T0, live=True)


@pytest.mark.parametrize("levels", TOO_DEEP)
def test_a_live_youbike_feed_survives_a_deeply_nested_value_in_one_station(levels: int) -> None:
    first, last = station("a", bikes=2), station("b", bikes=7)
    bad = station("bad") | {"extra": {"unused": NESTED}}

    frame = parse_youbike(nest(youbike_payload(first, bad, last), levels), T0, live=True)

    assert frame.select("entity_id", "bike_fill").rows() == [("a", 0.2), ("b", 0.7)]
    with pytest.raises(ValueError, match="1 of 2"):  # the bad station still counts as eligible
        parse_youbike(nest(youbike_payload(first, bad), levels), T0, live=True)


def test_a_deep_station_with_a_missing_bracket_never_swallows_the_ones_after_it() -> None:
    # A later stray bracket evens out the count, so only the bracket types show the damage.
    broken = b'{"x": ' + b"[" * 100 + b"]" * 99 + b"}"
    good = [json.dumps(station(sno)).encode() for sno in "abcdef"]
    raw = b"[" + b",".join([*good[:3], broken, *good[3:5], b'{"y": 1}}', good[5]]) + b"]"

    with pytest.raises(ValueError):
        parse_youbike(raw, T0, live=True)


def test_a_value_nested_up_to_64_levels_keeps_its_station() -> None:
    # The station itself is the first level.
    raw = youbike_payload(station("a"), station("b") | {"extra": NESTED})

    assert parse_youbike(nest(raw, 63), T0)["entity_id"].to_list() == ["a", "b"]
    assert parse_youbike(nest(raw, 64), T0)["entity_id"].to_list() == ["a"]


def test_brackets_inside_text_are_not_nesting() -> None:
    name = '\\"' + "[{" * 100

    frame = parse_youbike(youbike_payload(station("a") | {"sna": name}, station("b")), T0)

    assert frame.select("entity_id", "name").rows() == [("a", name), ("b", "YouBike2.0_b")]


@pytest.mark.parametrize("raw", [b"[" * 100_000, b'[{"sno": ' + b"[" * 100_000, b'[{"sno": "a'])
def test_a_youbike_feed_that_is_cut_off_is_rejected(raw: bytes) -> None:
    with pytest.raises((ValueError, RecursionError)):  # the Writer falls back on either
        parse_youbike(raw, T0)


def test_an_oversized_integer_costs_only_its_station_under_the_lowest_process_limit() -> None:
    limit = sys.get_int_max_str_digits()
    raw = youbike_payload(station("a"), station("bad") | {"Quantity": 10**640})  # 641 digits
    sys.set_int_max_str_digits(640)
    try:
        frame = parse_youbike(raw, T0)
    finally:
        sys.set_int_max_str_digits(limit)

    assert frame["entity_id"].to_list() == ["a"]


@pytest.mark.parametrize("bikes", ["x", True, -1, 2.5, 10**12, float("nan"), [5]])
def test_an_unusable_bike_count_is_null_and_keeps_the_station(bikes: object) -> None:
    raw = youbike_payload(station("a"), station("b") | {"available_rent_bikes": bikes})

    rows = parse_youbike(raw, T0).select("available", "bike_fill", "station_stress").rows()

    assert rows == [(5, 0.5, False), (None, None, None)]


@pytest.mark.parametrize(
    "count",
    [{"available_rent_bikes": "x"}, {"available_rent_bikes": None}, {"bikes": 5}],
    ids=["unusable", "null", "field-renamed"],
)
def test_a_youbike_feed_without_one_usable_bike_count_is_rejected(count: dict[str, object]) -> None:
    unreadable = station("a")
    del unreadable["available_rent_bikes"]
    raw = youbike_payload(unreadable | count, unreadable | count | {"sno": "b"})

    with pytest.raises(ValueError, match="no usable bike count"):
        parse_youbike(raw, T0)


def test_an_unusable_station_name_is_null_and_numbers_sent_as_text_still_count() -> None:
    raw = youbike_payload(
        station("a") | {"sna": {"zh": "站"}},
        station("b") | {"Quantity": "10", "available_rent_bikes": "5", "act": 1},
    )

    frame = parse_youbike(raw, T0)

    assert frame["name"].to_list() == [None, "YouBike2.0_b"]
    assert frame["bike_fill"].to_list() == [0.5, 0.5]


def test_bike_stations_with_non_district_sarea_map_to_nearest_district() -> None:
    frame = parse_youbike(
        youbike_payload(
            station("500119005", "臺大公館校區", lat=25.01493, lon=121.53044),
            station("unknown-north", "未知園區", lat=25.1029, lon=121.5249),
            station("official-edge", "中正區", lat=25.0267, lon=121.5436),
        ),
        T0,
    )

    districts = dict(zip(frame["entity_id"], frame["district"], strict=True))
    assert districts == {
        "500119005": "大安區",
        "unknown-north": "士林區",
        "official-edge": "中正區",
    }
    assert dict(frame.schema) == PULSE_SCHEMA


def test_bike_station_handles_null_blank_and_whitespace_padded_sarea() -> None:
    frame = parse_youbike(
        youbike_payload(
            station("null-sarea", lat=25.0324, lon=121.5183) | {"sarea": None},
            station("empty-sarea", "", lat=24.9897, lon=121.5705),
            station("blank-sarea", "   ", lat=25.0553, lon=121.6170),
            station("padded-official", " 信義區 ", lat=25.0267, lon=121.5436),
        ),
        T0,
    )

    districts = dict(zip(frame["entity_id"], frame["district"], strict=True))
    assert districts == {
        "null-sarea": "中正區",
        "empty-sarea": "文山區",
        "blank-sarea": "南港區",
        "padded-official": "信義區",
    }


def test_bike_station_with_missing_or_all_null_sarea_maps_to_nearest_district() -> None:
    without_key = {
        k: v for k, v in station("no-key", lat=25.01493, lon=121.53044).items() if k != "sarea"
    }
    outside_without_key = {
        k: v for k, v in station("outside", lat=24.90, lon=121.53044).items() if k != "sarea"
    }
    all_null = station("all-null", lat=25.01493, lon=121.53044) | {"sarea": None}

    missing_frame = parse_youbike(youbike_payload(without_key), T0)
    null_frame = parse_youbike(youbike_payload(all_null), T0)
    empty_frame = parse_youbike(youbike_payload(outside_without_key), T0)

    assert missing_frame["district"].to_list() == ["大安區"]
    assert null_frame["district"].to_list() == ["大安區"]
    assert empty_frame.height == 0
    assert dict(empty_frame.schema) == PULSE_SCHEMA


def test_bike_station_with_string_coords_maps_non_district_sarea() -> None:
    payload = youbike_payload(
        station("str-ntu", "臺大公館校區")
        | {"latitude": "25.01493", "longitude": "121.53044"}
    )

    frame = parse_youbike(payload, T0)

    assert frame["district"].to_list() == ["大安區"]
    assert frame["lat"].to_list() == [25.01493]
    assert frame["lon"].to_list() == [121.53044]


def test_bike_station_fallback_respects_taipei_longitude_scale() -> None:
    # (24.95, 121.5) is closer to 文山區 with cos(25.08°) scaling, but 萬華區 without it.
    frame = parse_youbike(
        youbike_payload(station("scaled", "未知園區", lat=24.95, lon=121.5)),
        T0,
    )

    assert frame["district"].to_list() == ["文山區"]


@pytest.mark.parametrize("bad_sarea", [123, True, {"name": "信義區"}, ["信義區"], []])
def test_bike_station_with_non_string_sarea_maps_to_nearest_district(
    bad_sarea: object,
) -> None:
    frame = parse_youbike(
        youbike_payload(station("bad", lat=25.0267, lon=121.5436) | {"sarea": bad_sarea}),
        T0,
    )

    assert frame["district"].to_list() == ["大安區"]


def test_bike_station_handles_mixed_sarea_key_presence_and_filtered_empty() -> None:
    without_key = {
        k: v for k, v in station("no-key", lat=25.01493, lon=121.53044).items() if k != "sarea"
    }
    mixed = parse_youbike(
        youbike_payload(
            without_key,
            station("official", "中正區", lat=25.0267, lon=121.5436),
        ),
        T0,
    )
    outside_with_key = parse_youbike(
        youbike_payload(station("outside", "臺大公館校區", lat=24.90, lon=121.53044)),
        T0,
    )

    districts = dict(zip(mixed["entity_id"], mixed["district"], strict=True))
    assert districts == {"no-key": "大安區", "official": "中正區"}
    assert outside_with_key.height == 0
    assert dict(outside_with_key.schema) == PULSE_SCHEMA
