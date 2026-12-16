"""THROWAWAY PROBE for #117: analytics/src/analytics/workbench.py plus two probe cells
(identity, ack). Not for main. Env: PROBE_ACK_LOG (JSON lines), PROBE_ACK_URL (POST target).

Taipei Urban Pulse Workbench, built with Marimo on top of PulseEngine.

    cd analytics && uv run marimo edit src/analytics/workbench.py --host 127.0.0.1 --port 2718

Reads `TAIPEI_PULSE_DATA_DIR` (default `data`), the folder the poller writes. Every number
comes through PulseEngine's interface; the Workbench only arranges and draws it.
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
    import math
    import os
    from pathlib import Path

    import altair as alt
    import marimo as mo

    from analytics.engine import TEMPORAL_HISTORY_MIN_SNAPSHOTS, PulseConfig, PulseEngine

    return (
        PulseConfig,
        PulseEngine,
        TEMPORAL_HISTORY_MIN_SNAPSHOTS,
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
    map_chart
    return (map_chart,)


@app.cell
def _(all_districts, engine, map_chart):
    brushed_ids = brushed_entity_ids(map_chart.selections, map_chart.value)
    view = engine.workbench_view(brushed_ids=brushed_ids, all_districts=all_districts.value)
    return (view,)


@app.cell
def _(alt, display, view):
    _district_metric = display.district_metric
    _metric_title = display.district_title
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
    return


@app.cell
def _(mo, view):
    mo.ui.table(view.entities, label="Entities in view", page_size=10)
    return


@app.cell
def _(TEMPORAL_HISTORY_MIN_SNAPSHOTS, alt, display, mo, view):
    if view.history is None:
        trend_panel = mo.callout(
            mo.md(
                f"**Collecting history:** {view.live_snapshot_count} of "
                f"{TEMPORAL_HISTORY_MIN_SNAPSHOTS} live Pulse Snapshots of "
                f"{view.state.layer} citywide so far. "
                f"The rolling trend appears once the trend in view has "
                f"{TEMPORAL_HISTORY_MIN_SNAPSHOTS} points."
            ),
            kind="info",
        )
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
    trend_panel
    return (trend_panel,)



@app.cell
def _(mo):
    # PROBE: who am I? One kernel per browser session; this cell runs once per kernel.
    import datetime as _dt
    import json as _json
    import os as _os
    import sys as _sys
    import threading as _threading
    import uuid as _uuid

    _req = mo.app_meta().request
    marimo_session_id = (_req.query_params.get("session_id") or [None])[0] if _req else None
    kernel_id = _uuid.uuid4().hex[:8]  # minted by the notebook: unique per kernel, even across restarts
    kernel_facts = {
        "pid": _os.getpid(),
        "kernel_thread": _threading.get_ident(),
        "altair_module_id": id(_sys.modules["altair"]),
        "mode": mo.app_meta().mode,
        "ws_path": _req.url["path"] if _req else None,
        "query_param_keys": sorted(_req.query_params) if _req else None,
        "kernel_started": _dt.datetime.now(_dt.UTC).isoformat(),
    }
    acked_states = set()  # per-kernel dedupe of (state key)
    mo.md(
        f"probe-identity session_id=<code id='probe-sid'>{marimo_session_id}</code> "
        f"kernel_id=<code id='probe-kid'>{kernel_id}</code> facts={_json.dumps(kernel_facts)}"
    )
    return acked_states, kernel_facts, kernel_id, marimo_session_id


@app.cell
def _(
    acked_states,
    alt,
    base_view,
    header,
    kernel_facts,
    kernel_id,
    map_chart,
    marimo_session_id,
    mo,
    state_file,
    trend_panel,
):
    # PROBE: ack the applied Surface State once per (state, session). Depends on the drawn
    # cells so it runs after them in this kernel's topological order.
    import datetime as _dt
    import json as _json
    import os as _os
    import threading as _threading

    import httpx as _httpx

    _watched = (state_file, header, map_chart, trend_panel)
    _s = base_view.state
    _state_key = f"{_s.updated_at.isoformat()}|tv={_s.theme_version}"
    _now = _dt.datetime.now(_dt.UTC)
    _ack = {
        "state_key": _state_key,
        "layer": _s.layer,
        "district": _s.district,
        "theme_version": _s.theme_version,
        "palette": base_view.palette.name,
        "palette_background": base_view.palette.background,
        "altair_active_theme": alt.theme.active,
        "session_id": marimo_session_id,
        "kernel_id": kernel_id,
        "pid": kernel_facts["pid"],
        "kernel_thread": kernel_facts["kernel_thread"],
        "run_thread": _threading.get_ident(),
        "applied_at": _now.isoformat(),
        "latency_ms": round((_now - _s.updated_at).total_seconds() * 1000),
        "duplicate_in_kernel": _state_key in acked_states,
    }
    acked_states.add(_state_key)
    with open(_os.environ.get("PROBE_ACK_LOG", "/tmp/probe-acks.jsonl"), "a") as _f:
        _f.write(_json.dumps(_ack) + "\n")
    if _os.environ.get("PROBE_ACK_URL"):
        try:
            _httpx.post(_os.environ["PROBE_ACK_URL"], json=_ack, timeout=2)
        except _httpx.HTTPError as _error:
            _ack["post_error"] = str(_error)
    mo.md(f"probe-ack <code id='probe-ack'>{_json.dumps(_ack)}</code>")
    return


if __name__ == "__main__":
    app.run()
