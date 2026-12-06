"""YouBike Layer transforms: Bike Fill, Station Stress, District Pulse metrics."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from analytics.transforms import TAIPEI_DISTRICTS, parse_youbike, summarize_district_pulses

CAPTURED_AT = datetime(2026, 12, 6, 8, 0, tzinfo=UTC)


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
        CAPTURED_AT,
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
        CAPTURED_AT,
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
        CAPTURED_AT,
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
    snapshot = parse_youbike(one_station_per_district({"萬華區"}), CAPTURED_AT)

    pulses = summarize_district_pulses(snapshot.lazy(), active_layer="YouBike")
    z = dict(zip(pulses["district"], pulses["spatial_anomaly"], strict=True))

    # Urgency is 1.0 in one District and 0.0 in eleven: mean 1/12, population std sqrt(11)/12.
    assert z["萬華區"] == pytest.approx(11**0.5)
    assert z["大安區"] == pytest.approx(-(11**-0.5))


def test_spatial_anomaly_is_zero_when_all_districts_are_equal() -> None:
    snapshot = parse_youbike(one_station_per_district(set()), CAPTURED_AT)

    pulses = summarize_district_pulses(snapshot.lazy(), active_layer="YouBike")

    assert pulses["spatial_anomaly"].to_list() == [0.0] * 12


def test_selecting_a_district_keeps_its_citywide_spatial_anomaly() -> None:
    snapshot = parse_youbike(one_station_per_district({"萬華區"}), CAPTURED_AT)

    pulses = summarize_district_pulses(
        snapshot.lazy(), active_layer="YouBike", selected_district="萬華區"
    )

    assert pulses["district"].to_list() == ["萬華區"]
    assert pulses["spatial_anomaly"].item() == pytest.approx(11**0.5)


def test_district_pulses_describe_only_the_newest_pulse_snapshot() -> None:
    older = parse_youbike(youbike_payload(station("a1", bikes=0)), CAPTURED_AT)
    newer = parse_youbike(
        youbike_payload(station("a1", bikes=5)), CAPTURED_AT + timedelta(minutes=1)
    )

    pulses = summarize_district_pulses(
        pl.concat([older, newer]).lazy(), active_layer="YouBike", selected_district="大安區"
    )

    assert pulses["rebalancing_urgency"].item() == 0.0


def test_a_district_without_active_stations_scores_zero_spatial_anomaly() -> None:
    snapshot = parse_youbike(
        youbike_payload(station("a1", "大安區", bikes=0), station("x1", "信義區", bikes=5)),
        CAPTURED_AT,
    )

    pulses = summarize_district_pulses(snapshot.lazy(), active_layer="YouBike")
    z = dict(zip(pulses["district"], pulses["spatial_anomaly"], strict=True))

    # Only 大安區 (1.0) and 信義區 (0.0) have data: mean 0.5, population std 0.5.
    assert (z["大安區"], z["信義區"]) == (1.0, -1.0)
    assert z["北投區"] == 0.0
