# 0004: TypeScript/Hermes HTTP Seam for Exact HUD with Rust Crate Fallback

Status: superseded by [ADR-0005](0005-declared-source-seam-with-rust-fallback.md)

We implement the `expo/exact` HUD data seam in TypeScript/Hermes (`app.ts`) calling `127.0.0.1:8787` (`/kpi`, `/filter`, `/theme`) under a single `net.fetch http://127.0.0.1:8787` capability grant, keeping `analytics/src/analytics/theme.py` as the single parser of `~/.local/state/omarchy/current/theme/colors.toml`. A Rust data crate remains the explicit fallback only if prebuilt Hermes bundling fails on rolling Arch Linux.

## Considered Options

- **Rust data crate reading `colors.toml` and Parquet directly:** Eliminates the JS engine on native hosts, but duplicates `colors.toml` parsing across Python and Rust and adds pre-1.0 Exact workspace wiring.
- **Authenticate callers of `127.0.0.1:8787` (shared token for the HUD and the `theme-set` hook):** Rejected for M1 (owner decision, 2026-12-06). It adds a secret to provision and rotate across two clients to defend against other local processes, and the VM has none: it is single-user and reachable only through IAP.

## Consequences

- Live theme reloads travel through one shared path (`omarchy/hooks/theme-set` → `POST /theme/reload` → `/theme` + `surface_state.json`), keeping the HUD and Workbench palettes synchronized.
- Loopback is the trust boundary: any process on the VM can call `/filter` and `/theme/reload`. `serve_http` binds only to `127.0.0.1`, caps request bodies at 16 KiB and times out stalled connections. Revisit caller authentication if the VM ever runs other users or untrusted services.
