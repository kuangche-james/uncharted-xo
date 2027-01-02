"""Pure Polars transforms from raw Taipei payloads to Pulse Snapshot rows and District Pulses."""

from __future__ import annotations

import gzip
import json
import math
import re
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from typing import Any, Literal

import polars as pl

from analytics._taipei import in_taipei_city

type Layer = Literal["YouBike", "Parking", "AirBox"]
type District = Literal[
    "中正區", "大同區", "中山區", "松山區", "大安區", "萬華區",
    "信義區", "士林區", "北投區", "內湖區", "南港區", "文山區",
]  # fmt: skip

LAYERS: tuple[Layer, ...] = ("YouBike", "Parking", "AirBox")
# Where a Layer's rows in a Pulse Snapshot came from: its Layer Origin.
type SourceOrigin = Literal["live", "last_good", "fixture", "empty"]
# The origins a Pulse file stores; an `empty` Layer stores no rows.
STORED_ORIGINS: tuple[SourceOrigin, ...] = ("live", "last_good", "fixture")
TAIPEI_DISTRICTS: tuple[District, ...] = (
    "中正區", "大同區", "中山區", "松山區", "大安區", "萬華區",
    "信義區", "士林區", "北投區", "內湖區", "南港區", "文山區",
)  # fmt: skip

# Static WGS84 (lat, lon) centroids for assigning Air Sensors, and Bike Stations
# and Parking Lots without an official District.
TAIPEI_DISTRICT_CENTROIDS: dict[District, tuple[float, float]] = {
    "中正區": (25.0324, 121.5183),
    "大同區": (25.0631, 121.5133),
    "中山區": (25.0697, 121.5382),
    "松山區": (25.0598, 121.5579),
    "大安區": (25.0267, 121.5436),
    "萬華區": (25.0295, 121.4970),
    "信義區": (25.0306, 121.5720),
    "士林區": (25.1029, 121.5249),
    "北投區": (25.1324, 121.5014),
    "內湖區": (25.0836, 121.5906),
    "南港區": (25.0553, 121.6170),
    "文山區": (24.9897, 121.5705),
}

WGS84_LAT_BOUNDS: tuple[float, float] = (24.95, 25.22)
WGS84_LON_BOUNDS: tuple[float, float] = (121.45, 121.67)

TAIPEI = timezone(timedelta(hours=8))

STRESS_LOW = 0.10
STRESS_HIGH = 0.90

PULSE_SCHEMA: dict[str, pl.DataType] = {
    "captured_at": pl.Datetime("us", "UTC"),
    "layer": pl.Enum(list(LAYERS)),
    "entity_id": pl.String(),
    "name": pl.String(),
    "district": pl.String(),
    "lat": pl.Float64(),
    "lon": pl.Float64(),
    "capacity": pl.Int32(),
    "available": pl.Int32(),
    "bike_fill": pl.Float64(),
    "station_stress": pl.Boolean(),
    "parking_saturation": pl.Float64(),
    "pm25": pl.Float64(),
    "temp_c": pl.Float64(),
    "humidity_pct": pl.Float64(),
    "is_fallback": pl.Boolean(),
    "is_synthetic": pl.Boolean(),
    # Set by PulseEngine after parsing; null in files stored before origins were recorded.
    "origin": pl.Enum(list(STORED_ORIGINS)),
    "feed_at": pl.Datetime("us", "UTC"),
    # True for an unreadable or absent Feed time. Older files have null in both columns.
    "feed_time_missing": pl.Boolean(),
}


def _feed_columns(feed_at: datetime | None) -> tuple[pl.Expr, pl.Expr]:
    return (
        pl.lit(feed_at, PULSE_SCHEMA["feed_at"]).alias("feed_at"),
        pl.lit(feed_at is None).alias("feed_time_missing"),
    )


def _taipei_time(value: object, fmt: str) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value, fmt).replace(tzinfo=TAIPEI).astimezone(UTC)
    except (ValueError, OverflowError):
        return None


# How far past `captured_at` a Feed time may lie and still be right: the capture is stamped before
# the fetch, and the two clocks differ a little.
FEED_CLOCK_SLACK = timedelta(minutes=5)


def _newest_time(times: Iterable[datetime | None], captured_at: datetime) -> datetime | None:
    """The newest readable time. One in the future counts only when there is no earlier one, so a
    single wrong time can't make an old Feed look current (#342)."""
    readable = [stamp for stamp in times if stamp is not None]
    latest = captured_at + FEED_CLOCK_SLACK
    return max((t for t in readable if t <= latest), default=max(readable, default=None))


