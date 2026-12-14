# Research Note: `expo/exact` Framework & Linux Host

> **Superseded where it differs from the code.** This is the research as done on 2026-12-01, from Exact's docs alone, kept as written. What was decided is in [ADR-0005](../adr/0005-declared-source-seam-with-rust-fallback.md) and [poc-plan.md § Milestone 3](../poc-plan.md#milestone-3-expoexact-linux-host--3-zone-native-taipei-hud); what gets built goes into `exact-app/` (pinned in `exact-app/exact.pin`) and `omarchy/setup.sh`, from [#87](https://github.com/kuangche-james/uncharted-xo/issues/87) on. The pinned-source research and runs that replace it are [exact-data-seam.md](exact-data-seam.md) (data seam), [exact-linux-setup.md](exact-linux-setup.md) (pin and Linux setup) and [exact-spike.md](exact-spike.md) (the spike on our stack).

> **Scope:** Evaluating Expo's experimental, agent-native `expo/exact` runtime for building a native Wayland desktop HUD on Omarchy (Arch Linux).

---

## 1. Overview & Stability Posture

- **Repository:** [`github.com/expo/exact`](https://github.com/expo/exact)
- **Status:** Pre-1.0, experimental, rapidly iterating cross-platform application runtime by Expo targeting **web, iOS, macOS, and Linux** without WebViews, Electron, or a React/JS UI bridge.
- **Pinning Requirement:** Because CLI flags and `Contract` syntax evolve rapidly pre-1.0, **pin a specific Git commit SHA** for the duration of the PoC and avoid unpinned `exact.mjs update` runs mid-milestone.

---

## 2. Core Architecture: Contract + Data Seam

### A. Declarative UI (`app.contract`)
- UI structure, shapes, state, actions, and views live in `.contract` files—a compact, strictly typed DSL with **no arbitrary business logic or side effects** inside views.
- A **4-pass compiler** (syntax, types, analysis, lowering) compiles `app.contract` into a compact binary execution plan with baked initial constants, enabling **zero-JS first-frame rendering**.

Example pattern:
```contract
shape DistrictMetric
  district: string
  bikes: number
  urgency: number

component TaipeiHud
  state selectedDistrict = "All"

  resource metrics = loadMetrics(selectedDistrict) as shape DistrictMetric[]

  view main testId="root" width="100%" height="100%" column padding=16 gap=12
    text "Taipei Urban Pulse" font="-exact-title1"
    for item in metrics key=item.district
      row padding=8
        text item.district
```

### B. Data Seam & Capability Grants (`app.ts` or Rust Data Crates)
- Application logic sits behind the data seam in either:
  - **TypeScript (`app.ts`):** Compiled AOT into **Hermes bytecode** on native hosts and loaded asynchronously *after* the first frame paints.
  - **Rust data crates:** Native Rust (or Wasm) modules with direct system/file capabilities.
- **Explicit Capability Grants:** Network origins, local filesystem paths, SQLite, and device capabilities must be declared via `grants` in `app.ts` (enforced at build and runtime):
  ```ts
  export const grants = [
    'net.fetch http://127.0.0.1:8787',
    'fs.read app:/data',
  ].join('\n');
  ```

### C. Universal Graphics Primitives
- Beyond layout primitives (`row`, `column`, `text`), Exact provides **Canvas 2D** and **SVG** universally across hosts (plus modular `wgpu` shader canvases), making it well suited for lightweight native sparklines and KPI bars inside the PoC HUD.

---

## 3. Linux Host Architecture (`host/linux`)

| Layer | Technology | Role in PoC |
| :--- | :--- | :--- |
| **Runner & Layout** | Rust VM (`runner/`) + forked **Taffy** | Executes compiled binary plans and computes CSS-style layout natively without JS on the UI path. |
| **Windowing & Input** | `winit` + `libxkbcommon` + AccessKit (AT-SPI) | Native Wayland window events, keyboard input, and accessibility tree. |
| **Display Targets** | **Wayland window**, **DRM/KMS** (`EXACT_ROTATE`), or **offscreen/headless buffer** | Runs windowed inside Hyprland or headlessly for automated tests (`EXACT_VNC` also supported). |
| **Graphics Backends** | **`vello`** (`wgpu` / Vulkan) and **`tiny-skia`** (CPU 2D) | `vello` renders via Mesa Lavapipe on GCP; `tiny-skia` acts as pure-CPU 2D fallback if needed. |

---

## 4. Toolchain, CLI & 10-Operation Agent Driver

### Linux / Arch Prerequisites
- `rustup` (honors `rust-toolchain.toml` in `expo/exact`) and `bun`
- Arch native build & Wayland/Vulkan packages:
  ```bash
  sudo pacman -S base-devel pkgconf cmake clang wayland wayland-protocols libxkbcommon fontconfig vulkan-icd-loader
  ```

### Core CLI Commands (`bun`)
```bash
# One-time setup & platform check
bun scripts/exact.mjs setup
bun scripts/exact.mjs setup --check --platform linux

# Scaffold a new app
bun <exact-path>/scripts/exact.mjs new ~/uncharted-xo/exact-app

# Verify & test Linux host headlessly
bun exact.mjs verify linux
bun exact.mjs test linux

# Run native Linux Wayland window (or build directly)
bun exact.mjs linux
bun scripts/build-linux.mjs <app-name>
```

### Built-In Agent Driver
Exact exposes a 10-operation deterministic driver across all hosts (`tree`, `screenshot`, `tap`, `type`, `state`, `layout`, `logs`, `clock`, `prefer`, `perf`) plus `.test.contract` suites—allowing automated end-to-end verification of taps, state transitions, and visual snapshots without timing flakes.

---

## Primary Sources

- [expo/exact GitHub Repository](https://github.com/expo/exact)
