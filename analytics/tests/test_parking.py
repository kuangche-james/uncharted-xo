"""Parking Layer transforms: TCMSV join, sentinel filtering, TWD97 projection, Parking Saturation."""

from __future__ import annotations

import json

import pytest

from analytics.transforms import parse_parking
from conftest import FIXTURES_DIR, NESTED, OVERSIZED, T0, TOO_DEEP, nest, oversize

# Expected WGS84 positions from pyproj (EPSG:3826 -> EPSG:4326), computed once outside the
# project: lots spread from the south (文山區) to the north (士林區) of the city.
PYPROJ_WGS84 = {
    "TPE0011": (25.0440407, 121.5105874),  # 中正區, tw97 (301520.743, 2770752.78)
    "TPE0055": (25.1115267, 121.5317436),  # 士林區, tw97 (303626.137, 2778236.16)
    "TPE0065": (24.9895490, 121.5696600),  # 文山區, tw97 (307506.9542, 2764740.766)
}
# One metre is about 9e-6 degrees here; 1e-6 keeps the projection well under that.
DEGREE_TOLERANCE = 1e-6


def fixture_parking() -> tuple[bytes, bytes]:
    return (
        (FIXTURES_DIR / "tcmsv_allavailable.json").read_bytes(),
        (FIXTURES_DIR / "tcmsv_alldesc.json").read_bytes(),
    )


def test_twd97_lots_project_onto_the_same_wgs84_points_as_pyproj() -> None:
    frame = parse_parking(*fixture_parking(), T0)

    for lot_id, (lat, lon) in PYPROJ_WGS84.items():
        row = frame.filter(entity_id=lot_id).row(0, named=True)
        assert row["lat"] == pytest.approx(lat, abs=DEGREE_TOLERANCE), lot_id
        assert row["lon"] == pytest.approx(lon, abs=DEGREE_TOLERANCE), lot_id


def test_fixture_lots_join_metadata_and_drop_the_minus_9_sentinel() -> None:
    frame = parse_parking(*fixture_parking(), T0)

    # 48 lots in both files; TPE0040 reports availablecar == -9.
    assert frame.height == 47
    assert "TPE0040" not in frame["entity_id"].to_list()
    row = frame.filter(entity_id="TPE0011").row(0, named=True)
    assert row["layer"] == "Parking"
    assert row["name"] == "中山堂地下停車場"
    assert row["district"] == "中正區"
    assert (row["capacity"], row["available"]) == (441, 4)
    assert row["parking_saturation"] == pytest.approx(437 / 441)
    assert row["captured_at"] == T0
    assert row["bike_fill"] is None
    assert row["is_fallback"] is False
    assert row["is_synthetic"] is False


def lot_pair(
    lot_id: str,
    *,
    total: int = 100,
    available: int = 25,
    x: str = "301520.743",
    y: str = "2770752.78",
) -> tuple[dict[str, object], dict[str, object]]:
    avail = {"id": lot_id, "availablecar": available, "availablemotor": -9}
    desc = {
        "id": lot_id,
        "area": "中正區",
        "name": f"lot {lot_id}",
        "totalcar": total,
        "tw97x": x,
        "tw97y": y,
    }
    return avail, desc


def tcmsv_payloads(
    pairs: list[tuple[dict[str, object], dict[str, object]]],
    *,
    extra_avail: list[dict[str, object]] = (),
) -> tuple[bytes, bytes]:
    avail = [a for a, _ in pairs] + list(extra_avail)
    desc = [d for _, d in pairs]

    def wrap(parks: list[dict[str, object]]) -> bytes:
        payload = {"data": {"UPDATETIME": "2026-12-06 16:00:00", "park": parks}}
        return json.dumps(payload, ensure_ascii=False).encode("utf-8")

    return wrap(avail), wrap(desc)


def test_lots_without_capacity_metadata_or_outside_taipei_are_dropped() -> None:
    avail, desc = tcmsv_payloads(
        [
            lot_pair("kept", total=100, available=25),
            lot_pair("zero-capacity", total=0, available=0),
            lot_pair("negative-capacity", total=-9, available=3),
            lot_pair("kaohsiung", x="179000.0", y="2502000.0"),  # TWD97 for Kaohsiung
        ],
        extra_avail=[{"id": "no-metadata", "availablecar": 10}],
    )

    frame = parse_parking(avail, desc, T0, is_fallback=True)

    assert frame["entity_id"].to_list() == ["kept"]
    assert frame["parking_saturation"].to_list() == [0.75]
    assert frame["is_fallback"].to_list() == [True]


def test_parking_saturation_stays_within_0_and_1_when_a_lot_overreports() -> None:
    avail, desc = tcmsv_payloads([lot_pair("over", total=50, available=60)])

    frame = parse_parking(avail, desc, T0)

    assert frame["parking_saturation"].to_list() == [0.0]


def test_an_empty_availability_feed_yields_no_rows() -> None:
    avail, desc = tcmsv_payloads([])

    assert parse_parking(avail, desc, T0).height == 0