# No count, PM2.5, temperature, humidity or AirBox coordinate comes near this; far larger numbers
# overflow the sums, the averages and the Spatial Anomaly's variance.
FEED_NUMBER_LIMIT = 1e6


# Feeds nest their records at most 4 levels deep. Python's decoder takes thousands.
MAX_RECORD_NESTING = 64
# Possessive, so an unterminated string is read once rather than retried from every quote.
_TEXT_OR_BRACKET = re.compile(rb'"(?:[^"\\]++|\\.)*+"?|[\[\]{}]', re.DOTALL)


def _feed_integer(token: str) -> int | float:
    """A JSON integer. CPython refuses to convert one over 4,300 digits, which would discard the
    whole Feed, so one too long to be any Feed value becomes an infinity: present, but unusable."""
    # Up to 640 digits converts under any process-wide limit, so that limit can stay as it is.
    return int(token) if len(token) <= sys.int_info.str_digits_check_threshold else float(token)


def _without_nested_records(raw_json: bytes, record_depth: int) -> bytes:
    """`raw_json` with null for each record nested over MAX_RECORD_NESTING levels, itself
    included. Python's decoder can't skip one record, and its own limit varies by version.
    This only pairs up brackets outside text: the decoder judges the JSON that is left, and nothing
    else checks the inside of a dropped record."""
    kept: list[bytes] = []
    copied = deepest = start = 0
    closers = bytearray()  # the bracket that closes each open array and object
    for token in _TEXT_OR_BRACKET.finditer(raw_json):
        match raw_json[token.start()]:
            case 0x5B | 0x7B as opener:  # [ {
                if len(closers) == record_depth:
                    start, deepest = token.start(), 0
                closers.append(opener + 2)  # ] and } each come two after their opener in ASCII
                deepest = max(deepest, len(closers) - record_depth)
            case 0x5D | 0x7D as closer:  # ] }
                if not closers or closers.pop() != closer:
                    return raw_json  # no telling where a record ends, so let the decoder refuse it
                if len(closers) == record_depth and deepest > MAX_RECORD_NESTING:
                    kept += [raw_json[copied:start], b"null"]
                    copied = token.end()
    return b"".join([*kept, raw_json[copied:]])


def load_feed(raw_json: bytes, *, record_depth: int) -> Any:
    """Decode a Feed's JSON so that an oversized integer (#401) or a deeply nested value (#443)
    costs only its own record. `record_depth` is how many arrays and objects enclose a record;
    a record nested too deeply reads as None."""
    return json.loads(_without_nested_records(raw_json, record_depth), parse_int=_feed_integer)


def _feed_text(value: object) -> str | None:
    """`value` as text, if it is a whole number or text that can be stored as UTF-8 (JSON allows
    half a surrogate pair)."""
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if not isinstance(value, str):
        return None
    try:
        value.encode()
    except UnicodeEncodeError:
        return None
    return value


