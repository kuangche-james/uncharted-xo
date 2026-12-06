"""Taipei Urban Pulse Workbench, a reactive Marimo notebook over PulseEngine.

    cd analytics && uv run marimo edit src/analytics/workbench.py --host 127.0.0.1 --port 2718

Reads `TAIPEI_PULSE_DATA_DIR` (default `data`), the folder the poller writes. Every number
comes through PulseEngine's interface; the Workbench only arranges and draws it.
"""

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="full", app_title="Taipei Urban Pulse Workbench")


@app.cell
def _():
    import math
    import os
    from pathlib import Path

    import altair as alt
    import marimo as mo

    from analytics.engine import TEMPORAL_HISTORY_MIN_SNAPSHOTS, PulseConfig, PulseEngine
    from analytics.transforms import (
        ENTITY_METRIC,
        SPATIAL_ANOMALY_METRIC,
        WGS84_LAT_BOUNDS,
        WGS84_LON_BOUNDS,
    )

    return (
        ENTITY_METRIC,
        PulseConfig,
        PulseEngine,
        SPATIAL_ANOMALY_METRIC,
        TEMPORAL_HISTORY_MIN_SNAPSHOTS,
        WGS84_LAT_BOUNDS,
        WGS84_LON_BOUNDS,
        Path,
        alt,
        math,
        mo,
        os,
    )


@app.cell
def _(Path, PulseConfig, PulseEngine, os):
    data_dir = Path(os.environ.get("TAIPEI_PULSE_DATA_DIR", "data"))
    # Read-only: opening the Workbench must not rewrite the Surface State the HUD follows.
    engine = PulseEngine.open(config=PulseConfig(data_dir=data_dir), read_only=True)
    pulse_path, state_path = engine.watch_paths
    return engine, pulse_path, state_path


@app.cell
def _(mo, pulse_path, state_path):
    # Cells that read these re-run whenever the poller or the HUD publishes a file.
    pulse_file = mo.watch.file(pulse_path)
    state_file = mo.watch.file(state_path)
    all_districts = mo.ui.switch(label="All twelve Districts (this Workbench only)")
    return all_districts, pulse_file, state_file


@app.cell
def _(all_districts, engine, pulse_file, state_file):
    _watched = (pulse_file, state_file)
    base_view = engine.workbench_view(all_districts=all_districts.value)
    # Registers and enables the Theme Palette for every chart drawn below.
    _theme_name = base_view.palette.apply_altair_theme()
    return (base_view,)


@app.cell
def _(ENTITY_METRIC, SPATIAL_ANOMALY_METRIC, all_districts, base_view, mo):
    layer = base_view.state.layer
    entity_metric = ENTITY_METRIC[layer]
    district_metric = SPATIAL_ANOMALY_METRIC[layer]
    metric_titles = {
        "bike_fill": "Bike Fill",
        "parking_saturation": "Parking Saturation",
        "pm25": "PM2.5 (µg/m³)",
        "rebalancing_urgency": "Rebalancing Urgency",
        "avg_pm25": "Average PM2.5 (µg/m³)",
    }
    scope = (
        "all of Taipei"
        if all_districts.value or base_view.state.district is None
        else base_view.state.district
    )
    captured = (
        base_view.captured_at.strftime("%Y-%m-%d %H:%M UTC")
        if base_view.captured_at
        else "no Pulse Snapshot yet"
    )
    mo.vstack(
        [
            mo.md(
                f"# Taipei Urban Pulse · {layer} · {scope}\n\n"
                f"{captured} · {base_view.snapshot_count} Pulse Snapshots · "
                f"brush the map to filter the charts and table below"
            ),
            all_districts,
        ]
    )
    return district_metric, entity_metric, layer, metric_titles


