"""AirBox Layer transforms: gzip or plain JSON, Taipei Air Sensors only, nearest-centroid District."""

from __future__ import annotations

import json

import polars as pl
import pytest

from analytics.transforms import parse_airbox
from conftest import FIXTURES_DIR, NESTED, OVERSIZED, T0, TOO_DEEP, nest, oversize


def test_gzipped_fixture_keeps_only_taipei_sensors() -> None:
    frame = parse_airbox((FIXTURES_DIR / "airbox_taipei.json.gz").read_bytes(), T0)

    # Of 45 sensors, 40 are in bounds, 26 also say taipei and 24 are in the city.
    assert frame.height == 24
    assert frame["pm25"].mean() == pytest.approx(47 / 24)
    assert {"08BEAC44E7C2", "74DA38F6FF28"}.isdisjoint(frame["entity_id"])
    by_district = dict(frame.group_by("district").agg(pl.col("pm25").mean()).iter_rows())
    assert by_district["南港區"] == 0.0
    assert "萬華區" not in by_district
    row = frame.filter(entity_id="74DA38F7C616").row(0, named=True)
    assert row["layer"] == "AirBox"
    assert row["name"] == "市立信義國小(2018)"
    assert row["district"] == "信義區"
    assert (row["lat"], row["lon"]) == (25.031, 121.563)
    assert (row["pm25"], row["temp_c"], row["humidity_pct"]) == (0.0, 26.75, 100.0)
    assert row["capacity"] is None
    assert row["parking_saturation"] is None
    assert row["captured_at"] == T0
    assert row["is_synthetic"] is False


def sensor(
    device_id: str | int, lat: float, lon: float, *, pm25: float = 12.0, area: str | None = "taipei"
) -> dict[str, object]:
    return {
        "device_id": device_id,
        **({} if area is None else {"area": area}),
        "SiteName": f"site {device_id}",
        "gps_lat": lat,
        "gps_lon": lon,
        "s_d0": pm25,
        "s_t0": 21.5,
        "s_h0": 70.0,
        "timestamp": "2026-12-06T07:58:00Z",
    }


def airbox_payload(*sensors: object) -> bytes:
    return json.dumps({"source": "last-all-airbox by IIS-NRL", "feeds": list(sensors)}).encode("utf-8")


@pytest.mark.parametrize(
    ("lat", "lon", "district"),
    [
        (25.1029, 121.5249, "士林區"),  # on the 士林區 centroid
        (24.9897, 121.5705, "文山區"),  # on the 文山區 centroid
        (25.0560, 121.6150, "南港區"),  # 0.002° from 南港區, 0.037° from 內湖區
        (25.0290, 121.5000, "萬華區"),  # 0.003° from 萬華區, 0.019° from 中正區
    ],
)
def test_plain_json_sensors_map_to_the_nearest_district_centroid(
    lat: float, lon: float, district: str
) -> None:
    frame = parse_airbox(airbox_payload(sensor("s", lat, lon)), T0, is_fallback=True)

    assert frame["district"].to_list() == [district]
    assert frame["is_fallback"].to_list() == [True]


def test_a_sensor_labelled_taipei_but_outside_the_bounds_is_dropped() -> None:
    # The live Feed has 新科路, labelled `taipei` at 24.211, 120.609 (Taichung).
    frame = parse_airbox(
        airbox_payload(sensor("far", 24.211, 120.609), sensor("ok", 25.03, 121.54)), T0
    )

    assert frame["entity_id"].to_list() == ["ok"]


def test_sensors_without_coordinates_are_dropped() -> None:
    placeless = sensor("no-gps", 25.03, 121.54)
    del placeless["gps_lat"]

    frame = parse_airbox(airbox_payload(placeless, sensor("ok", 25.03, 121.54)), T0)

    assert frame["entity_id"].to_list() == ["ok"]


@pytest.mark.parametrize("area", ["new_taipei", "NA", None])
def test_a_sensor_the_feed_does_not_place_in_taipei_is_dropped(area: str | None) -> None:
    frame = parse_airbox(
        airbox_payload(sensor("elsewhere", 25.03, 121.54, area=area), sensor("ok", 25.03, 121.54)), T0
    )

    assert frame["entity_id"].to_list() == ["ok"]


def without_device_id() -> dict[str, object]:
    record = sensor("x", 25.03, 121.54)
    del record["device_id"]
    return record