def _feed_number(value: object) -> float | None:
    """`value` as a finite float. YouBike and Parking may send a number as text."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _feed_count(value: object) -> int | None:
    """`value` as a count of bikes, docks or spaces. A negative one, such as TCMSV's -9 for
    "no data", is unusable."""
    number = _feed_number(value)
    if number is None or not number.is_integer() or not 0 <= number < FEED_NUMBER_LIMIT:
        return None
    return int(number)


def _require_majority(layer: Layer, usable: int, eligible: int) -> None:
    """Too few usable records would make the live citywide totals misleading."""
    if 2 * usable <= eligible:
        raise ValueError(f"{layer} Feed has {usable} of {eligible} eligible records usable")


def parse_youbike(
    raw_json: bytes, captured_at: datetime, *, is_fallback: bool = False, live: bool = False
) -> pl.DataFrame:
    """YouBike 2.0 payload -> one Pulse Snapshot row per Bike Station."""
    # A malformed record costs only itself: without a readable sno it names no Bike Station.
    eligible = [
        r
        for r in load_feed(raw_json, record_depth=1)
        if not (isinstance(r, dict) and _feed_text(r.get("act")) == "0")
    ]
    records = [r for r in eligible if isinstance(r, dict) and _feed_text(r.get("sno"))]
    stations = pl.DataFrame(
        {
            "entity_id": [_feed_text(r["sno"]) for r in records],
            "name": [_feed_text(r.get("sna")) for r in records],
            "district": [_feed_text(r.get("sarea")) for r in records],
            "lat": [_feed_number(r.get("latitude")) for r in records],
            "lon": [_feed_number(r.get("longitude")) for r in records],
            "capacity": [_feed_count(r.get("Quantity")) for r in records],
            "available": [_feed_count(r.get("available_rent_bikes")) for r in records],
            "active": [_feed_text(r.get("act")) == "1" for r in records],
            "read_at": [_taipei_time(r.get("updateTime"), "%Y-%m-%d %H:%M:%S") for r in records],
        },
        schema_overrides=PULSE_SCHEMA | {"active": pl.Boolean(), "read_at": PULSE_SCHEMA["feed_at"]},
    ).filter(pl.col("active") & (pl.col("capacity") > 0) & _in_taipei())
    # A Bike Station has no other reading, so without one usable count the Feed is broken: fall back.
    if stations.height and stations["available"].is_null().all():
        raise ValueError("YouBike Feed has no usable bike count")
    if live:
        _require_majority("YouBike", stations["available"].count(), len(eligible))
    feed_at = _newest_time(stations["read_at"], captured_at)
    # A station reporting more bikes than docks counts as full, keeping Bike Fill in 0..1.
    bike_fill = (pl.col("available") / pl.col("capacity")).clip(0.0, 1.0)
    return stations.select(
        pl.lit(captured_at).cast(PULSE_SCHEMA["captured_at"]).alias("captured_at"),
        pl.lit("YouBike").cast(PULSE_SCHEMA["layer"]).alias("layer"),
        pl.col("entity_id"),
        pl.col("name"),
        _official_or_nearest_district(),
        pl.col("lat"),
        pl.col("lon"),
        pl.col("capacity"),
        pl.col("available"),
        bike_fill.alias("bike_fill"),
        _station_stress(bike_fill).alias("station_stress"),
        pl.lit(None, PULSE_SCHEMA["parking_saturation"]).alias("parking_saturation"),
        pl.lit(None, PULSE_SCHEMA["pm25"]).alias("pm25"),
        pl.lit(None, PULSE_SCHEMA["temp_c"]).alias("temp_c"),
        pl.lit(None, PULSE_SCHEMA["humidity_pct"]).alias("humidity_pct"),
        pl.lit(is_fallback).alias("is_fallback"),
        pl.lit(False).alias("is_synthetic"),
        pl.lit(None, PULSE_SCHEMA["origin"]).alias("origin"),
        *_feed_columns(feed_at),
    )


def parking_lots(meta_json: bytes) -> pl.DataFrame:
    """The usable Parking Lots in TCMSV metadata, one row each: `entity_id`, `name`, `district`,
    `capacity`, `lat` and `lon`. A malformed lot costs only itself."""
    parks = load_feed(meta_json, record_depth=3)["data"]["park"]
    lots = [p for p in parks if isinstance(p, dict) and _feed_text(p.get("id"))]
    return (
        pl.DataFrame(
            {
                "entity_id": [_feed_text(p["id"]) for p in lots],
                "name": [_feed_text(p.get("name")) for p in lots],
                "district": [_feed_text(p.get("area")) for p in lots],
                "capacity": [_feed_count(p.get("totalcar")) for p in lots],
                "x": [_feed_number(p.get("tw97x")) for p in lots],
                "y": [_feed_number(p.get("tw97y")) for p in lots],
            },
            schema_overrides=PULSE_SCHEMA | {"x": pl.Float64(), "y": pl.Float64()},
        )
        .filter(pl.col("capacity") > 0)
        .pipe(_project_twd97)
        .filter(_in_taipei())
        .select("entity_id", "name", _official_or_nearest_district(), "capacity", "lat", "lon")
    )


def parse_parking(
    avail_json: bytes,
    meta_json: bytes,
    captured_at: datetime,
    *,
    is_fallback: bool = False,
) -> pl.DataFrame:
    """TCMSV availability joined onto TCMSV metadata -> one Pulse Snapshot row per Parking Lot."""
    data = load_feed(avail_json, record_depth=3)["data"]
    feed_at = _taipei_time(data.get("UPDATETIME"), "%a %b %d %H:%M:%S CST %Y")
    parks = [p for p in data["park"] if isinstance(p, dict) and _feed_text(p.get("id"))]
    availability = pl.DataFrame(
        {
            "entity_id": [_feed_text(p["id"]) for p in parks],
            "available": [_feed_count(p.get("availablecar")) for p in parks],
        },
        schema={"entity_id": pl.String, "available": pl.Int32},
    ).drop_nulls("available")  # a lot with no usable count, TCMSV's -9 included, is dropped alone
    lots = availability.join(parking_lots(meta_json), on="entity_id", how="inner")
    saturation = (1 - pl.col("available") / pl.col("capacity")).clip(0.0, 1.0)
    return lots.select(
        pl.lit(captured_at).cast(PULSE_SCHEMA["captured_at"]).alias("captured_at"),
        pl.lit("Parking").cast(PULSE_SCHEMA["layer"]).alias("layer"),
        pl.col("entity_id"),
        pl.col("name"),
        pl.col("district"),
        pl.col("lat"),
        pl.col("lon"),
        pl.col("capacity"),
        pl.col("available"),
        pl.lit(None, PULSE_SCHEMA["bike_fill"]).alias("bike_fill"),
        pl.lit(None, PULSE_SCHEMA["station_stress"]).alias("station_stress"),
        saturation.alias("parking_saturation"),
        pl.lit(None, PULSE_SCHEMA["pm25"]).alias("pm25"),
        pl.lit(None, PULSE_SCHEMA["temp_c"]).alias("temp_c"),
        pl.lit(None, PULSE_SCHEMA["humidity_pct"]).alias("humidity_pct"),
        pl.lit(is_fallback).alias("is_fallback"),
        pl.lit(False).alias("is_synthetic"),
        pl.lit(None, PULSE_SCHEMA["origin"]).alias("origin"),
        *_feed_columns(feed_at),
    )


GZIP_MAGIC = b"\x1f\x8b"
# A degree of longitude is cos(latitude) times a degree of latitude; Taipei sits near 25.08°N.
_LON_SCALE = math.cos(math.radians(25.08))


def _airbox_time(value: object) -> datetime | None:
    # fromisoformat alone normalizes malformed offsets such as +00:99.
    if not isinstance(value, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:[0-5]\d)", value
    ):
        return None
    try:
        return datetime.fromisoformat(value.upper()).astimezone(UTC)
    except (ValueError, OverflowError):
        return None


def _airbox_number(value: object) -> float | None:
    """`value` as a float if it is a usable JSON number; NaN, infinities and text are not."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if abs(value) < FEED_NUMBER_LIMIT else None


