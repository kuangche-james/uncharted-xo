"""AirBox Layer transforms: gzip or plain JSON, Taipei bounds, nearest-centroid District."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from analytics.transforms import parse_airbox

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"
CAPTURED_AT = datetime(2026, 12, 6, 8, 0, tzinfo=UTC)


def test_gzipped_fixture_keeps_sensors_inside_taipei_bounds() -> None:
    frame = parse_airbox((FIXTURES_DIR / "airbox_taipei.json.gz").read_bytes(), CAPTURED_AT)

    # 45 records; 育德, 文林 (west), 九份, 貢寮 (east) and 金山 (north) fall outside the bounds.
    assert frame.height == 40
    assert {"74DA38F7C64C", "74DA38F7C63C", "74DA38F7C5E6", "74DA38F7C5E2", "74DA38F7C592"}.isdisjoint(
        frame["entity_id"].to_list()
    )
    row = frame.filter(entity_id="74DA38F7C616").row(0, named=True)
    assert row["layer"] == "AirBox"
    assert row["name"] == "市立信義國小(2018)"
    assert row["district"] == "信義區"
    assert (row["lat"], row["lon"]) == (25.031, 121.563)
    assert (row["pm25"], row["temp_c"], row["humidity_pct"]) == (0.0, 26.75, 100.0)
    assert row["capacity"] is None
    assert row["parking_saturation"] is None
    assert row["captured_at"] == CAPTURED_AT
    assert row["is_synthetic"] is False


def sensor(device_id: str, lat: float, lon: float, *, pm25: float = 12.0) -> dict[str, object]:
    return {
        "device_id": device_id,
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
    frame = parse_airbox(airbox_payload(sensor("s", lat, lon)), CAPTURED_AT, is_fallback=True)

    assert frame["district"].to_list() == [district]
    assert frame["is_fallback"].to_list() == [True]


def test_sensors_without_coordinates_are_dropped() -> None:
    placeless = sensor("no-gps", 25.03, 121.54)
    del placeless["gps_lat"]

    frame = parse_airbox(airbox_payload(placeless, sensor("ok", 25.03, 121.54)), CAPTURED_AT)

    assert frame["entity_id"].to_list() == ["ok"]


def test_an_empty_feed_yields_no_rows() -> None:
    assert parse_airbox(airbox_payload(), CAPTURED_AT).height == 0
