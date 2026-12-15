# 0003: Cross-District Spatial Anomalies Without Cold-Start Synthetic Backfill

Status: accepted

We compute **Spatial Anomaly** z-scores across Taipei's twelve Districts from Snapshot 1 using authentic live observations, letting temporal rolling sparklines activate naturally once three live snapshots exist, while gating any synthetic history strictly behind an explicit `--backfill-demo` CLI flag.

> **Implementation note (M3, [#13](https://github.com/kuangche-james/uncharted-xo/issues/13)):** history is counted per active Layer: a live snapshot is a stored, non-synthetic Pulse Snapshot whose active Layer is not from a fallback, and `live_snapshot_count` drives the HUD's "n/3", so it changes when the Layer changes (owner's choice on #13). The trend turns on once it has three points to draw, so it never turns on with fewer. A sparkline point whose active Layer came from a fallback payload is left out. Explicit `--backfill-demo` points always plot, even when copied from a fallback capture, and count toward the three, never toward the live count, so a seeded trend can show while the HUD's count still reads below 3. The flag gates creating them, not showing them: a later run without the flag keeps plotting seeded points until 24h retention drops them (owner's choice on #13).

## Considered Options

- **Auto-seed 30 minutes of jittered synthetic rows on startup:** Populates time-series charts immediately at minute zero, but mixes fabricated timestamps into live municipal telemetry by default.

## Consequences

- Both the HUD and Workbench must render cleanly when fewer than three live snapshots exist, showing cross-district rankings immediately alongside a collecting-history state for temporal trends.