def _outside_taipei(record: object) -> bool:
    """Only a known other city or a valid position can rule out a malformed record."""
    if not isinstance(record, dict):
        return False
    # Other city labels observed inside the bounds (Taipei Feed research and #192 tests).
    # Unknown labels such as "NA" don't confirm a city.
    if record.get("area") in ("new_taipei", "newtaipei", "kaohsiung", "taichuang"):
        return True
    lat = _airbox_number(record.get("gps_lat"))
    lon = _airbox_number(record.get("gps_lon"))
    if lat is None or lon is None or abs(lat) > 90 or abs(lon) > 180:
        return False
    return not airbox_in_taipei(lat, lon)


def airbox_in_taipei(lat: float | None, lon: float | None) -> bool:
    """Use the same map bounds and city boundary for incoming and previously stored readings."""
    return (
        lat is not None
        and lon is not None
        and WGS84_LAT_BOUNDS[0] <= lat <= WGS84_LAT_BOUNDS[1]
        and WGS84_LON_BOUNDS[0] <= lon <= WGS84_LON_BOUNDS[1]
        and in_taipei_city(lat, lon)
    )


def parse_airbox(
    raw: bytes, captured_at: datetime, *, is_fallback: bool = False, live: bool = False
) -> pl.DataFrame:
    """AirBox payload (plain or gzipped JSON) -> one Pulse Snapshot row per Air Sensor in Taipei."""
    payload = load_feed(gzip.decompress(raw) if raw[:2] == GZIP_MAGIC else raw, record_depth=2)
    # Confirmed out-of-city sensors never count against the live majority (#357).
    # Malformed records still count, even when they cannot name or locate a sensor.
    eligible = [f for f in payload["feeds"] if not _outside_taipei(f)]
    feeds = [
        f
        for f in eligible
        if isinstance(f, dict) and f.get("area") == "taipei" and _feed_text(f.get("device_id"))
    ]
    sensors = pl.DataFrame(
        {
            "entity_id": [_feed_text(f["device_id"]) for f in feeds],
            "name": [_feed_text(f.get("SiteName")) for f in feeds],
            "lat": [_airbox_number(f.get("gps_lat")) for f in feeds],
            "lon": [_airbox_number(f.get("gps_lon")) for f in feeds],
            "pm25": [_airbox_number(f.get("s_d0")) for f in feeds],
            "temp_c": [_airbox_number(f.get("s_t0")) for f in feeds],
            "humidity_pct": [_airbox_number(f.get("s_h0")) for f in feeds],
            "reported_pm25": [f.get("s_d0") is not None for f in feeds],
            "read_at": [_airbox_time(f.get("timestamp")) for f in feeds],
        },
        schema_overrides=PULSE_SCHEMA | {"reported_pm25": pl.Boolean(), "read_at": PULSE_SCHEMA["feed_at"]},
    ).filter(_in_taipei())
    if sensors.is_empty():
        return pl.DataFrame(schema=PULSE_SCHEMA)
    # When Air Sensors report PM2.5 but no value is usable, the Feed itself is broken: fall back.
    if sensors["pm25"].is_null().all() and sensors["reported_pm25"].any():
        raise ValueError("AirBox Feed has no usable PM2.5 reading")
    if live:
        usable = sensors["pm25"].count() + (~sensors["reported_pm25"]).sum()
        _require_majority("AirBox", usable, len(eligible))
    feed_at = _airbox_time(payload.get("version"))
    if feed_at is None or feed_at > captured_at + FEED_CLOCK_SLACK:
        feed_at = _newest_time([feed_at, *sensors["read_at"]], captured_at)
    return sensors.with_columns(_nearest_district()).select(
        pl.lit(captured_at).cast(PULSE_SCHEMA["captured_at"]).alias("captured_at"),
        pl.lit("AirBox").cast(PULSE_SCHEMA["layer"]).alias("layer"),
        pl.col("entity_id"),
        pl.col("name"),
        pl.col("district"),
        pl.col("lat"),
        pl.col("lon"),
        pl.lit(None, PULSE_SCHEMA["capacity"]).alias("capacity"),
        pl.lit(None, PULSE_SCHEMA["available"]).alias("available"),
        pl.lit(None, PULSE_SCHEMA["bike_fill"]).alias("bike_fill"),
        pl.lit(None, PULSE_SCHEMA["station_stress"]).alias("station_stress"),
        pl.lit(None, PULSE_SCHEMA["parking_saturation"]).alias("parking_saturation"),
        pl.col("pm25"),
        pl.col("temp_c"),
        pl.col("humidity_pct"),
        pl.lit(is_fallback).alias("is_fallback"),
        pl.lit(False).alias("is_synthetic"),
        pl.lit(None, PULSE_SCHEMA["origin"]).alias("origin"),
        *_feed_columns(feed_at),
    )


