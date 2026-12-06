# 0003: Cross-District Spatial Anomalies Without Cold-Start Synthetic Backfill

Status: accepted

We compute **Spatial Anomaly** z-scores across Taipei's twelve Districts from Snapshot 1 using authentic live observations, letting temporal rolling sparklines activate naturally once three live snapshots exist, while gating any synthetic history strictly behind an explicit `--backfill-demo` CLI flag.

> **Implementation note (M1):** history currently activates at three stored Pulse Snapshots, fallback captures included. Counting only live snapshots is deferred to M3 ([#13](https://github.com/kuangche-james/uncharted-xo/issues/13)).

## Considered Options

- **Auto-seed 30 minutes of jittered synthetic rows on startup:** Populates time-series charts immediately at minute zero, but mixes fabricated timestamps into live municipal telemetry by default.

## Consequences

- Both the HUD and Workbench must render cleanly when fewer than three live snapshots exist, showing cross-district rankings immediately alongside a collecting-history state for temporal trends.
