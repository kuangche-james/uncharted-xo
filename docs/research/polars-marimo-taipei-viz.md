# Research Note: Polars, Marimo & Taipei City Real-Time Open Data

> **Scope:** Combining Polars LazyFrames, Marimo reactive notebooks/apps, and zero-key Taipei City real-time open data feeds into a fast analytical workbench.

---

## 1. Polars (`docs.pola.rs`)

- **Why Polars Fits `e2-standard-4`:** Written in Rust with multi-threaded Arrow execution, Polars evaluates multi-source joins, coordinate transforms, and rolling anomaly scores in milliseconds on 4 vCPUs without heavy JVM or pandas memory bloat.
- **Core Idioms for This PoC:**
  - **`pl.read_json()` / `pl.DataFrame()`:** Parse live HTTP JSON payloads (YouBike 2.0, Taipei Parking, AirBox) cleanly into typed Arrow columns.
  - **`pl.scan_parquet()`:** Lazily scan appended time-series snapshots (`data/taipei_pulse.parquet`) with automatic **predicate pushdown** and **projection pushdown**.
  - **`.rolling()` Expressions:** Compute sliding-window moving averages, rolling standard deviations, and z-score anomalies over timestamped station/district series.
  - **`collect(engine="streaming")`:** Modern Polars streaming engine API (replacing older `streaming=True` syntax) for chunked, memory-bounded execution as time-series history grows.
- **Dependency Management:** Manage Python packages strictly with **`uv`** (`pyproject.toml` + `uv.lock`) inside a project virtual environment—never global `pip install`.

---

## 2. Marimo (`docs.marimo.io`)

- **Reactive DAG Execution:** Marimo stores notebooks as clean `.py` scripts and maintains a deterministic dependency graph across cells, preventing stale or out-of-order state.
- **Key Reactive Primitives for `Taipei Urban Pulse`:**
  - **`mo.watch.file("data/taipei_pulse.parquet")`:** Watches the Parquet file on disk and automatically re-executes downstream Polars/Altair cells whenever the ingestion engine atomically swaps a new snapshot.
  - **`mo.ui.refresh(options=["15s", "1m", "5m"])`:** Optional user-controlled refresh cadence widget.
  - **`mo.ui.altair_chart(chart, chart_selection=True, legend_selection=True)`:** Wraps Altair/Vega-Lite charts so mouse brushes and legend clicks stream selected rows back to Python as `chart.value`—enabling linked geo-map → bar chart → `mo.ui.table` filtering without callback boilerplate.
  - **`mo.ui.table()`:** Interactive, paginated, searchable table bound directly to the brushed Polars DataFrame.
- **Unified Omarchy Theme Integration:** Read `~/.local/state/omarchy/current/theme/colors.toml` (with Tokyo Night fallback) at startup and register a matching custom theme via `alt.theme.register(name, enable=True)` (Altair ≥ 5.5; the older `alt.themes` API is deprecated).
- **Headless Server Mode (GCP / Hyprland):**
  ```bash
  uv run marimo run analytics/workbench.py --headless --host 127.0.0.1 --port 2718 --watch
  ```
  - Accessible inside Hyprland via Chromium `--app=http://127.0.0.1:2718` and from a local workstation via SSH port forwarding (`-L 2718:127.0.0.1:2718`).

---

## 3. Taipei City Real-Time Open Data Feeds (Zero API Key Required)

All three primary feeds are publicly accessible via HTTP GET without registration or API keys:

| Feed | Endpoint | Refresh | Key Fields & Polars Processing |
| :--- | :--- | :--- | :--- |
| **YouBike 2.0 Live Stations** *(Taipei DOT)* | `https://tcgbusfs.blob.core.windows.net/dotapp/youbike/v2/youbike_immediate.json` | **1 min** | ~1,400+ stations: `sno`, `sna`, `sarea` (district), `Quantity` (capital `Q` in live JSON), `available_rent_bikes`, `available_return_bikes`, `latitude`, `longitude`, `mday`, `act`. Compute occupancy % and empty/full rebalancing urgency. |
| **Taipei Real-Time Parking Availability** *(TCMSV)* | Live: `https://tcgbusfs.blob.core.windows.net/blobtcmsv/TCMSV_allavailable.json`<br>Meta: `https://tcgbusfs.blob.core.windows.net/blobtcmsv/TCMSV_alldesc.json` | **1–5 min** | Join live availability onto static metadata by `id`; filter sentinel `-9` (N/A) on `availablecar`/`availablemotor`; convert TWD97 TM2 (`tw97x`, `tw97y`, EPSG:3826) → WGS84 lat/lon. |
| **LASS / AirBox Micro-Sensors** *(PM2.5 + Weather)* | `https://pm25.lass-net.org/data/last-all-airbox.json` | **~5 min** | Plain JSON (`last-all-airbox.json.gz` can return `0` bytes; `parse_airbox` accepts plain JSON or gzip for the compact offline fixture); require [Taipei City membership](taipei-city-boundary.md) (#325) as well as the Taipei City bounding box (`24.95–25.22°N, 121.45–121.67°E`) and `area` = `taipei`, since the box also covers parts of New Taipei (live file read 2026-12-27, still dated 2026-09-01: 7 of 462 records had no `area`, none of them inside the box; of the 93 inside, 64 were `taipei`, 26 `new_taipei` and 3 another value: a New Taipei school marked `NA`, `RP.Q7.HCMC.VN` marked `kaohsiung`, and `E2` marked `taichuang`, whose coordinates are in Taipei but which is dropped); extract `s_d0` (PM2.5), `s_t0` (temp °C), `s_h0` (humidity %). |

### Supplemental No-Key Portal
- **Taipei Open Data Platform (`data.taipei`):** `https://data.taipei/opendata/datalist/apiAccess?scope=resourceAquire&rid=<RID>` provides additional no-key municipal JSON feeds if needed later.

---

## Primary Sources

- [Polars Documentation (`docs.pola.rs`)](https://docs.pola.rs/)
- [Marimo Documentation (`docs.marimo.io`)](https://docs.marimo.io/)
- [Taipei City Open Data Platform (`data.taipei`)](https://data.taipei/)
- [LASS Open Environmental Sensor Network (`lass-net.org`)](https://pm25.lass-net.org/)