def _official_or_nearest_district() -> pl.Expr:
    """The Feed's own `district` where it is one of the twelve, else the nearest centroid's."""
    official = pl.col("district").str.strip_chars()
    return (
        pl.when(official.is_in(list(TAIPEI_DISTRICTS)))
        .then(official)
        .otherwise(_nearest_district())
        .alias("district")
    )


def _nearest_district() -> pl.Expr:
    """The District whose centroid is closest to (`lat`, `lon`), on a local flat-earth scale."""
    names = list(TAIPEI_DISTRICT_CENTROIDS)
    squared_distances = pl.concat_list(
        (pl.col("lat") - centroid_lat) ** 2 + ((pl.col("lon") - centroid_lon) * _LON_SCALE) ** 2
        for centroid_lat, centroid_lon in TAIPEI_DISTRICT_CENTROIDS.values()
    )
    return (
        squared_distances.list.arg_min()
        .replace_strict(list(range(len(names))), names, return_dtype=pl.String)
        .alias("district")
    )


# TWD97 TM2 (EPSG:3826): Transverse Mercator on GRS80, central meridian 121°E.
_GRS80_A = 6378137.0
_GRS80_F = 1 / 298.257222101
_TM2_LON0 = math.radians(121.0)
_TM2_K0 = 0.9999
_TM2_FALSE_EASTING = 250000.0


