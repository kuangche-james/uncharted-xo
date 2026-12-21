"""Taipei Urban Pulse Workbench, built with Marimo on top of PulseEngine.

    cd analytics && uv run marimo edit src/analytics/workbench.py --host 127.0.0.1 --port 2718

Reads `TAIPEI_PULSE_DATA_DIR` (default `data`), the folder the poller writes. Every number
comes through PulseEngine's interface; the Workbench only arranges and draws it. Each run
acknowledges the Surface Commit it drew to the Writer, `POST /ack` on 127.0.0.1 at
`TAIPEI_PULSE_WRITER_PORT` (default 8787), and never writes `data/` (ADR-0006).
"""

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="full", app_title="Taipei Urban Pulse Workbench")


@app.function
def brushed_entity_ids(selections, selected):
    """Entity ids under the map brush: None with no brush, [] for a brush that covers none.

    marimo reports both cases as an empty `selected` frame; only `selections`, the brush
    bounds by selection name, tells them apart.
    """
    if not any(selections.values()):
        return None
    return list(selected["entity_id"])


@app.cell
def _():
    import logging
    import math
    import os
    import uuid
    from datetime import UTC, datetime
    from pathlib import Path

    import altair as alt
    import httpx
    import marimo as mo

    from analytics.engine import (
        MAX_SESSION_ID_CHARS,
        TEMPORAL_HISTORY_MIN_SNAPSHOTS,
        PulseConfig,
        PulseEngine,
    )

    LOG = logging.getLogger("analytics.workbench")
    return (
        LOG,
        MAX_SESSION_ID_CHARS,
        PulseConfig,
        PulseEngine,
        TEMPORAL_HISTORY_MIN_SNAPSHOTS,
        Path,
        UTC,
        alt,
        datetime,
        httpx,
        math,
        mo,
        os,
        uuid,
    )


@app.cell
def _(MAX_SESSION_ID_CHARS, mo, uuid):
    # marimo's id for this Workbench Session rides on the kernel's WebSocket query string
    # (#117). Offline, or with an id the Writer would refuse, a kernel-minted one stands in.
    _request = mo.app_meta().request
    _ids = _request.query_params.get("session_id", []) if _request is not None else []
    session_id = next(
        (_id for _id in _ids if 0 < len(_id) <= MAX_SESSION_ID_CHARS),
        f"k_{uuid.uuid4().hex[:8]}",
    )
    return (session_id,)


@app.cell
def _(LOG, os):
    # Only a port, so the Acknowledgement can't leave loopback; tests point it elsewhere.
    _port = os.environ.get("TAIPEI_PULSE_WRITER_PORT") or "8787"
    _digits = _port.lstrip("0")  # int() refuses over 4300 digits, leading zeros included
    if (
        _port.isascii()
        and _port.isdecimal()
        and len(_digits) <= 5
        and 0 < int(_digits or 0) < 65536
    ):
        ack_url = f"http://127.0.0.1:{int(_digits)}/ack"
    else:
        ack_url = None
        LOG.warning("TAIPEI_PULSE_WRITER_PORT=%r is not a port: Acknowledgements are off", _port)
    return (ack_url,)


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
def _(all_districts, base_view, mo):
    layer = base_view.state.layer
    display = base_view.layer_display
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
    # Each Layer not from its primary source, with the origin its rows came from.
    _degraded = " · ".join(
        f"{_layer} ({(base_view.layer_origins[_layer] or 'origin unknown').replace('_', ' ')})"
        for _layer in base_view.degraded_layers
    )
    # The M1 gate has the brush filter the bar chart and table; the trend follows the District.
    header = mo.md(
        f"# Taipei Urban Pulse · {layer} · {scope}\n\n"
        f"{captured} · {base_view.snapshot_count} Pulse Snapshots · "
        f"brush the map to filter the bar chart and table below"
        + (f"\n\nDegraded Layers: {_degraded}" if _degraded else "")
    )
    mo.vstack([header, all_districts])
    return display, header, layer


@app.cell
def _(alt, base_view, display, math, mo):
    _metric = display.entity_metric
    _metric_title = display.entity_title
    _lat_bounds, _lon_bounds = base_view.map_bounds
    # Fixed Taipei bounds keep the map steady; near 25°N a degree of longitude is cos(lat)
    # of a degree of latitude, so size the plot to keep the city's true shape.
    _lat_span = _lat_bounds[1] - _lat_bounds[0]
    _lon_span = _lon_bounds[1] - _lon_bounds[0]
    _mid_lat = math.radians(sum(_lat_bounds) / 2)
    _width = 460
    _height = round(_width * _lat_span / (_lon_span * math.cos(_mid_lat)))
    map_chart = mo.ui.altair_chart(
        alt.Chart(base_view.entities, title="Where (brush to select)")
        .mark_circle(size=64, opacity=0.85)
        .encode(
            x=alt.X("lon:Q", title="Longitude", scale=alt.Scale(domain=_lon_bounds)),
            y=alt.Y("lat:Q", title="Latitude", scale=alt.Scale(domain=_lat_bounds)),
            tooltip=[
                alt.Tooltip("name:N", title="Name"),
                alt.Tooltip("district:N", title="District"),
                alt.Tooltip(f"{_metric}:Q", title=_metric_title, format=".2f"),
            ],
        )
        .properties(width=_width, height=_height),
        chart_selection="interval",
        legend_selection=False,
    )
    map_state_id = base_view.state.state_id
    map_chart
    return map_chart, map_state_id


