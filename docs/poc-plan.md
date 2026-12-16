# PoC Plan: Taipei Urban Pulse (`uncharted-xo`)

> **Objective:** Build and verify a split-screen **Taipei Urban Pulse** data console combining **`expo/exact`** (native Wayland HUD), **Polars** (high-speed analytics), and **Marimo** (reactive Altair visualizations) running on **Omarchy-Lite** (headless Arch + Hyprland + Lavapipe) on a **GCP Spot VM** (`uncharted-xo`, `us-central1`).

---

## 1. Architecture Overview

```mermaid
flowchart LR
    subgraph Feeds["Taipei Real-Time Open Data (No API Key)"]
        YB["YouBike 2.0 JSON\n(1 min refresh)"]
        PK["TCMSV Parking JSON\n(Avail + Meta)"]
        AB["LASS / AirBox PM2.5\n(Gzipped JSON)"]
    end

    subgraph Engine["Polars Data Engine (uv Python)"]
        PL["Polars LazyFrame Pipeline\nJoin + TWD97->WGS84 + Spatial Z-Score"]
        PQ["data/taipei_pulse.parquet\n(24h Rolling Snapshots)"]
        ST["data/surface_state.json\n(Atomic Filter & Theme State)"]
        API["Local Micro-API\n127.0.0.1:8787 (/kpi, /filter, /theme)"]
    end

    subgraph Hyprland["Omarchy-Lite Headless Hyprland (Lavapipe + WayVNC :5900)"]
        EX["Left Tile: expo/exact Native Wayland HUD\n3-Zone UI + Contract Bars & SVG Trend + Control Rail"]
        MO["Right Tile: Marimo Reactive Workbench :2718\nmo.watch.file + Altair Charts + mo.ui.table"]
    end

    TH["Omarchy Theme\ncolors.toml + theme-set hook"] -.->|"POST /theme/reload"| API

    YB --> PL
    PK --> PL
    AB --> PL
    PL --> PQ
    PL --> API
    API --> ST
    EX <-->|"Filter / Theme / KPI JSON"| API
    PQ -->|"mo.watch.file"| MO
    ST -->|"mo.watch.file"| MO
```

### Dual-Tunnel Workstation Access (IAP-Only, Zero Public App or SSH Ports)
Inbound TCP `22` is restricted to Google's IAP range (`35.235.240.0/20`) on target tag `exact-poc`. A single IAP SSH tunnel from the local workstation exposes both the full tiled desktop and direct low-latency Marimo interaction:
```bash
gcloud compute ssh arch@omarchy-exact-poc --project=uncharted-xo --zone=us-central1-a \
  --tunnel-through-iap -- -L 5900:127.0.0.1:5900 -L 2718:127.0.0.1:2718
```
- `127.0.0.1:5900` — Live Omarchy/Hyprland 50/50 split console via TigerVNC/RealVNC.
- `http://localhost:2718` — Direct 60 FPS browser view of the Marimo reactive workbench.