def _project_twd97(frame: pl.DataFrame) -> pl.DataFrame:
    """Add WGS84 `lat`/`lon` from TWD97 TM2 `x`/`y` (Snyder's inverse Transverse Mercator series).

    TWD97 uses GRS80, which matches WGS84 to well under a millimetre, so no datum shift is needed.
    """
    a, k0 = _GRS80_A, _TM2_K0
    e2 = _GRS80_F * (2 - _GRS80_F)
    ep2 = e2 / (1 - e2)
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    mu = pl.col("y") / k0 / (a * (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256))
    footpoint = (
        mu
        + (3 * e1 / 2 - 27 * e1**3 / 32) * (2 * mu).sin()
        + (21 * e1**2 / 16 - 55 * e1**4 / 32) * (4 * mu).sin()
        + (151 * e1**3 / 96) * (6 * mu).sin()
        + (1097 * e1**4 / 512) * (8 * mu).sin()
    )
    phi1, c1, t1, n1, r1, d = (pl.col(c) for c in ("_phi1", "_c1", "_t1", "_n1", "_r1", "_d"))
    return (
        frame.with_columns(footpoint.alias("_phi1"))
        .with_columns(
            (ep2 * phi1.cos() ** 2).alias("_c1"),
            (phi1.tan() ** 2).alias("_t1"),
            (a / (1 - e2 * phi1.sin() ** 2).sqrt()).alias("_n1"),
            (a * (1 - e2) / (1 - e2 * phi1.sin() ** 2) ** 1.5).alias("_r1"),
        )
        .with_columns(((pl.col("x") - _TM2_FALSE_EASTING) / (n1 * k0)).alias("_d"))
        .with_columns(
            (
                phi1
                - (n1 * phi1.tan() / r1)
                * (
                    d**2 / 2
                    - (5 + 3 * t1 + 10 * c1 - 4 * c1**2 - 9 * ep2) * d**4 / 24
                    + (61 + 90 * t1 + 298 * c1 + 45 * t1**2 - 252 * ep2 - 3 * c1**2) * d**6 / 720
                )
            )
            .degrees()
            .alias("lat"),
            (
                _TM2_LON0
                + (
                    d
                    - (1 + 2 * t1 + c1) * d**3 / 6
                    + (5 - 2 * c1 + 28 * t1 - 3 * c1**2 + 8 * ep2 + 24 * t1**2) * d**5 / 120
                )
                / phi1.cos()
            )
            .degrees()
            .alias("lon"),
        )
        .drop("_phi1", "_c1", "_t1", "_n1", "_r1", "_d")
    )


def _station_stress(bike_fill: pl.Expr) -> pl.Expr:
    """Station Stress: a Bike Station that is nearly out of bikes or out of free docks."""
    return (bike_fill <= STRESS_LOW) | (bike_fill >= STRESS_HIGH)


def _weighted_saturation(rows: pl.Expr) -> pl.Expr:
    """Parking Saturation over the selected Parking Lots: occupied spaces over all spaces.

    A lot reporting more free spaces than it has counts as empty, keeping the result in 0..1.
    """
    capacity = pl.col("capacity")
    occupied = (capacity - pl.min_horizontal(pl.col("available"), capacity)).filter(rows).sum()
    spaces = capacity.filter(rows).sum()
    return pl.when(spaces > 0).then(occupied / spaces)


def _in_taipei() -> pl.Expr:
    return pl.col("lat").is_between(*WGS84_LAT_BOUNDS) & pl.col("lon").is_between(*WGS84_LON_BOUNDS)


def newest_snapshot(pulse_lf: pl.LazyFrame) -> pl.LazyFrame:
    """Rows of the newest Pulse Snapshot only."""
    return pulse_lf.filter(pl.col("captured_at") == pl.col("captured_at").max())