@pytest.mark.parametrize(
    "malformed",
    [
        without_device_id(),
        {**sensor("x", 25.03, 121.54), "device_id": None},
        {**sensor("x", 25.03, 121.54), "device_id": ""},
        {**sensor("x", 25.03, 121.54), "device_id": ["x"]},
        {**sensor("x", 25.03, 121.54), "device_id": "\ud800"},  # half a surrogate pair
        "not a record",
        None,
    ],
)
def test_a_record_that_names_no_sensor_costs_only_itself(malformed: object) -> None:
    first = sensor("a", 25.03, 121.54, pm25=7.0)
    last = sensor("b", 25.03, 121.54, pm25=19.0)

    frame = parse_airbox(airbox_payload(first, malformed, last), T0, live=True)

    assert frame.select("entity_id", "pm25").rows() == [("a", 7.0), ("b", 19.0)]
    tied = airbox_payload(malformed, last)
    assert parse_airbox(tied, T0)["entity_id"].to_list() == ["b"]
    with pytest.raises(ValueError, match="1 of 2"):
        parse_airbox(tied, T0, live=True)


UNUSABLE_NUMBERS = [
    "N/A",
    "12.5",
    True,
    [12.5],
    float("nan"),
    float("inf"),
    float("-inf"),
    1e200,  # finite, but its square is not
    pytest.param(10**400, id="huge-int"),
]


def test_a_numeric_device_id_still_names_its_sensor() -> None:
    frame = parse_airbox(airbox_payload(sensor(123, 25.03, 121.54)), T0)

    assert frame["entity_id"].to_list() == ["123"]


@pytest.mark.parametrize("value", UNUSABLE_NUMBERS)
def test_an_unusable_reading_is_null_and_keeps_the_sensors_other_readings(value: object) -> None:
    bad = {**sensor("bad", 25.03, 121.54), "s_d0": value}

    frame = parse_airbox(airbox_payload(bad, sensor("ok", 25.03, 121.54)), T0)

    assert frame.select("entity_id", "pm25", "temp_c", "humidity_pct").rows() == [
        ("bad", None, 21.5, 70.0),
        ("ok", 12.0, 21.5, 70.0),
    ]


def test_an_oversized_integer_reading_is_unusable_in_a_live_airbox_feed() -> None:
    first, last = sensor("a", 25.03, 121.54), sensor("b", 25.03, 121.54, pm25=9.0)
    bad = {**sensor("bad", 25.03, 121.54), "s_d0": OVERSIZED}

    frame = parse_airbox(oversize(airbox_payload(first, bad, last)), T0, live=True)

    assert frame.select("entity_id", "pm25", "temp_c").rows() == [
        ("a", 12.0, 21.5),
        ("bad", None, 21.5),
        ("b", 9.0, 21.5),
    ]
    # It is a reading that can't be used, not a missing one, so it counts against the majority.
    with pytest.raises(ValueError, match="1 of 2"):
        parse_airbox(oversize(airbox_payload(first, bad)), T0, live=True)


@pytest.mark.parametrize("levels", TOO_DEEP)
def test_a_live_airbox_feed_survives_a_deeply_nested_value_in_one_record(levels: int) -> None:
    first, last = sensor("a", 25.03, 121.54), sensor("b", 25.03, 121.54, pm25=9.0)
    bad = {**sensor("bad", 25.03, 121.54), "extra": NESTED}

    frame = parse_airbox(nest(airbox_payload(first, bad, last), levels), T0, live=True)

    assert frame.select("entity_id", "pm25").rows() == [("a", 12.0), ("b", 9.0)]
    with pytest.raises(ValueError, match="1 of 2"):
        parse_airbox(nest(airbox_payload(first, bad), levels), T0, live=True)


def test_a_feed_whose_every_pm25_is_unusable_is_rejected() -> None:
    # Such as a Feed that starts quoting its numbers: its Layer must fall back, not go blank.
    feeds = [{**sensor(str(i), 25.03, 121.54), "s_d0": "12.5"} for i in range(2)]

    with pytest.raises(ValueError, match="PM2.5"):
        parse_airbox(airbox_payload(*feeds), T0)


def test_a_feed_that_reports_no_pm25_keeps_its_sensors() -> None:
    silent = {**sensor("a", 25.03, 121.54), "s_d0": None}
    outside = sensor("far", 24.211, 120.609)  # reports PM2.5, but not from Taipei
    broken_outside = {**outside, "s_d0": "N/A"}

    frame = parse_airbox(airbox_payload(silent, outside, broken_outside), T0)

    assert frame.select("entity_id", "pm25").rows() == [("a", None)]


@pytest.mark.parametrize(("key", "column"), [("s_t0", "temp_c"), ("s_h0", "humidity_pct")])
@pytest.mark.parametrize("value", ["N/A", float("nan")])
def test_an_unusable_temperature_or_humidity_is_null_and_keeps_the_pm25(
    key: str, column: str, value: object
) -> None:
    frame = parse_airbox(airbox_payload({**sensor("bad", 25.03, 121.54), key: value}), T0)

    assert frame.select("pm25", column).rows() == [(12.0, None)]


