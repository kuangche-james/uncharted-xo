# uncharted-xo — Taipei Urban Pulse PoC

A Proof of Concept exploring a **split-screen Omarchy desktop data visualizations* on GCP (`uncharted-xo`), combining:

- **[`expo/exact`](https://github.com/expo/exact):** Native Wayland HUD (`Contract` UI + Canvas 2D sparklines + Rust/Hermes data seam)
- **[Polars](https://docs.pola.rs/):** Fast LazyFrame analytics over live Taipei City open data feeds
- **[Marimo](https://docs.marimo.io/):** Reactive Altair visualizations with `mo.watch.file()` and linked brushing
- **[Omarchy](https://omarchy.org/):** Headless Arch Linux + Hyprland + Mesa Lavapipe + `colors.toml` theming on a GCP Spot VM

## Documentation & Milestone Plan

- **[Agent Guide (`AGENTS.md`)](AGENTS.md)** — Context pointers, `mattpocock-skills` workflow routing, and project invariants.
- **[Domain Glossary (`CONTEXT.md`)](CONTEXT.md)** — Canonical ubiquitous language for Taipei Urban Pulse.
- **[Architecture Decision Records (`docs/adr/`)](docs/adr/)** — Key architectural trade-offs (`0001`–`0004`).
- **[Analytics Module Design](docs/architecture/analytics-design.md)** — Deep-module `PulseCockpit` interfaces, seams, and adapters for Milestone 1 (`analytics/`).
- **[4-Milestone PoC Plan](docs/poc-plan.md)** — Architecture, dual-tunnel access, 4 milestones with verification gates, and risk mitigations.

### Research Notes
- [GCP Runtime (`uncharted-xo`)](docs/research/gcp-runtime.md) — Spot `e2-standard-4`, Arch GCE image import, networking guardrails.
- [Omarchy & Headless Wayland](docs/research/omarchy-headless-wayland.md) — No-LUKS cloud adaptation, `colors.toml` theme hooks, Aquamarine headless Hyprland, Lavapipe, and loopback `wayvnc`.
- [`expo/exact` Framework & Linux Host](docs/research/expo-exact-framework.md) — Contract DSL, capability `grants`, `host/linux` (`vello`/`tiny-skia`), CLI, and 10-operation agent driver.
- [Polars, Marimo & Taipei Open Data](docs/research/polars-marimo-taipei-viz.md) — LazyFrames, `mo.watch.file`, `mo.ui.altair_chart`, and zero-key YouBike 2.0 / TCMSV Parking / AirBox endpoints.