def summarize_district_pulses(
    pulse_lf: pl.LazyFrame,
    *,
    active_layer: Layer,
    selected_district: District | None = None,
) -> pl.DataFrame:
    """One District Pulse row per Taipei District for the newest Pulse Snapshot.

    District Parking Saturation is occupied spaces over all spaces, so large lots weigh more.
    `active_entities` counts the active Layer's Bike Stations, Parking Lots, or Air Sensors.
    """
    layer = pl.col("layer")
    youbike = layer == "YouBike"
    parking = layer == "Parking"
    airbox = layer == "AirBox"
    aggregates = (
        newest_snapshot(pulse_lf)
        .group_by("district")
        .agg(
            pl.col("station_stress").filter(youbike).cast(pl.Float64).mean().alias("rebalancing_urgency"),
            _weighted_saturation(parking).alias("parking_saturation"),
            pl.col("pm25").filter(airbox).mean().alias("avg_pm25"),
            pl.col("temp_c").filter(airbox).mean().alias("avg_temp_c"),
            pl.col("humidity_pct").filter(airbox).mean().alias("avg_humidity_pct"),
            (layer == active_layer).sum().cast(pl.Int64).alias("active_entities"),
        )
    )
    metric = pl.col(LAYER_TABLE[active_layer].district_metric)
    districts = pl.LazyFrame({"district": list(TAIPEI_DISTRICTS)})
    pulses = (
        districts.join(aggregates, on="district", how="left")
        .with_columns(
            pl.col("active_entities").fill_null(0),
            # Population std: the twelve Districts are the whole population being compared.
            pl.when(metric.std(ddof=0) > 0)
            .then((metric - metric.mean()) / metric.std(ddof=0))
            .otherwise(0.0)
            # A District with no data for the Layer is not anomalous: score it neutral.
            .fill_null(0.0)
            .alias("spatial_anomaly"),
        )
    )
    if selected_district is not None:
        # Filter only after scoring, so a selected District keeps its citywide score.
        pulses = pulses.filter(pl.col("district") == selected_district)
    return pulses.collect(engine="streaming")


def query_latest_entities(
    pulse_lf: pl.LazyFrame,
    *,
    active_layer: Layer,
    selected_district: District | None = None,
    brushed_ids: Sequence[str] | None = None,
) -> pl.DataFrame:
    """The active Layer's rows in the newest Pulse Snapshot, optionally narrowed.

    `brushed_ids=None` means no brush; an empty sequence is a brush that selected nothing.
    """
    rows = newest_snapshot(pulse_lf).filter(pl.col("layer") == active_layer)
    if selected_district is not None:
        rows = rows.filter(pl.col("district") == selected_district)
    if brushed_ids is not None:
        rows = rows.filter(pl.col("entity_id").is_in(list(brushed_ids)))
    return rows.collect(engine="streaming")


def query_temporal_series(
    pulse_lf: pl.LazyFrame,
    *,
    active_layer: Layer,
    selected_district: District | None = None,
) -> pl.DataFrame:
    """The active Layer's citywide (or selected District's) metric per Pulse Snapshot, oldest first.

    Columns: `captured_at` and `value` (Rebalancing Urgency, Parking Saturation, or mean PM2.5).
    Snapshots without a reading for the metric are left out rather than plotted as zero, and so
    are snapshots whose active Layer came from a fallback payload (ADR-0003: live points only).
    Opt-in `--backfill-demo` points always plot, whatever they were copied from.
    """
    rows = pulse_lf.filter(
        (pl.col("layer") == active_layer) & (pl.col("is_synthetic") | ~pl.col("is_fallback"))
    )
    if selected_district is not None:
        rows = rows.filter(pl.col("district") == selected_district)
    return (
        rows.group_by("captured_at")
        .agg(LAYER_TABLE[active_layer].history_metric.alias("value"))
        # A snapshot with no readings for the metric has no observation to plot.
        .drop_nulls("value")
        .sort("captured_at")
        .collect(engine="streaming")
    )


def count_live_snapshots(pulse_lf: pl.LazyFrame, *, active_layer: Layer) -> int:
    """Live Pulse Snapshots for `active_layer`: stored, not synthetic, and the Layer's rows came
    from its primary source (not a fallback). Counted citywide."""
    return (
        pulse_lf.filter(
            (pl.col("layer") == active_layer) & ~pl.col("is_fallback") & ~pl.col("is_synthetic")
        )
        .select(pl.col("captured_at").n_unique())
        .collect(engine="streaming")
        .item()
    )