@pytest.mark.parametrize("key", ["gps_lat", "gps_lon"])
@pytest.mark.parametrize("value", UNUSABLE_NUMBERS)
def test_a_sensor_with_an_unusable_coordinate_is_dropped_alone(key: str, value: object) -> None:
    bad = {**sensor("bad", 25.03, 121.54), key: value}

    frame = parse_airbox(airbox_payload(bad, sensor("ok", 25.03, 121.54)), T0)

    assert frame["entity_id"].to_list() == ["ok"]


@pytest.mark.parametrize("name", [True, ["x"], "\ud800"])
def test_an_unusable_site_name_is_null_and_keeps_the_sensor(name: object) -> None:
    bad = {**sensor("bad", 25.03, 121.54), "SiteName": name}

    frame = parse_airbox(airbox_payload(bad), T0)

    assert frame.select("entity_id", "name", "pm25").rows() == [("bad", None, 12.0)]


def test_an_empty_feed_yields_no_rows() -> None:
    assert parse_airbox(airbox_payload(), T0).height == 0


def test_airbox_records_the_feed_version_in_utc() -> None:
    frame = parse_airbox((FIXTURES_DIR / "airbox_taipei.json.gz").read_bytes(), T0)

    assert frame["feed_at"].unique().item().isoformat() == "2026-09-01T16:11:03+00:00"


@pytest.mark.parametrize("version", [None, "bad", "2026-12-06T08:00:00+00:99"])
def test_unreadable_version_uses_the_newest_readable_airbox_timestamp(version: str | None) -> None:
    readings = [
        {**sensor(str(i), 25.03, 121.54), "timestamp": stamp}
        for i, stamp in enumerate(
            ["2026-12-06T07:00:00Z", "bad", "2026-12-06T07:59:00Z", "2026-12-06T06:00:00Z"]
        )
    ]
    raw = json.dumps({"version": version, "feeds": readings}).encode()

    assert parse_airbox(raw, T0)["feed_at"].unique().item().isoformat() == "2026-12-06T07:59:00+00:00"


@pytest.mark.parametrize(
    "dropped",
    [
        sensor("new-taipei", 25.03, 121.54, area="newtaipei"),
        sensor("out-of-bounds", 24.0, 121.54),
        sensor("no-position", 25.03, 121.54) | {"gps_lat": None},
    ],
    ids=["new-taipei", "out-of-bounds", "no-position"],
)
def test_the_fallback_feed_time_ignores_sensors_that_are_dropped(dropped: dict[str, object]) -> None:
    kept = sensor("kept", 25.03, 121.54) | {"timestamp": "2026-09-01T00:00:00Z"}

    frame = parse_airbox(airbox_payload(dropped, kept), T0)

    assert frame["entity_id"].to_list() == ["kept"]
    assert frame["feed_at"].item().isoformat() == "2026-09-01T00:00:00+00:00"


@pytest.mark.parametrize("version", [None, "2099-01-01T00:00:00Z"])
def test_an_airbox_time_after_the_capture_does_not_hide_an_old_feed(version: str | None) -> None:
    old = sensor("old", 25.03, 121.54) | {"timestamp": "2026-09-01T00:00:00Z"}
    future = sensor("future", 25.03, 121.54) | {"timestamp": "2099-01-01T00:00:00Z"}
    raw = json.dumps({"version": version, "feeds": [old, future]}).encode()

    assert parse_airbox(raw, T0)["feed_at"].unique().item().isoformat() == "2026-09-01T00:00:00+00:00"


@pytest.mark.parametrize("version", ["2026-12-06T07:59:00.123456789Z", "2026-12-06T07:59:00z"])
def test_airbox_accepts_utc_versions_with_extra_precision_or_lowercase_z(version: str) -> None:
    raw = json.dumps({"version": version, "feeds": [sensor("a", 25.03, 121.54)]}).encode()

    assert parse_airbox(raw, T0)["feed_at"].item().strftime("%H:%M:%S") == "07:59:00"


def test_taipei_label_does_not_admit_sensors_across_the_river() -> None:
    payload = airbox_payload(
        sensor("08BEAC44E7C2", 25.0036, 121.4625),
        sensor("08BEAC0AB0E8", 25.0558, 121.4611),
        sensor("74DA38F7C616", 25.031, 121.563),  # 市立信義國小
    )

    assert parse_airbox(payload, T0)["entity_id"].to_list() == ["74DA38F7C616"]


def test_airbox_includes_the_city_boundary_and_distinguishes_the_two_banks() -> None:
    payload = airbox_payload(
        sensor("west", 25.029, 121.48624),
        sensor("east", 25.029, 121.48628),
        sensor("north-vertex", 25.210172625, 121.559749554),
        sensor("edge-midpoint", 25.029762443, 121.66424783),
    )

    assert parse_airbox(payload, T0)["entity_id"].to_list() == [
        "east",
        "north-vertex",
        "edge-midpoint",
    ]
