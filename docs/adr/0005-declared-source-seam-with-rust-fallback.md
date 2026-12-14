# 0005: Contract Declared Sources for the Exact HUD Seam, with a Rust Crate Fallback

Status: accepted (supersedes [ADR-0004](0004-hermes-http-seam-with-rust-fallback.md))

The `expo/exact` HUD reads and writes the Writer on `127.0.0.1:8787` through **Contract declared sources** in `exact-app/app.contract`, with no JavaScript engine: `source kpi()`, `source theme(version: number)` (read as `resource palette = theme() with k.state.theme_version`), and a POST `source setFilter(district: option<string>, layer: string)` with `body json`, sent from an action with `mutation … refreshes k`. A `task … mount` with `every(5000, tick)` refreshes `/kpi` every 5 s. There is no `app.ts` and no `grants` line: the bake writes `net.fetch http://127.0.0.1:8787` from each source's origin. The Linux build still needs a Rust data crate, so `exact-app` carries an empty one. Zone 2 is plain Contract: the top 8 Districts as bar rows (`fraction × 100%` widths, tinted from `palette.*`) and the 24h trend as an inline SVG `polyline` through every Pulse Snapshot. `analytics/src/analytics/theme.py` stays the only parser of `colors.toml`; the HUD reads only `/theme`'s hex strings.

Decided on [#79](https://github.com/kuangche-james/uncharted-xo/issues/79) (seam) and [#80](https://github.com/kuangche-james/uncharted-xo/issues/80) (Zone 2), from a pinned-source read of `expo/exact@e525fdb` ([exact-data-seam.md](../research/exact-data-seam.md)) and runs in the sandbox and on the VM ([exact-spike.md](../research/exact-spike.md), [#78](https://github.com/kuangche-james/uncharted-xo/issues/78)).

## Considered Options

- **`app.ts` on Hermes (ADR-0004):** Works on Arch (glibc 2.44, GCC 16), so ADR-0004's reason for a fallback is gone. It adds a JS engine, a pinned Hermes bundle and a `grants` line for calls that declared sources already make. Kept only for what declared sources can't do: streams, retries, or an origin read from `env`.
- **A Rust data crate doing the HTTP calls:** The fallback if declared sources hit a snag. More code and pre-1.0 workspace wiring for the same five calls.
- **Canvas 2D for Zone 2:** On Linux, Canvas 2D always rasterizes on the CPU with tiny-skia, so it gains nothing from Lavapipe, and it needs `app.ts` or a Rust `draw_2d`. Contract bars and the SVG line can be checked by `testId` and repaint on a theme change with no draw code.
- **A bar-strip sparkline (#79's first pick):** Replaced by the SVG line on #80. Measured on the sandbox, 1,440 points at a 5 s refresh cost 0.4% CPU against 0.3% for the strip, at the same 66 MB RSS.

## Consequences

- Declared sources are the only seam proven end to end against our Writer in a production build: 6/6 seam checks and `test linux` 4/4, with no Hermes linked.
- The Writer's port lives in `app.contract`'s source URLs. Moving it means editing the Contract, since a declared source has no `env`-driven origin.
- The trust boundary is unchanged from ADR-0004: loopback only, no caller authentication, and `serve_http`'s body cap and timeouts.
- The live theme path is unchanged: `theme-set` → `POST /theme/reload` → `/theme` and `surface_state.json`. The HUD sees a theme change within one 5 s poll, through `theme_version`.
- Painter, decided outside this ADR on [#81](https://github.com/kuangche-james/uncharted-xo/issues/81): the HUD paints with `tiny-skia` by default, and `vello` runs only as the gated comparison. This revises [ADR-0001](0001-omarchy-lite-headless-on-gce.md)'s consequence that kept `tiny-skia` as a fallback for `vello` artifacts.