def test_lots_missing_a_car_count_are_dropped_and_the_rest_kept() -> None:
    no_available = lot_pair("no-availablecar")
    no_total = lot_pair("no-totalcar")
    del no_available[0]["availablecar"]
    del no_total[1]["totalcar"]
    avail, desc = tcmsv_payloads(
        [lot_pair("kept", total=100, available=25), no_available, no_total]
    )

    frame = parse_parking(avail, desc, T0)

    assert frame["entity_id"].to_list() == ["kept"]
    assert frame["parking_saturation"].to_list() == [0.75]


def test_parking_records_the_availability_time_in_taipei_cst() -> None:
    frame = parse_parking(*fixture_parking(), T0)

    assert frame["feed_at"].unique().item().isoformat() == "2026-10-19T02:26:00+00:00"


@pytest.mark.parametrize(
    ("feed", "change"),
    [
        ("availability", {"id": None}),
        ("availability", {"id": ["bad"]}),
        ("availability", {"availablecar": "x"}),
        ("availability", {"availablecar": True}),
        ("availability", {"availablecar": 10**12}),
        ("metadata", {"id": None}),
        ("metadata", {"totalcar": "x"}),
        ("metadata", {"totalcar": 10**12}),
        ("metadata", {"tw97x": "abc"}),
        ("metadata", {"tw97x": None}),
        ("metadata", {"tw97y": "nan"}),
        ("metadata", {"tw97y": "1e300"}),
    ],
)
def test_a_malformed_lot_costs_only_itself(feed: str, change: dict[str, object]) -> None:
    bad_avail, bad_desc = lot_pair("bad")
    (bad_avail if feed == "availability" else bad_desc).update(change)
    avail, desc = tcmsv_payloads([lot_pair("a"), (bad_avail, bad_desc), lot_pair("b")])

    frame = parse_parking(avail, desc, T0)

    assert frame["entity_id"].to_list() == ["a", "b"]
    assert frame["parking_saturation"].to_list() == [0.75, 0.75]


@pytest.mark.parametrize(
    ("feed", "field"),
    [("availability", "id"), ("availability", "availablecar"), ("metadata", "id"), ("metadata", "totalcar")],
)
def test_an_oversized_integer_costs_only_its_own_lot(feed: str, field: str) -> None:
    bad_avail, bad_desc = lot_pair("bad")
    (bad_avail if feed == "availability" else bad_desc)[field] = OVERSIZED
    avail, desc = tcmsv_payloads([lot_pair("a"), (bad_avail, bad_desc), lot_pair("b")])
    avail, desc = (oversize(avail), desc) if feed == "availability" else (avail, oversize(desc))

    frame = parse_parking(avail, desc, T0)

    assert frame["entity_id"].to_list() == ["a", "b"]
    assert frame["parking_saturation"].to_list() == [0.75, 0.75]


@pytest.mark.parametrize("levels", TOO_DEEP)
@pytest.mark.parametrize("feed", ["availability", "metadata"])
def test_a_deeply_nested_value_costs_only_its_own_lot(feed: str, levels: int) -> None:
    bad_avail, bad_desc = lot_pair("bad")
    (bad_avail if feed == "availability" else bad_desc)["extra"] = NESTED
    avail, desc = tcmsv_payloads([lot_pair("a"), (bad_avail, bad_desc), lot_pair("b")])
    if feed == "availability":
        avail = nest(avail, levels)
    else:
        desc = nest(desc, levels)

    assert parse_parking(avail, desc, T0)["entity_id"].to_list() == ["a", "b"]


def test_a_lot_whose_id_is_empty_in_both_feeds_is_dropped() -> None:
    avail, desc = tcmsv_payloads([lot_pair("a"), lot_pair("")])

    assert parse_parking(avail, desc, T0)["entity_id"].to_list() == ["a"]


def test_a_lot_record_that_is_not_an_object_costs_only_itself() -> None:
    avail, desc = tcmsv_payloads([lot_pair("a"), (None, "lot"), lot_pair("b")])

    assert parse_parking(avail, desc, T0)["entity_id"].to_list() == ["a", "b"]


@pytest.mark.parametrize("area", [None, "", 63, ["中正區"], "未知區"])
def test_a_lot_without_a_usable_area_maps_to_the_nearest_district(area: object) -> None:
    # TPE0011's position, about 1.5 km from the 中正區 centroid and 2.1 km from 萬華區's.
    avail, desc = lot_pair("a")

    frame = parse_parking(*tcmsv_payloads([(avail, desc | {"area": area})]), T0)

    assert frame["district"].to_list() == ["中正區"]


def test_a_lot_without_area_or_name_is_kept_and_counts_sent_as_text_still_count() -> None:
    avail, desc = lot_pair("a")
    del desc["area"], desc["name"]

    frame = parse_parking(
        *tcmsv_payloads([(avail | {"availablecar": "25"}, desc | {"totalcar": "100"})]), T0
    )

    assert frame.select("name", "parking_saturation").rows() == [(None, 0.75)]
