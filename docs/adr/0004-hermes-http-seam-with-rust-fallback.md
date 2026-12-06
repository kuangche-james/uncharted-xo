# 0004: TypeScript/Hermes HTTP Seam for Exact HUD with Rust Crate Fallback

Status: accepted

We implement the `expo/exact` HUD data seam in TypeScript/Hermes (`app.ts`) calling `127.0.0.1:8787` (`/kpi`, `/filter`, `/theme`) under a single `net.fetch http://127.0.0.1:8787` capability grant, keeping `analytics/theme.py` as the single parser of `~/.local/state/omarchy/current/theme/colors.toml`. A Rust data crate remains the explicit fallback only if prebuilt Hermes bundling fails on rolling Arch Linux.

## Considered Options

- **Rust data crate reading `colors.toml` and Parquet directly:** Eliminates the JS engine on native hosts, but duplicates `colors.toml` parsing across Python and Rust and adds pre-1.0 Exact workspace wiring.

## Consequences

- Live theme reloads travel through one shared path (`omarchy/hooks/theme-set` → `POST /theme/reload` → `/theme` + `surface_state.json`), keeping the HUD and Workbench palettes synchronized.