def synthesize_demo_backfill(
    base_snapshot: pl.DataFrame,
    *,
    snapshots: int = 12,
    interval_minutes: int = 5,
) -> pl.DataFrame:
    """Demo-only Pulse Snapshots before `base_snapshot`, flagged `is_synthetic`.

    Snapshot k (k minutes x interval earlier) scales counts and readings by 1 + 0.2 sin(k),
    so sparklines have a visible, deterministic shape. Never called without an explicit opt-in.
    """
    frames = []
    for k in range(1, snapshots + 1):
        factor = 1 + 0.2 * math.sin(k)
        available = (pl.col("available") * factor).round().cast(pl.Int32).clip(0, pl.col("capacity"))
        fill_ratio = available / pl.col("capacity")  # Bike Fill for stations; free share for lots
        youbike = pl.col("layer") == "YouBike"
        frames.append(
            base_snapshot.with_columns(
                (pl.col("captured_at") - timedelta(minutes=k * interval_minutes)).alias("captured_at"),
                available.alias("available"),
                pl.when(youbike).then(fill_ratio).alias("bike_fill"),
                pl.when(youbike).then(_station_stress(fill_ratio)).alias("station_stress"),
                pl.when(pl.col("layer") == "Parking")
                .then((1 - fill_ratio).clip(0.0, 1.0))
                .alias("parking_saturation"),
                pl.col("pm25", "temp_c") * factor,
                pl.lit(True).alias("is_synthetic"),
            )
        )
    if not frames:
        return pl.DataFrame(schema=PULSE_SCHEMA)
    return pl.concat(frames).select(list(PULSE_SCHEMA)).sort("captured_at")


type LayerParser = Callable[[bytes, bytes | None, datetime, bool, SourceOrigin], pl.DataFrame]


def _parse_parking_payload(
    primary: bytes, secondary: bytes | None, captured_at: datetime, is_fallback: bool, _origin: SourceOrigin
) -> pl.DataFrame:
    if secondary is None:
        raise ValueError("Parking payload needs TCMSV metadata")
    return parse_parking(primary, secondary, captured_at, is_fallback=is_fallback)


@dataclass(frozen=True, slots=True)
class LayerSpec:
    """Everything that differs between Layers, from Feed to chart title."""

    fixture: str
    feed_zone: timezone
    url: str
    parse: LayerParser  # (primary, secondary, captured_at, is_fallback, origin) -> Pulse Snapshot rows
    entity_metric: str  # Pulse Snapshot column that measures one Entity
    entity_title: str
    district_metric: str  # District Pulse column the Spatial Anomaly is scored on
    district_title: str
    history_metric: pl.Expr  # the District metric, aggregated over rows of this Layer only
    secondary_fixture: str | None = None  # TCMSV Parking metadata; None for YouBike / AirBox
    secondary_url: str | None = None


LAYER_TABLE: dict[Layer, LayerSpec] = {
    "YouBike": LayerSpec(
        feed_zone=TAIPEI,
        fixture="youbike_immediate.json",
        url="https://tcgbusfs.blob.core.windows.net/dotapp/youbike/v2/youbike_immediate.json",
        parse=lambda primary, _, captured_at, is_fallback, origin: parse_youbike(
            primary, captured_at, is_fallback=is_fallback, live=origin == "live"
        ),
        entity_metric="bike_fill",
        entity_title="Bike Fill",
        district_metric="rebalancing_urgency",
        district_title="Rebalancing Urgency",
        history_metric=pl.col("station_stress").cast(pl.Float64).mean(),
    ),
    "Parking": LayerSpec(
        feed_zone=TAIPEI,
        fixture="tcmsv_allavailable.json",
        url="https://tcgbusfs.blob.core.windows.net/blobtcmsv/TCMSV_allavailable.json",
        parse=_parse_parking_payload,
        entity_metric="parking_saturation",
        entity_title="Parking Saturation",
        district_metric="parking_saturation",
        district_title="Parking Saturation",
        history_metric=_weighted_saturation(pl.lit(True)),
        secondary_fixture="tcmsv_alldesc.json",
        secondary_url="https://tcgbusfs.blob.core.windows.net/blobtcmsv/TCMSV_alldesc.json",
    ),
    "AirBox": LayerSpec(
        feed_zone=UTC,
        fixture="airbox_taipei.json.gz",
        url="https://pm25.lass-net.org/data/last-all-airbox.json",
        parse=lambda primary, _, captured_at, is_fallback, origin: parse_airbox(
            primary, captured_at, is_fallback=is_fallback, live=origin == "live"
        ),
        entity_metric="pm25",
        entity_title="PM2.5 (µg/m³)",
        district_metric="avg_pm25",
        district_title="Average PM2.5 (µg/m³)",
        history_metric=pl.col("pm25").mean(),
    ),
}