@app.cell
def _(
    WGS84_LAT_BOUNDS, WGS84_LON_BOUNDS, alt, base_view, entity_metric, math, metric_titles, mo
):
    _metric_title = metric_titles[entity_metric]
    # Fixed Taipei bounds keep the map steady; near 25°N a degree of longitude is cos(lat)
    # of a degree of latitude, so size the plot to keep the city's true shape.
    _lat_span = WGS84_LAT_BOUNDS[1] - WGS84_LAT_BOUNDS[0]
    _lon_span = WGS84_LON_BOUNDS[1] - WGS84_LON_BOUNDS[0]
    _mid_lat = math.radians(sum(WGS84_LAT_BOUNDS) / 2)
    _width = 460
    _height = round(_width * _lat_span / (_lon_span * math.cos(_mid_lat)))
    map_chart = mo.ui.altair_chart(
        alt.Chart(base_view.entities, title="Where (brush to select)")
        .mark_circle(size=64, opacity=0.85)
        .encode(
            x=alt.X("lon:Q", title="Longitude", scale=alt.Scale(domain=WGS84_LON_BOUNDS)),
            y=alt.Y("lat:Q", title="Latitude", scale=alt.Scale(domain=WGS84_LAT_BOUNDS)),
            tooltip=[
                alt.Tooltip("name:N", title="Name"),
                alt.Tooltip("district:N", title="District"),
                alt.Tooltip(f"{entity_metric}:Q", title=_metric_title, format=".2f"),
            ],
        )
        .properties(width=_width, height=_height),
        chart_selection="interval",
        legend_selection=False,
    )
    map_chart
    return (map_chart,)


@app.cell
def _(all_districts, engine, map_chart):
    _selected = map_chart.value
    # No brush shows everything; marimo reports an unbrushed chart as an empty selection.
    brushed_ids = list(_selected["entity_id"]) if len(_selected) else None
    view = engine.workbench_view(brushed_ids=brushed_ids, all_districts=all_districts.value)
    return (view,)


@app.cell
def _(alt, district_metric, metric_titles, view):
    _metric_title = metric_titles[district_metric]
    alt.Chart(view.district_pulses, title=f"{_metric_title} by District").mark_bar(
        cornerRadiusEnd=4
    ).encode(
        x=alt.X(
            f"{district_metric}:Q",
            title=_metric_title,
            axis=alt.Axis(format=".2f", tickCount=5),
        ),
        y=alt.Y("district:N", title=None, sort="-x"),
        tooltip=[
            alt.Tooltip("district:N", title="District"),
            alt.Tooltip(f"{district_metric}:Q", title=_metric_title, format=".2f"),
            alt.Tooltip("spatial_anomaly:Q", title="Spatial Anomaly (z)", format="+.2f"),
            alt.Tooltip("active_entities:Q", title="Entities"),
        ],
    ).properties(width=520, height=alt.Step(26))  # a fixed band per District
    return


@app.cell
def _(mo, view):
    mo.ui.table(view.entities, label="Entities in view", page_size=10)
    return


@app.cell
def _(TEMPORAL_HISTORY_MIN_SNAPSHOTS, alt, district_metric, metric_titles, mo, view):
    if view.history is None:
        trend_panel = mo.callout(
            mo.md(
                f"**Collecting history:** {view.snapshot_count} of "
                f"{TEMPORAL_HISTORY_MIN_SNAPSHOTS} Pulse Snapshots so far. "
                "The rolling trend appears once there are enough."
            ),
            kind="info",
        )
    else:
        _metric_title = metric_titles[district_metric]
        trend_panel = (
            alt.Chart(view.history, title=f"{_metric_title} over time")
            .mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=64))
            .encode(
                x=alt.X("captured_at:T", title=None),
                y=alt.Y("value:Q", title=_metric_title),
                tooltip=[
                    alt.Tooltip("captured_at:T", title="Captured", format="%H:%M"),
                    alt.Tooltip("value:Q", title=_metric_title, format=".2f"),
                ],
            )
            .properties(width=520, height=220)
        )
    trend_panel
    return (trend_panel,)


if __name__ == "__main__":
    app.run()
