"""Offline fixture smoke tests for Ticket #2."""

from __future__ import annotations

import gzip
import importlib
import json
from pathlib import Path

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"

TAIPEI_DISTRICTS = {
    "中正區",
    "大同區",
    "中山區",
    "松山區",
    "大安區",
    "萬華區",
    "信義區",
    "士林區",
    "北投區",
    "內湖區",
    "南港區",
    "文山區",
}

YOUBIKE_REQUIRED_KEYS = {
    "sno",
    "sna",
    "sarea",
    "Quantity",
    "available_rent_bikes",
    "available_return_bikes",
    "latitude",
    "longitude",
    "mday",
    "act",
}

AIRBOX_REQUIRED_KEYS = {"gps_lat", "gps_lon", "s_d0", "s_t0", "s_h0", "SiteName"}


def test_core_dependencies_import_offline() -> None:
    for pkg in ("polars", "marimo", "altair", "httpx"):
        assert importlib.import_module(pkg) is not None


def test_youbike_fixture_covers_all_twelve_districts_and_stress_states() -> None:
    path = FIXTURES_DIR / "youbike_immediate.json"
    stations = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(stations, list) and len(stations) > 0

    districts: set[str] = set()
    fills: list[float] = []
    for station in stations:
        assert YOUBIKE_REQUIRED_KEYS.issubset(station.keys())
        districts.add(str(station["sarea"]))
        qty = int(station["Quantity"])
        if str(station["act"]) == "1" and qty > 0:
            fills.append(int(station["available_rent_bikes"]) / qty)

    assert districts == TAIPEI_DISTRICTS
    assert any(fill <= 0.10 for fill in fills)
    assert any(fill >= 0.90 for fill in fills)
    assert any(0.20 < fill < 0.80 for fill in fills)


def test_parking_fixtures_preserve_tcmsv_schema_join_keys_and_minus_nine_sentinel() -> None:
    avail_doc = json.loads((FIXTURES_DIR / "tcmsv_allavailable.json").read_text(encoding="utf-8"))
    desc_doc = json.loads((FIXTURES_DIR / "tcmsv_alldesc.json").read_text(encoding="utf-8"))

    avail_parks = avail_doc["data"]["park"]
    desc_parks = desc_doc["data"]["park"]
    assert isinstance(avail_parks, list) and len(avail_parks) > 0
    assert isinstance(desc_parks, list) and len(desc_parks) > 0

    avail_ids = {str(p["id"]) for p in avail_parks}
    desc_ids = {str(p["id"]) for p in desc_parks}
    assert len(avail_ids & desc_ids) >= 20

    for meta in desc_parks:
        assert {"id", "area", "totalcar", "tw97x", "tw97y"}.issubset(meta.keys())

    assert {str(m["area"]) for m in desc_parks} == TAIPEI_DISTRICTS
    assert any(
        int(p.get("availablecar", 0)) == -9 or int(p.get("availablemotor", 0)) == -9
        for p in avail_parks
    )


def test_airbox_fixture_decompresses_and_includes_in_and_out_of_taipei_bounds() -> None:
    compressed = (FIXTURES_DIR / "airbox_taipei.json.gz").read_bytes()
    payload = json.loads(gzip.decompress(compressed).decode("utf-8"))

    sensors = payload["feeds"]
    assert isinstance(sensors, list) and len(sensors) > 0
    assert payload["num_of_records"] == len(sensors)

    in_bounds = 0
    out_of_bounds = 0
    for sensor in sensors:
        assert AIRBOX_REQUIRED_KEYS.issubset(sensor.keys())
        lat = float(sensor["gps_lat"])
        lon = float(sensor["gps_lon"])
        if 24.95 <= lat <= 25.22 and 121.45 <= lon <= 121.67:
            in_bounds += 1
        else:
            out_of_bounds += 1

    assert in_bounds >= 12
    assert out_of_bounds >= 2