@app.cell
def _(all_districts, engine, map_chart):
    brushed_ids = brushed_entity_ids(map_chart.selections, map_chart.value)
    view = engine.workbench_view(brushed_ids=brushed_ids, all_districts=all_districts.value)
    return (view,)


@app.cell
def _(alt, display, view):
    _district_metric = display.district_metric
    _metric_title = display.district_title
    bars_state_id = view.state.state_id
    alt.Chart(view.district_pulses, title=f"{_metric_title} by District").mark_bar(
        cornerRadiusEnd=4
    ).encode(
        x=alt.X(
            f"{_district_metric}:Q",
            title=_metric_title,
            axis=alt.Axis(format=".2f", tickCount=5),
        ),
        y=alt.Y("district:N", title=None, sort="-x"),
        tooltip=[
            alt.Tooltip("district:N", title="District"),
            alt.Tooltip(f"{_district_metric}:Q", title=_metric_title, format=".2f"),
            alt.Tooltip("spatial_anomaly:Q", title="Spatial Anomaly (z)", format="+.2f"),
            alt.Tooltip("active_entities:Q", title="Entities"),
        ],
    ).properties(width=520, height=alt.Step(26))  # a fixed band per District
    return (bars_state_id,)


@app.cell
def _(mo, view):
    table_state_id = view.state.state_id
    mo.ui.table(view.entities, label="Entities in view", page_size=10)
    return (table_state_id,)


@app.cell
def _(TEMPORAL_HISTORY_MIN_SNAPSHOTS, all_districts, alt, display, mo, view):
    if view.history is None:
        if view.live_snapshot_count >= TEMPORAL_HISTORY_MIN_SNAPSHOTS:
            # The live count is citywide (#13), so the trend in view can still lack points.
            # Named from `view`, the read the trend came from: the HUD may have moved since
            # the header's read.
            _place = (
                "all of Taipei"
                if all_districts.value or view.state.district is None
                else view.state.district
            )
            _notice = (
                f"**Fewer than {TEMPORAL_HISTORY_MIN_SNAPSHOTS} {view.state.layer} readings "
                f"in {_place} yet.** The rolling trend appears once {_place} has "
                f"{TEMPORAL_HISTORY_MIN_SNAPSHOTS} points."
            )
        else:
            _notice = (
                f"**Collecting history:** {view.live_snapshot_count} of "
                f"{TEMPORAL_HISTORY_MIN_SNAPSHOTS} live Pulse Snapshots of "
                f"{view.state.layer} citywide so far. "
                f"The rolling trend appears once the trend in view has "
                f"{TEMPORAL_HISTORY_MIN_SNAPSHOTS} points."
            )
        trend_panel = mo.callout(mo.md(_notice), kind="info")
    else:
        _metric_title = display.district_title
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
    trend_state_id = view.state.state_id
    trend_panel
    return trend_panel, trend_state_id


@app.cell
def _(
    LOG,
    UTC,
    ack_url,
    bars_state_id,
    datetime,
    httpx,
    map_state_id,
    session_id,
    table_state_id,
    trend_state_id,
):
    # Depends on every view cell, so it runs only once they have all computed (ADR-0006).
    # The view is read twice per run and a new Surface Commit may land in between:
    # acknowledge only a Surface Commit every view cell drew from. A mixed run is followed
    # by a re-run anyway, since the watched surface_state.json changed.
    _seen = {map_state_id, bars_state_id, table_state_id, trend_state_id}
    if ack_url is not None and len(_seen) == 1 and "" not in _seen:
        (_state_id,) = _seen
        # One attempt, no retry: a Writer that is down costs this run 0.5 s at most.
        try:
            httpx.post(
                ack_url,
                json={
                    "state_id": _state_id,
                    "session_id": session_id,
                    "applied_at": datetime.now(UTC).isoformat(),
                },
                timeout=0.5,
                trust_env=False,  # loopback: never through a proxy from the environment
            ).raise_for_status()
        except httpx.HTTPError as _error:
            LOG.warning("Acknowledgement of %s not sent: %s", _state_id, _error)
    return


if __name__ == "__main__":
    app.run()