`infra/gcp/vnc.sh` runs this tunnel for the owner (5900 only; `--workbench` adds 2718), holding it in the foreground until Ctrl-C ([#47](https://github.com/kuangche-james/uncharted-xo/issues/47)).

---

## 2. Planned Repository Layout

```text
uncharted-xo/
├── AGENTS.md                          # Context pointers, uv commands, mattpocock-skills & invariants
├── CONTEXT.md                         # Domain glossary (via domain-modeling)
├── README.md
├── docs/
│   ├── adr/                           # Architecture decision records (via domain-modeling)
│   ├── architecture/
│   │   └── analytics-design.md        # Deep-module PulseEngine interfaces & seams (via codebase-design)
│   ├── poc-plan.md
│   ├── poc-report.md                  # Milestone 4 benchmark & Go/No-Go readout
│   └── research/
│       ├── gcp-runtime.md
│       ├── omarchy-headless-wayland.md
│       ├── expo-exact-framework.md
│       ├── exact-data-seam.md, exact-linux-setup.md, exact-spike.md
│       └── polars-marimo-taipei-viz.md
├── analytics/                         # Milestone 1 (uv Python + Polars + Marimo)
│   ├── pyproject.toml
│   ├── uv.lock
│   ├── fixtures/                      # Recorded Taipei JSON snapshots for deterministic offline tests
│   ├── src/analytics/
│   │   ├── theme.py                   # colors.toml -> Altair/Vega-Lite & Exact palette
│   │   ├── transforms.py              # Isolated feed parsers, TWD97->WGS84, spatial z-scores
│   │   ├── engine.py                  # PulseEngine: 24h Parquet retention, surface_state.json, 127.0.0.1:8787
│   │   ├── poller.py                  # The Writer: 60s poller + HUD HTTP API in one process (#15)
│   │   ├── scale.py                   # Scratch live-scale folder for the perf test and the gate (#16)
│   │   ├── gate.py                    # M2 gate's Python checks, called by gate-report.sh (#48)
│   │   └── workbench.py               # Marimo reactive dashboard
│   └── tests/                         # Offline pytest suite (TDD)
├── infra/gcp/                         # Milestone 2 (gcloud + wizard scripts, no Terraform)
│   ├── setup-project.sh               # Wizard: enable APIs, NTD 100 budget (owner runs once)
│   ├── test/                          # Offline bats tests against a fake gcloud
│   ├── build-image.sh                 # Ephemeral Debian Spot builder -> arch-base-xo
│   ├── builder-startup.sh             # Runs on the builder: fetch, verify, write the image
│   ├── arch-boxes.pin, arch-boxes.asc # Pinned arch-boxes build and signing key
│   ├── check-pin.sh                   # Weekly CI warning when the pin ages out
│   ├── up.sh                          # IAP firewall, Spot VM, nightly schedule, first-boot user-data
│   ├── vnc.sh                         # IAP tunnel to wayvnc (and the Workbench)
│   ├── cloudshell-vnc.sh/.html        # noVNC viewer for Cloud Shell's Web Preview (pins in novnc.pin)
│   ├── stop.sh                        # Stop VM cleanly ($0/hr compute & IP)
│   └── teardown.sh                    # Delete VM, 30 GB disk, image, firewall, schedule
├── omarchy/                           # Milestones 2–4 (Hyprland headless, WayVNC, Exact build, theme-set hook)
│   ├── setup.sh                       # First boot and reruns: arch-base-xo → Omarchy-Lite (#46)
│   ├── exact-build.sh                 # setup.sh's exact step: Exact at the pin, exact-app's builds (#90)
│   ├── packages                       # Arch packages setup.sh installs
│   ├── vendor/                        # Omarchy's theme engine + 24 colors.toml, pinned in SOURCE
│   ├── stand-ins                      # 28 Omarchy commands linked to `true` on the VM
│   ├── user/                          # arch's user services: Writer, Hyprland, wayvnc, Workbench, exact-app
│   ├── system/ + bin/                 # Idle poweroff timer and its check; M3's HUD window check
│   ├── gate-report.sh                 # M3 gate report with M2's checks as regression lines, run on the VM (#48, #93)
│   ├── config/                        # hyprland.lua, shared env file and profile.sh, sshd drop-in
│   └── test/                          # Offline bats tests + the Arch container check
└── exact-app/                         # Milestone 3 (README.md, exact.pin, app.json, exact.mjs + package.json, app.contract, empty Rust data crate, app.test.contract, scripts/check.sh + sandbox-root.sh, test/ bats)
```

---

## 3. Four-Milestone Delivery Plan

> *Settled execution order:* **Step C** (reconcile docs & pause for review) → **Step B** (`domain-modeling` for `CONTEXT.md` + `docs/adr/`) → push initial `main` with seeded `analytics/` scaffold + real Taipei fixtures → **Milestone 1** via 3 focused PRs.

### Milestone 1: Local Taipei Data Engine & Marimo Reactive Workbench
- **Estimated GCP Spend:** `$0.00` (developed offline from the local seed in agent-run GitHub PRs).
- **Goal:** Prove real-time 3-feed Taipei ingestion, Polars LazyFrame transformations, Omarchy palette theming, and reactive linked charts end-to-end with deterministic offline tests.
- **Skills (`mattpocock-skills`):** `codebase-design` (PRs 1–3 implement the exact `PulseEngine` **Interfaces** and **Seams** in [docs/architecture/analytics-design.md](architecture/analytics-design.md)), `tdd` (red-green-refactor for `theme.py`, `transforms.py`, `engine.py`), `code-review` (gate on each PR).
- **Seed (on `main` before the first PR):**
  - Initialize `analytics/pyproject.toml` + `uv.lock` (`polars`, `marimo`, `altair`, `httpx`, `pytest`, `ruff`) and record real Taipei JSON fixtures under `analytics/fixtures/`. `uv sync --locked` needs network access once to populate the uv cache. After that, `uv run pytest` runs offline against the fixtures.
- **3 Focused PRs:**
  1. **PR 1 (`theme.py` + `transforms.py`):**
     - Omarchy `colors.toml` parser (Tokyo Night fallback) + Altair/Vega-Lite theme registration.
     - Isolated parsers per feed (YouBike 2.0, TCMSV Parking live+meta with `-9` sentinel filter & TWD97→WGS84 projection, AirBox Taipei `24.95–25.22°N, 121.45–121.67°E` bbox filter).
     - Immediate **cross-district spatial z-scores** & rebalancing urgency on snapshot 1 (authentic live data; no synthetic timestamps), backed by `pytest` against `analytics/fixtures/`.
  2. **PR 2 (`engine.py` + `127.0.0.1:8787` API):**
     - 60s poller (three Layers fetched on worker threads) with per-Layer last-good/fixture fallback so one flaky Taipei endpoint never breaks the console.
     - Atomic write-and-rename updates to `data/taipei_pulse.parquet` with **24h rolling retention cap**, plus atomic `data/surface_state.json` on `POST /filter` and `POST /theme/reload`.
     - Endpoints: `/kpi`, `/filter`, `/theme`, `/theme/reload`, plus explicit `--backfill-demo` CLI flag for optional demo history, with integration tests.
  3. **PR 3 (`workbench.py`):**
     - Marimo reactive workbook watching **both** `data/taipei_pulse.parquet` and `data/surface_state.json` via `mo.watch.file()`.
     - Omarchy-themed linked `mo.ui.altair_chart` panels (Taipei geo-scatter map with brush selection, District bar chart, rolling time-series activating once it has 3 points; since M3 a point is a live snapshot of the active Layer or an opt-in `--backfill-demo` point, and the live count shown while it warms up counts live snapshots only, [#13](https://github.com/kuangche-james/uncharted-xo/issues/13)) + `mo.ui.table`, with smoke tests.
- **Verification Gate (M1):**
  - `uv sync --locked && uv run pytest && uv run ruff check .` passes offline across all 3 PRs.
  - Polars LazyFrame queries complete in `< 100 ms` (`collect(engine="streaming")`): **met at fixture scale** (HUD readout ~21 ms, Workbench view ~16–18 ms over a full 24h window). At about 20× the fixture rows (live station counts) both readouts measured 100–125 ms, so the live-scale check **moves to the M2 gate** ([#16](https://github.com/kuangche-james/uncharted-xo/issues/16), owner decision, 2026-12-06).
  - Live Taipei feeds ingest with zero API keys: **deferred to the M2 gate** (owner decision, 2026-12-06). The target platform is Omarchy on Linux; the analytics package is not supported on Windows, and the agent sandbox cannot reach the Taipei hosts.
  - Brushing stations on the Marimo geo-map reactively filters the downstream bar chart and `mo.ui.table`.

---

### Milestone 2: GCP Spot VM & Headless Omarchy-Lite Desktop
- **Estimated GCP Spend:** `~$0.50`
- **Goal:** Stand up a reproducible, budget-capped Arch Linux Spot VM in `uncharted-xo` (`us-central1`) running headless **Omarchy-Lite** (Hyprland + Lavapipe + `colors.toml` theme engine + loopback `wayvnc`) using `gcloud` CLI + `wizard` scripts (no Terraform).
- **Skills (`mattpocock-skills`):** `wizard` (interactive bash scripts for human-only GCP auth, budget alert, image build, and VNC tunnel), `diagnosing-bugs` (Lavapipe/Hyprland issues), `code-review` (M2 gate).
- **Before the first M2 issue:** run `grilling` on a table of every process (poller and HUD API writer, Workbench reader, HUD, `theme-set` hook) and the files each writes ([M1 retro](retros/m1.md)). Done in [#28](https://github.com/kuangche-james/uncharted-xo/issues/28).
- **Deliverables (`infra/gcp/` + `omarchy/`):**
  1. `infra/gcp/setup-project.sh` (owner-run wizard, [#41](https://github.com/kuangche-james/uncharted-xo/issues/41)): enable `compute.googleapis.com`, `iap.googleapis.com`, and `billingbudgets.googleapis.com` (`storage.googleapis.com` dropped in [#37](https://github.com/kuangche-james/uncharted-xo/issues/37)); configure an **NTD 100 (`100TWD`)** GCP Billing Budget alert on `uncharted-xo` (alerts at 50%, 90%, and 100% — reaching NTD 100), with `--credit-types-treatment=exclude-all-credits`. On a non-TWD billing account it stops and points to the equivalent-amount rule in [gcp-runtime.md § 5](research/gcp-runtime.md). Offline tests in `infra/gcp/test/` (bats + a fake `gcloud`, reused by later infra scripts) and `shellcheck` run in the `infra` CI workflow.
  2. `infra/gcp/build-image.sh [--replace]` (owner-run, [#42](https://github.com/kuangche-james/uncharted-xo/issues/42), design in [#36](https://github.com/kuangche-james/uncharted-xo/issues/36)): a throwaway Debian Spot builder (`--no-service-account --no-scopes`, `--instance-termination-action=DELETE`, `--max-run-duration=30m`) downloads the arch-boxes `Arch-Linux-x86_64-cloudimg` build pinned in `infra/gcp/arch-boxes.pin`, checks its signature against the pinned arch-boxes key and its SHA256, writes it raw onto a blank 10 GB `pd-balanced` disk (not `pd-standard`, whose ~2.4 MiB/s at this size could overrun the 30-minute cap; owner decision on #42), and reports through a guest attribute. The owner's machine then runs `gcloud compute images create arch-base-xo --source-disk=… --storage-location=us-central1` (no GCS bucket) and deletes the builder and disk. It refuses to overwrite `arch-base-xo` without `--replace`, which deletes the old image only after the new disk is verified. A weekly `infra` CI step (`check-pin.sh`) warns when the pin is over 75 days old or gone from the mirror (Arch deletes builds after about 90 days).
  3. `infra/gcp/up.sh` / `stop.sh` / `teardown.sh`: Provision Spot `e2-standard-4` (`--provisioning-model=SPOT --instance-termination-action=STOP`) with **`30 GB pd-standard`** (the free tier probably covers 30 GiB-month of `pd-standard` per account, per the pricing page, unconfirmed: check the first invoice, [#68](https://github.com/kuangche-james/uncharted-xo/issues/68); worst case `~$1.20/mo`, `~$0.04/day` at the standard rate, [gcp-guardrails.md § 3](research/gcp-guardrails.md)), ephemeral IPv4, IAP-only SSH firewall (`35.235.240.0/20`, zero public port 22), nightly GCE Instance Schedule, and the systemd 60-min idle `poweroff` timer: idle means no ESTABLISHED TCP connection on port 22 for 60 minutes, and a running `omarchy/setup.sh` (its lock held) counts as activity ([#89](https://github.com/kuangche-james/uncharted-xo/issues/89), M3), and sshd's `ClientAliveInterval 60` / `ClientAliveCountMax 3` closes a sleeping laptop's session (both installed by `omarchy/setup.sh`, deliverable 4). `up.sh [--commit <ref>]` ([#43](https://github.com/kuangche-james/uncharted-xo/issues/43)) creates `omarchy-exact-poc` from `arch-base-xo` with no service account, or starts it if stopped; adds the firewall rule `exact-poc-allow-iap-ssh` and deletes `default-allow-ssh`/`default-allow-rdp`; creates the **stop-only** schedule `exact-poc-nightly-stop` (02:00 `Asia/Taipei`, owner decision on #43) and grants the Compute Engine service agent `roles/compute.instanceAdmin.v1`; passes the owner's `~/.ssh/google_compute_engine.pub` as `ssh-keys` for `arch` (no OS Login, [#29](https://github.com/kuangche-james/uncharted-xo/issues/29)); and passes a `#cloud-config` `user-data` that installs `git`, clones the repo to `~arch/uncharted-xo` at an exact commit and runs `omarchy/setup.sh` once ([#38](https://github.com/kuangche-james/uncharted-xo/issues/38)). The commit defaults to the local `HEAD`, must be on an origin branch, and must contain `omarchy/setup.sh`. It ends by printing the serial-console command for `OMARCHY-LITE READY/FAILED`. Offline tests: `infra/gcp/test/up.bats`. `stop.sh` ([#44](https://github.com/kuangche-james/uncharted-xo/issues/44)) stops the VM and prints its own proof: `TERMINATED` and no `natIP` (when the VM exists), and no reserved external static addresses in the project ([#39](https://github.com/kuangche-james/uncharted-xo/issues/39)); any failed check exits non-zero. `teardown.sh` (#44) asks for `uncharted-xo` to be typed, then deletes the VM and its disk, the schedule (after the VM, [#30](https://github.com/kuangche-james/uncharted-xo/issues/30)), the firewall rule and `arch-base-xo`, and keeps the budget. Both report resources already gone instead of failing. Offline tests: `infra/gcp/test/stop.bats`, `teardown.bats`.
  4. **Omarchy-Lite** setup (clean Arch, no LUKS): one idempotent `omarchy/setup.sh`, run as root by first boot and re-runnable over SSH ([#46](https://github.com/kuangche-james/uncharted-xo/issues/46), decided in [#38](https://github.com/kuangche-james/uncharted-xo/issues/38)). It installs `hyprland`, `mesa`, `vulkan-swrast`, `vulkan-tools`, `wayvnc`, `seatd`, `wayland`, `libxkbcommon`, `fontconfig`, `rustup`, `bun` (Arch `extra`), `uv`, `chromium`, `diffutils` and the fonts `ttf-dejavu`, `noto-fonts` and `noto-fonts-cjk` (Traditional Chinese district names) with `pacman -Syu --needed`, then `uv sync --locked` as `arch`; plus Omarchy's `colors.toml` theme engine (`omarchy-theme-set`), vendored from a pinned `basecamp/omarchy` SHA (`a5874a3`) under `omarchy/vendor/` (not the `omarchy` package, which pulls in sddm, Quickshell and the Limine boot stack; [omarchy-theme-engine-lite.md](research/omarchy-theme-engine-lite.md)); the engine needs only `curl`. It sets `tokyo-night` once if no theme is chosen. The real `~/.config/omarchy/hooks/theme-set` (calling `POST /theme/reload`) is M4 work ([#35](https://github.com/kuangche-james/uncharted-xo/issues/35)). The engine runs with 28 do-nothing stand-ins and has an offline CI test; its three rules (no `OMARCHY_THEME_HEADLESS` or `OMARCHY_THEME_OFFLINE`, `OMARCHY_THEME_WAIT=1` for non-terminal callers, the exact hook path) are in `omarchy/README.md` ([#45](https://github.com/kuangche-james/uncharted-xo/issues/45)). It also loads `vkms` at boot, enables `seatd` and puts `arch` in the `seat` and `video` groups, so Hyprland has a display on a VM with no GPU ([#65](https://github.com/kuangche-james/uncharted-xo/issues/65)); writes the shared env file (`TAIPEI_PULSE_DATA_DIR`), the sshd ClientAlive drop-in and the 60-minute idle `poweroff` timer, turns on linger, and runs four `arch` user services with `Restart=on-failure`: the Writer, `hyprland-headless`, `wayvnc` (`127.0.0.1:5900`) and `workbench` (`marimo run` on `127.0.0.1:2718`). Hyprland's border colors are fixed in `omarchy/config/hypr/hyprland.lua` (Hyprland 0.55+ Lua config). Reruns always restart the Writer and Workbench and restart Hyprland or `wayvnc` only when theirs changed (or a failed run left the restart pending), after a warning; a rerun that adds `arch` to `seat` and `video` restarts `arch`'s whole user manager once instead, also after a warning, since a running manager keeps its old groups; after a kernel upgrade, first boot reboots once. It ends with `OMARCHY-LITE READY <commit>` or `FAILED <step>` on the serial console. Tests: offline bats against a throwaway root, and a CI job that runs it twice in an `archlinux:latest` container (second run changes nothing, `systemd-analyze verify`, `Hyprland --verify-config`, no missing or AUR-only packages).
  5. Run exactly **one writer process per data directory**: the Writer, `python -m analytics.poller --serve` (port 8787 on `127.0.0.1`), runs as one systemd user unit with the poller and the HUD HTTP API on one `PulseEngine`, and alone writes `data/` ([#15](https://github.com/kuangche-james/uncharted-xo/issues/15)). Its locks and in-memory Surface State are per process, so any other writer on the same directory is refused by `data/.writer.lock`. The Workbench opens `PulseEngine` read-only. Every process finds `data/` through `TAIPEI_PULSE_DATA_DIR`. See [Processes and files](architecture/analytics-design.md#7-processes-and-files).
  6. Before #16 and #15, tidy `analytics/` ([#18](https://github.com/kuangche-james/uncharted-xo/issues/18)): one `LAYER_TABLE` in `transforms`, exposed to the Workbench through `WorkbenchView.layer_display` and `map_bounds`; one Pulse reader and one default Surface State and clock in the engine; shared test data and theme isolation in `tests/conftest.py`. No behaviour changes except one: the legacy `~/.config/omarchy` theme path is no longer read (fresh Omarchy installs only; Omarchy's upgrade migrates it).
  7. After #18, fix the four bugs the M1 review replay found ([#25](https://github.com/kuangche-james/uncharted-xo/issues/25)): a map brush over no entities selects nothing (no brush still selects everything); a Parking Lot missing a car count is dropped instead of the whole live Parking Layer; the Workbench header says the brush filters the bar chart and table (the trend follows the District); and capture `polars_ms` counts Layer parsing but not fetching. Follow-up [#53](https://github.com/kuangche-james/uncharted-xo/issues/53): when a live Parking payload yields no usable rows, the engine calls `LayerSource.reject`, so the next capture refetches the TCMSV metadata instead of reusing the one-hour cache.
  8. `omarchy/gate-report.sh` ([#48](https://github.com/kuangche-james/uncharted-xo/issues/48), decided in [#39](https://github.com/kuangche-james/uncharted-xo/issues/39)): the owner runs it on the VM as `arch` and pastes its Markdown into the M2 bring-up issue. It runs every check (no fail-fast), prints a PASS/FAIL line per check plus raw output, and exits 1 on any gate FAIL. **Gate:** Lavapipe in `vulkaninfo --summary`; `Virtual-1` in `hyprctl monitors`, `wayvnc` on `127.0.0.1:5900` only, and both units active; live YouBike both from a scratch-folder capture and from the Writer's latest `Pulse Snapshot` journal line (under 2 minutes old); `hud_readout` and `workbench_view` under 100 ms on a synthetic 24h (the latest live snapshot plus 1,439 copies at 60 s) and on the real window so far, through `python -m analytics.gate`. **Bring-up (record only):** four user services active, `theme.name` is `tokyo-night` and `GET /theme` is not the fallback, `df` size about 30 GB with free space recorded for M3, a `zh-tw` font, and the last setup line `READY`. It never writes `data/`. Offline tests: `omarchy/test/gate-report.bats` (fake system commands), `analytics/tests/test_gate.py`.
  9. `infra/gcp/vnc.sh [--workbench]` (owner-run wizard, [#47](https://github.com/kuangche-james/uncharted-xo/issues/47)): refuses unless `omarchy-exact-poc` is `RUNNING` (pointing to `up.sh`), prints the VNC address, then holds the IAP tunnel `-N -o ExitOnForwardFailure=yes -L 127.0.0.1:5900:127.0.0.1:5900` (plus `-L 127.0.0.1:2718:127.0.0.1:2718` with `--workbench`; local ends bound to loopback) in the foreground until Ctrl-C. If IAP answers `4033 'not authorized'`, it offers to grant the signed-in account `roles/iap.tunnelResourceAccessor` on the project and retries once after Enter ([#33](https://github.com/kuangche-james/uncharted-xo/issues/33)); the bring-up never hit this, so the `4033` match is still unverified. Offline tests: `infra/gcp/test/vnc.bats`.
  10. `infra/gcp/cloudshell-vnc.sh [--workbench]` (owner-run, for the M2 bring-up ([#49](https://github.com/kuangche-james/uncharted-xo/issues/49)) from Cloud Shell, which has no VNC client): serves a noVNC viewer through websockify on Cloud Shell's `127.0.0.1:6080` for Web Preview (noVNC from npm and websockify from PyPI, SHA256-pinned in `infra/gcp/novnc.pin`), then runs `vnc.sh`'s tunnel. At the bring-up, Web Preview reached the loopback websockify and its WebSocket and showed the desktop; the Workbench opened directly through Web Preview port 2718 loads its page but Marimo shows `kernel not found` (not pursued: the M2 check is Chromium inside the VM desktop). Offline tests: `infra/gcp/test/cloudshell-vnc.bats` (real `vnc.sh`, fake `gcloud`, `curl` and websockify).
  11. Keep Pulse readouts under 100 ms at live scale ([#16](https://github.com/kuangche-james/uncharted-xo/issues/16)): readouts push filters and columns down to `taipei_pulse.parquet` through one open file, so they never mix two published versions, and `analytics/src/analytics/scale.py` builds the scratch live-scale folder for the offline test and the gate report. Details in [analytics-design.md](architecture/analytics-design.md). Offline tests: `analytics/tests/test_performance.py`, `test_scale.py`.
- **Verification Gate (M2):**
  - `VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json vulkaninfo --summary` reports Lavapipe: **met** (`llvmpipe (LLVM 23.1.5, 256 bits)`, [gate report at `55a081d`, 2026-12-12](https://github.com/kuangche-james/uncharted-xo/issues/49#issuecomment-7648676199)).
  - Hyprland on `vkms` through `seatd` ([#65](https://github.com/kuangche-james/uncharted-xo/issues/65)) launches `Virtual-1` and streams over `wayvnc 127.0.0.1 5900` via `--tunnel-through-iap`: **met** (`Virtual-1` in `hyprctl monitors`, `wayvnc` on `127.0.0.1:5900` only, both units active, and the desktop seen through the IAP tunnel with `cloudshell-vnc.sh`, [bring-up](https://github.com/kuangche-james/uncharted-xo/issues/49#issuecomment-7648676199)). The first run at `b20c861` failed because Hyprland had no DRM device ([#65](https://github.com/kuangche-james/uncharted-xo/issues/65), fixed in PR 66).
  - Running `stop.sh` drops compute and ephemeral IP charges to `$0.00/hr`: **met in part** (`TERMINATED`, no external IP, no reserved static addresses, [proof](https://github.com/kuangche-james/uncharted-xo/issues/49#issuecomment-7648727054)). The next-day billing report check **moves to [#68](https://github.com/kuangche-james/uncharted-xo/issues/68)** ([owner decision, 2026-12-12](https://github.com/kuangche-james/uncharted-xo/issues/49#issuecomment-7651453974)).
  - On the VM, `PulseEngine.open()` captures a live YouBike Pulse Snapshot with zero API keys (`report.origins["YouBike"] == "live"`), closing the live-feed check deferred from M1: **met** (the scratch-folder capture had YouBike, Parking and AirBox all `live`, and the Writer's latest Pulse Snapshot was 7 s old with all three `live`, [gate report](https://github.com/kuangche-james/uncharted-xo/issues/49#issuecomment-7648676199)).
  - On the VM against live data, the HUD readout and Workbench view each complete in `< 100 ms` over a full 24h window ([#16](https://github.com/kuangche-james/uncharted-xo/issues/16)), closing the live-scale query check deferred from M1: **met** (best of 5: HUD 48.0 ms and Workbench 46.4 ms over a synthetic 24h history of 1,440 Pulse Snapshots at live station counts; HUD 20.6 ms and Workbench 18.5 ms over the real window of 119 Pulse Snapshots, [gate report](https://github.com/kuangche-james/uncharted-xo/issues/49#issuecomment-7648676199)).
  - Bring-up checks (record only, [results](https://github.com/kuangche-james/uncharted-xo/issues/49#issuecomment-7648676199)): the image built in about 7 minutes with labels matching the pin; first boot ended `OMARCHY-LITE READY` and rebooted once into the new kernel; IAP SSH works; the root disk is 30 GB with 25 GB free, right at the threshold where M3 grows it before `exact setup`; theme `tokyo-night`, not the fallback; a Traditional Chinese font is installed. Chromium showed the Workbench in the VNC desktop with only `--ozone-platform=wayland`. The hour-long IAP idle check was **skipped** ([owner decision, 2026-12-12](https://github.com/kuangche-james/uncharted-xo/issues/49#issuecomment-7648789056)), and the first-invoice disk check **moves to [#68](https://github.com/kuangche-james/uncharted-xo/issues/68)** ([owner decision, 2026-12-12](https://github.com/kuangche-james/uncharted-xo/issues/49#issuecomment-7651453974)).

---

### Milestone 3: `expo/exact` Linux Host & 3-Zone Native Taipei HUD
- **Estimated GCP Spend:** `~$0.75`
- **Goal:** Build `expo/exact` on the Omarchy-Lite VM, validate `host/linux` under Hyprland + Lavapipe, and implement the 3-zone native Wayland `exact-app/` HUD.
- **Skills (`mattpocock-skills`):** `prototype` (throwaway spikes: Exact at the pin on Arch + Hyprland + Lavapipe, [#77](https://github.com/kuangche-james/uncharted-xo/issues/77); the HUD layout, [#80](https://github.com/kuangche-james/uncharted-xo/issues/80)), `diagnosing-bugs` (`wgpu`/painter/tiling issues, and any Exact pin bump), `code-review` (M3 gate).
- **Planned in** the [M3 map](https://github.com/kuangche-james/uncharted-xo/issues/73); build issues [#85](https://github.com/kuangche-james/uncharted-xo/issues/85)–[#95](https://github.com/kuangche-james/uncharted-xo/issues/95).
- **Deliverables:**
  1. Pin `expo/exact` in `exact-app/exact.pin` (`e525fdb`, held through M4; a bump only for a blocker fixed upstream, through its own `diagnosing-bugs` issue; [#76](https://github.com/kuangche-james/uncharted-xo/issues/76), [#83](https://github.com/kuangche-james/uncharted-xo/issues/83)). `omarchy/setup.sh` gets an `exact` step, run as `arch` ([#81](https://github.com/kuangche-james/uncharted-xo/issues/81), built in [#90](https://github.com/kuangche-james/uncharted-xo/issues/90) as `omarchy/exact-build.sh`, run last, once the desktop is up; its build tools `base-devel clang lld git` are in `omarchy/packages`, installed by `setup.sh`'s first step): it checks Exact out at the pin in `~arch/exact` (moving an existing checkout there, refusing local edits), runs `bun scripts/exact.mjs setup` with `~/.cargo/bin` on `PATH` (also in `omarchy/config/profile.sh`), builds `exact-app` (production binary copied to `~/.local/lib/exact-app/exact-app` with its `.desktop` file, whose `Exec=` is rewritten to the copy; dev build left in `exact-app/target/host-dev/`), installs the user unit `exact-app.service` (not enabled; `EXACT_PAINTER=cpu`, `NODEVICE_SELECT=1`, `Restart=no`; a rerun restarts it only if it was running), then prints the free space and fails the step if less than 5 GiB is left. A failed `exact` step doesn't stop the run: the checkout check and first boot's kernel reboot still happen, and the run ends `OMARCHY-LITE FAILED exact` (owner's choice on PR 98). Container mode (CI) installs the packages and the unit but builds nothing; offline tests: `omarchy/test/exact-build.bats` and `setup.bats`. So that a long first boot is never powered off mid-build, `omarchy-idle-check` counts a held `/run/omarchy-setup.lock` as activity and starts the 60 minutes when `setup.sh` ends ([#89](https://github.com/kuangche-james/uncharted-xo/issues/89); test: `omarchy/test/idle-check.bats`). `bun scripts/exact.mjs setup --check --platform linux` passes.
  2. Smoke-test `exact-app` itself with `exact-app/app.test.contract` ([#82](https://github.com/kuangche-james/uncharted-xo/issues/82)): the three zones present by `testId`, a District chip tap that changes the Surface State on the live Writer, and one `screenshot` per Layer, run by `bun exact.mjs test linux`, plus the "Writer unreachable" line against a refused `/kpi` (`fail fetch`) and one test per Zone 2 state against a made-up `/kpi` (`answer fetch`, [#88](https://github.com/kuangche-james/uncharted-xo/issues/88)). `exact-app/scripts/check.sh` runs it in the sandbox (inside the Arch root that `exact-app/scripts/sandbox-root.sh` makes) and in the `exact-app` CI check ([#84](https://github.com/kuangche-james/uncharted-xo/issues/84), built in [#91](https://github.com/kuangche-james/uncharted-xo/issues/91): `.github/workflows/exact-app-ci.yml`, `archlinux:latest` on `ubuntu-latest`, not required, cached toolchains and `target/`, the three screenshots uploaded as a workflow artifact, plus a Monday cron for Arch drift); `exact-app/test/` holds offline bats tests of `check.sh` itself ([#87](https://github.com/kuangche-james/uncharted-xo/issues/87)). Inside live Hyprland, `omarchy/bin/hud-window-check` ([#92](https://github.com/kuangche-james/uncharted-xo/issues/92); `omarchy/gate-report.sh`'s M3 section, [#93](https://github.com/kuangche-james/uncharted-xo/issues/93), calls it) finds the Hyprland session itself, starts clean (stops `exact-app` and any leftover vello unit, re-tiles what floats) and runs both painters on the production binary, `tiny-skia` through `exact-app.service` (on the unit's fixed `WAYLAND_DISPLAY=wayland-1`, Hyprland's first socket) and `vello` in the transient unit `hud-window-check-vello` with `EXACT_PAINTER=gpu NODEVICE_SELECT=1` on the socket it found: tile, float, a 20-step resize burst 0.2 s apart and re-tile through Hyprland 0.57's Lua `hyprctl dispatch` (for example `hl.dsp.window.float({ action = "toggle", window = "address:…" })`). Each painter passes when the float, the last resize and the re-tile show in `hyprctl clients -j`, the unit is still active, the window is still mapped to its PID and the unit's journal has no `panic`; time to window, CPU and RSS are `RECORD` lines only, and `grim` shots go to `~/gate-shots/`. On the tiny-skia window, Tab then Space through `hl.dsp.send_shortcut` must move `GET /kpi`'s Layer to Parking, retried with `wtype` when it changes nothing; the line names the path that worked, FAILs only if both fail, and `POST /filter` puts the Surface State back. `jq`, `grim` and `wtype` are in `omarchy/packages`. Offline tests: `omarchy/test/hud-window-check.bats` (fake `hyprctl`, `systemctl`, `systemd-run`, `journalctl`, `curl`, `wtype`, `grim`, `ps` and `sleep`).
  3. Build `exact-app/` on **Contract declared sources** ([ADR-0005](adr/0005-declared-source-seam-with-rust-fallback.md), [#79](https://github.com/kuangche-james/uncharted-xo/issues/79)): `source kpi()`, `source theme(version: number)` keyed on `theme_version`, POST `setFilter` sent with `refreshes k`, and an `every(5000, tick)` poll of `/kpi`. No `app.ts`, no `grants` line, and an empty Rust data crate; a Rust data crate is the fallback, and Hermes comes back only for what sources can't do. Layout B, the control rail ([#80](https://github.com/kuangche-james/uncharted-xo/issues/80)):
     - **Zone 3 (left rail):** the 3 Layers (`YouBike` / `Parking` / `AirBox`), All Taipei plus the 12 Districts (`大安區`, `信義區`, `中山區`, `內湖區`, `松山區`, `中正區`, etc.), and Refresh at its foot. A Degraded Layer (`/kpi` `degraded_layers`) carries an alert-coloured tag with its real origin (last good, fixture or empty; "unknown" for `null`; [#88](https://github.com/kuangche-james/uncharted-xo/issues/88)) from [#17](https://github.com/kuangche-james/uncharted-xo/issues/17)'s `/kpi` `layer_origins`; the origin is `null` only for a snapshot stored before #17, until the Writer's next capture.
     - **Title:** the Surface State (for example "Parking · 中正區") and the capture time.
     - **Zone 1 (KPIs):** a 2 × 2 grid: citywide bikes, open parking, Taipei avg PM2.5, and °C with the `polars_ms` latency badge.
     - **Zone 2 (Visual panel):** the 24h trend as an inline SVG `polyline` through the live Pulse Snapshots of the active Layer that have a reading for the selected District, or citywide for All Taipei (plus any opt-in `--backfill-demo` point, [#13](https://github.com/kuangche-james/uncharted-xo/issues/13)), with a min–max label, then the top 8 Districts as Contract bar rows (District, bar, value; the first `palette.alert`, the rest `palette.accent`; AirBox bars fill at 35 µg/m³; ties broken by District name, [#86](https://github.com/kuangche-james/uncharted-xo/issues/86)). Built in [#88](https://github.com/kuangche-james/uncharted-xo/issues/88). Thin data is said in the HUD: "Trend after 3 live snapshots (n/3)" from [#13](https://github.com/kuangche-james/uncharted-xo/issues/13)'s live-snapshot count (or, once n reaches 3 with no trend, "Fewer than 3 {Layer} readings in {District} yet"), "flat at X", and a "Writer unreachable" line.
     - Palette tokens fetched from `/theme` (backed by `~/.local/state/omarchy/current/theme/colors.toml`, parsed only by `theme.py`).
  4. `omarchy/gate-report.sh` gains its M3 section ([#93](https://github.com/kuangche-james/uncharted-xo/issues/93), decided in [#82](https://github.com/kuangche-james/uncharted-xo/issues/82) Q1–Q4, Q6 and Q8), run by the owner on the VM as `arch` in the foreground over IAP SSH while watching noVNC. M3 gate lines: `setup --check --platform linux`, `bun exact.mjs test linux` against the running Writer (from YouBike and All Taipei, then the saved Surface State put back), one painter line per painter from a headless `EXACT_SMOKE=1` run of the dev build (`WAYLAND_DISPLAY` unset, `NODEVICE_SELECT=1`; it must name the painter asked for and boot with `error none`), every monitor at scale 1.0 in `hyprctl -j monitors`, and `hud-window-check`'s lines copied in. Record-only: `hud-window-check`'s time to window, CPU and RSS per painter, `~/exact` at the pin, and at least 5 GiB free for the next build. An `OWNER` line, "crisp in noVNC", is ticked in the M3 bring-up issue. M2's checks stay as regression lines below the M3 ones. It prints one Markdown block, writes the same to `~/gate.md`, runs every check without stopping, exits 1 on any gate FAIL and never writes `data/` itself (the smoke test and the keyboard check change the Surface State through the Writer, which saves it, and put it back). Offline tests: `omarchy/test/gate-report.bats`.
- **Verification Gate (M3):** the bring-up was [#94](https://github.com/kuangche-james/uncharted-xo/issues/94); every M3 gate line and every M2 regression line passed (**Gate: PASS**, [gate report at `b26befb`, 2026-12-16](https://github.com/kuangche-james/uncharted-xo/issues/94#issuecomment-7764913319)), so nothing was deferred.
  - `bun scripts/exact.mjs setup --check --platform linux` (in the Exact checkout) and `bun exact.mjs test linux` (exact-app's smoke test) pass: **met** (`SDK tools ready`; the smoke test 12 passed, 0 failed, against the VM's running Writer, and the Surface State was put back afterwards, [gate report](https://github.com/kuangche-james/uncharted-xo/issues/94#issuecomment-7764913319)).
  - `exact-app` renders natively in Hyprland with crisp visuals (Contract bars and SVG line) and, with both painters, survives rapid tiling/floating resizes without `wgpu` surface panics: **met** (`Virtual-1` at scale 1; headless `EXACT_SMOKE=1` runs named `painter: cpu` and `painter: gpu — llvmpipe (LLVM 23.1.5, 256 bits) (Vulkan)`, both booting with `error none`; in the Hyprland window, tiny-skia and vello each took the float, ended the 20-step burst at 500x400, re-tiled, kept their unit active and their window mapped to its PID, with no `panic` in the journal; Tab then Space moved the Layer to Parking through `hl.dsp.send_shortcut`, so `wtype` wasn't needed, [gate report](https://github.com/kuangche-james/uncharted-xo/issues/94#issuecomment-7764913319)). The owner ticked "crisp in noVNC" for both painters in #94.
  - M2 regression: **met** (all ten gate lines passed; best of 5: HUD 69.3 ms and Workbench 74.6 ms over a synthetic 24h of 1,440 Pulse Snapshots, HUD 32.1 ms and Workbench 32.6 ms over the real window of 32 Pulse Snapshots; the Writer's latest Pulse Snapshot was 55 s old with YouBike, Parking and AirBox all `live`, [gate report](https://github.com/kuangche-james/uncharted-xo/issues/94#issuecomment-7764913319)).
  - Bring-up checks (record only): `setup.sh` ended `OMARCHY-LITE READY b26befb` with 14.5 GiB free in `/home/arch` after the `exact` step, and the build printed the binary then the `.desktop` file as its last two lines, as `exact-build.sh` expects ([setup](https://github.com/kuangche-james/uncharted-xo/issues/94#issuecomment-7764912955)); `~/exact` was at the pin `e525fdb`; the M2 bring-up lines all passed (M2's four user services active, `tokyo-night` not the fallback, `df` size 30G with 15G free, a Traditional Chinese font, last setup line `READY`). `stop.sh` then showed `TERMINATED`, no external IP and no reserved static addresses ([proof](https://github.com/kuangche-james/uncharted-xo/issues/94#issuecomment-7764942912)).
  - Painter numbers for M4's `poc-report.md` (record only, from `hud-window-check`, [gate report](https://github.com/kuangche-james/uncharted-xo/issues/94#issuecomment-7764913319)): tiny-skia 1101 ms to window, 2.5% CPU, 87,496 kB RSS; vello 721 ms to window, 24.9% CPU, 385,808 kB RSS. **vello's 721 ms is most likely a warm start, not vello being faster than tiny-skia.** Earlier in the same report a headless vello run (of the dev build, not the production copy the window check runs) took 9,475 ms to boot, with `shaders 151.2 ms (pipeline cache)`, so the window run probably found caches it had warmed; which cache made the difference was not measured. The spike's 10.2 s is the comparison to use instead, though it didn't record its cache state either. The VM spike ([#78](https://github.com/kuangche-james/uncharted-xo/issues/78#issuecomment-7673125341), the spike's own app, not `exact-app`) measured tiny-skia 425 ms, 1.5% CPU, 78,184 kB RSS against vello 10,237 ms, 36.9% CPU, 453,868 kB RSS. Both runs agree on the running cost: vello used 10× (here) to 25× (spike) tiny-skia's CPU and 4–6× its memory, so tiny-skia stays the default.

---

### Milestone 4: Integrated Dual-Surface Console, Live Theme Sync & Teardown
- **Estimated GCP Spend:** `~$0.50`
- **Goal:** Wire `expo/exact`, Polars, Marimo, and live Omarchy theme switching into one Hyprland split-screen workflow, verify end-to-end with Exact's driver, and tear down GCP resources cleanly.
- **Skills (`mattpocock-skills`):** `code-review` (final Standards + Spec gate before teardown).
- **Deliverables:**
  1. Add Hyprland 50/50 split launch script (`exact-app` left tile + `marimo run` in Chromium `--app` mode right tile, plus `--tunnel-through-iap` `:2718` local browser mirror) and `.desktop` launcher.
  2. Wire `~/.config/omarchy/hooks/theme-set` → `POST http://127.0.0.1:8787/theme/reload` so `omarchy-theme-set <theme>` updates `/theme` for `exact-app` and bumps `surface_state.json` for live Marimo Altair re-theming without restarting either app.
  3. Extend M3's `exact-app/app.test.contract` and run Exact's 10-operation driver (`tree`, `tap`, `state`, `screenshot`, `perf`) proving that tapping a District in `expo/exact` updates `127.0.0.1:8787` → `data/surface_state.json` → Marimo via `mo.watch.file()`.
  4. Capture VNC/Exact screenshots and record cold-start latency, RSS memory, Polars query timing, and `vello` vs. `tiny-skia` findings in `docs/poc-report.md` (M3's painter numbers, and why vello's time to window there was likely warm, are under the M3 Verification Gate; M4 measures cold start itself).
  5. Run `infra/gcp/teardown.sh` to delete the VM, 30 GB disk, `arch-base-xo` image, firewall rule, and schedule once readouts are committed.
- **Verification Gate (M4):**
  - End-to-end automated test + visual screenshots committed to `uncharted-xo`.
  - Total PoC GCP spend stays under the **NTD 100** alert threshold, with ongoing GCP billing returned to `$0.00/mo` after teardown.

---

## 4. Cross-Cutting Risks & Mitigations

| Risk | Impact | Mitigation |
| :--- | :--- | :--- |
| **`expo/exact` pre-1.0 churn** | Breaking CLI flags or Contract syntax | Hold the SHA in `exact-app/exact.pin`; bump only for a blocker fixed upstream, through its own `diagnosing-bugs` issue; avoid unpinned `exact.mjs update` |
| **Declared sources hit a snag** | A declared source fails at the pin, or a Writer call needs what sources lack (streams, retries, an `env`-driven origin) | A failing call moves to a Rust data crate calling `127.0.0.1:8787`; a call that needs what sources lack moves to Hermes (`app.ts`) (ADR-0005) |
| **`vello` glitches under Lavapipe** | Segfault in Mesa's device-select layer, render artifacts or high VNC CPU load | `tiny-skia` (`EXACT_PAINTER=cpu`) is the default painter; any `vello` run sets `NODEVICE_SELECT=1`; disable Hyprland blur/shadows/animations |
| **Agent sandbox network limits** | Unit tests fail trying to reach live Taipei URLs | Commit `analytics/uv.lock` + real offline `analytics/fixtures/` on `main`; test strictly offline |
| **Taipei endpoint flakiness or `-9` / TWD97 drift** | Broken poller, skewed counts, or off-map pins | Isolate each feed with last-good/fixture fallback; filter `-9` sentinels; validate WGS84 inside `24.95–25.22°N, 121.45–121.67°E` |
| **Spot preemption or forgotten VM** | Interrupted Cargo build or idle charges | `--instance-termination-action=STOP` preserves disk cache; enforce nightly schedule + 60-min idle `poweroff` + `NTD 100` billing alert + `teardown.sh` |
