# 0002: Split Pulse Snapshot Parquet and Atomic Surface State JSON

Status: accepted (extended by [ADR-0006](0006-acknowledgements-through-the-writer-into-one-surface-log.md): Workbench Acknowledgements and the Surface Log)

We separate 60-second appended **Pulse Snapshots** (`data/taipei_pulse.parquet`, 24-hour rolling retention) from **Surface State** (`data/surface_state.json`, updated atomically via `127.0.0.1:8787` on `/filter` and `/theme/reload`), with the Marimo Workbench watching both files via `mo.watch.file()`.

## Considered Options

- **Rewrite one filtered `active_view.parquet` per HUD click:** Creates write contention with the 60-second poller, slows UI clicks, and prevents the Workbench from zooming back out to all of Taipei independently.
- **Separate database daemon (e.g., DuckDB/SQLite server):** Adds an extra stateful process and schema migration surface unnecessary for a 24-hour PoC window.

## Consequences

- Both `data/taipei_pulse.parquet` and `data/surface_state.json` must be published via temp-file write-and-rename so `mo.watch.file()` never reads partial writes.
