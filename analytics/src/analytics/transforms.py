"""Pure Polars transforms from raw Taipei payloads to Pulse Snapshot rows and District Pulses."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Literal

import polars as pl

type Layer = Literal["YouBike", "Parking", "AirBox"]
type District = Literal[
    "中正區", "大同區", "中山區", "松山區", "大安區", "萬華區",
    "信義區", "士林區", "北投區", "內湖區", "南港區", "文山區",
]  # fmt: skip

LAYERS: tuple[Layer, ...] = ("YouBike", "Parking", "AirBox")
TAIPEI_DISTRICTS: tuple[District, ...] = (
    "中正區", "大同區", "中山區", "松山區", "大安區", "萬華區",
    "信義區", "士林區", "北投區", "內湖區", "南港區", "文山區",
)  # fmt: skip

WGS84_LAT_BOUNDS: tuple[float, float] = (24.95, 25.22)
WGS84_LON_BOUNDS: tuple[float, float] = (121.45, 121.67)

STRESS_LOW = 0.10
STRESS_HIGH = 0.90

# District Pulse column each Layer's Spatial Anomaly is scored on.
SPATIAL_ANOMALY_METRIC: dict[Layer, str] = {"YouBike": "rebalancing_urgency"}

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
}


def parse_youbike(raw_json: bytes, captured_at: datetime, *, is_fallback: bool = False) -> pl.DataFrame:
    """YouBike 2.0 payload -> one Pulse Snapshot row per Bike Station."""
    records = json.loads(raw_json)
    if not records:
        return pl.DataFrame(schema=PULSE_SCHEMA)
    stations = pl.DataFrame(records, infer_schema_length=None)
    capacity = pl.col("Quantity").cast(pl.Int32)
    available = pl.col("available_rent_bikes").cast(pl.Int32)
    bike_fill = available / capacity
    active = (pl.col("act").cast(pl.String) == "1") & (capacity > 0)
    return stations.filter(active & _in_taipei("latitude", "longitude")).select(
        pl.lit(captured_at).cast(PULSE_SCHEMA["captured_at"]).alias("captured_at"),
        pl.lit("YouBike").cast(PULSE_SCHEMA["layer"]).alias("layer"),
        pl.col("sno").cast(pl.String).alias("entity_id"),
        pl.col("sna").cast(pl.String).alias("name"),
        pl.col("sarea").cast(pl.String).alias("district"),
        pl.col("latitude").cast(pl.Float64).alias("lat"),
        pl.col("longitude").cast(pl.Float64).alias("lon"),
        capacity.alias("capacity"),
        available.alias("available"),
        bike_fill.alias("bike_fill"),
        ((bike_fill <= STRESS_LOW) | (bike_fill >= STRESS_HIGH)).alias("station_stress"),
        pl.lit(None, PULSE_SCHEMA["parking_saturation"]).alias("parking_saturation"),
        pl.lit(None, PULSE_SCHEMA["pm25"]).alias("pm25"),
        pl.lit(None, PULSE_SCHEMA["temp_c"]).alias("temp_c"),
        pl.lit(None, PULSE_SCHEMA["humidity_pct"]).alias("humidity_pct"),
        pl.lit(is_fallback).alias("is_fallback"),
        pl.lit(False).alias("is_synthetic"),
    )


def _in_taipei(lat: str, lon: str) -> pl.Expr:
    return pl.col(lat).cast(pl.Float64).is_between(*WGS84_LAT_BOUNDS) & pl.col(lon).cast(
        pl.Float64
    ).is_between(*WGS84_LON_BOUNDS)


def newest_snapshot(pulse_lf: pl.LazyFrame) -> pl.LazyFrame:
    """Rows of the newest Pulse Snapshot only."""
    return pulse_lf.filter(pl.col("captured_at") == pl.col("captured_at").max())


def summarize_district_pulses(
    pulse_lf: pl.LazyFrame,
    *,
    active_layer: Layer,
    selected_district: District | None = None,
) -> pl.DataFrame:
    """One District Pulse row per Taipei District for the newest Pulse Snapshot."""
    youbike = (
        newest_snapshot(pulse_lf).filter(pl.col("layer") == "YouBike")
        .group_by("district")
        .agg(
            pl.col("station_stress").cast(pl.Float64).mean().alias("rebalancing_urgency"),
            pl.len().cast(pl.Int64).alias("active_entities"),
        )
    )
    metric = pl.col(SPATIAL_ANOMALY_METRIC[active_layer])
    districts = pl.LazyFrame({"district": list(TAIPEI_DISTRICTS)})
    pulses = (
        districts.join(youbike, on="district", how="left")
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
