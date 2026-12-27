"""AirBox Layer transforms: gzip or plain JSON, Taipei Air Sensors only, nearest-centroid District."""

from __future__ import annotations

import json

import polars as pl
import pytest

from analytics.transforms import parse_airbox
from conftest import FIXTURES_DIR, T0


def test_gzipped_fixture_keeps_only_taipei_sensors() -> None:
    frame = parse_airbox((FIXTURES_DIR / "airbox_taipei.json.gz").read_bytes(), T0)

    # 45 records: 5 fall outside the bounds, and 14 of the 40 inside are in New Taipei (#192).
    assert frame.height == 26
    assert frame["pm25"].mean() == pytest.approx(2.0, abs=0.05)  # 10.6 with New Taipei
    by_district = dict(frame.group_by("district").agg(pl.col("pm25").mean()).iter_rows())
    assert (by_district["南港區"], by_district["萬華區"]) == (0.0, 1.0)  # 74.7 and 18.6 with it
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
    device_id: str, lat: float, lon: float, *, pm25: float = 12.0, area: str | None = "taipei"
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


def airbox_payload(*sensors: dict[str, object]) -> bytes:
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


@pytest.mark.parametrize("version", ["2026-12-06T07:59:00.123456789Z", "2026-12-06T07:59:00z"])
def test_airbox_accepts_utc_versions_with_extra_precision_or_lowercase_z(version: str) -> None:
    raw = json.dumps({"version": version, "feeds": [sensor("a", 25.03, 121.54)]}).encode()

    assert parse_airbox(raw, T0)["feed_at"].item().strftime("%H:%M:%S") == "07:59:00"
