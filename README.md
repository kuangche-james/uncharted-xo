# uncharted-xo — Taipei Urban Pulse PoC

A Proof of Concept exploring a **split-screen Omarchy desktop data console** on GCP (`uncharted-xo`), combining:

- **[`expo/exact`](https://github.com/expo/exact):** Native Wayland HUD (`Contract` UI with bars and an SVG trend line, reading the Writer through Contract declared sources)
- **[Polars](https://docs.pola.rs/):** Fast LazyFrame analytics over live Taipei City open data feeds
- **[Marimo](https://docs.marimo.io/):** Reactive Altair visualizations with `mo.watch.file()` and linked brushing
- **[Omarchy](https://omarchy.org/):** Headless Arch Linux + Hyprland + Mesa Lavapipe + `colors.toml` theming on a GCP Spot VM

## Documentation & Milestone Plan

- **[Agent Guide (`AGENTS.md`)](AGENTS.md)** — Context pointers, `mattpocock-skills` workflow routing, and project invariants.
- **[Domain Glossary (`CONTEXT.md`)](CONTEXT.md)** — Canonical ubiquitous language for Taipei Urban Pulse.
- **[Architecture Decision Records (`docs/adr/`)](docs/adr/)** — Key architectural trade-offs (`0001`–`0006`).
- **[Analytics Module Design](docs/architecture/analytics-design.md)** — Deep-module `PulseEngine` interfaces, seams, and adapters for Milestone 1 (`analytics/`).
- **[PoC Report](docs/poc-report.md)** — What M4 proved on the VM: Go/No-Go, screenshots, benchmarks, known limits and cost, from the evidence in [`docs/evidence/m4/`](docs/evidence/m4/).
- **[4-Milestone PoC Plan](docs/poc-plan.md)** — Architecture, dual-tunnel access, 4 milestones with verification gates, and risk mitigations.

### Research Notes
- [GCP Runtime (`uncharted-xo`)](docs/research/gcp-runtime.md) — Spot `e2-standard-4`, Arch GCE image import, networking guardrails.
- [Omarchy & Headless Wayland](docs/research/omarchy-headless-wayland.md) — No-LUKS cloud adaptation, `colors.toml` theme hooks, Aquamarine headless Hyprland, Lavapipe, and loopback `wayvnc`.
- [`expo/exact` Framework & Linux Host](docs/research/expo-exact-framework.md) — Contract DSL, capability `grants`, `host/linux` (`vello`/`tiny-skia`), CLI, and 10-operation agent driver (from Exact's docs; superseded by the three notes below).
- [Exact Data Seam](docs/research/exact-data-seam.md) — `app.ts`/Hermes vs Contract declared sources vs a Rust crate for the HUD's calls to the Writer, read at the pin.
- [Exact Pin & Linux Setup](docs/research/exact-linux-setup.md) — the `e525fdb` pin, setup on Arch, painters and display modes on the VM.
- [Exact Spike on Our Stack](docs/research/exact-spike.md) — Exact built on Arch and run in Hyprland on `vkms` + Lavapipe: what worked, sizes, and Hyprland 0.57's Lua `hyprctl dispatch`.
- [Polars, Marimo & Taipei Open Data](docs/research/polars-marimo-taipei-viz.md) — LazyFrames, `mo.watch.file`, `mo.ui.altair_chart`, and zero-key YouBike 2.0 / TCMSV Parking / AirBox endpoints.
