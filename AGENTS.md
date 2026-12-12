# uncharted-xo — Agent Guide

**Taipei Urban Pulse** — dual-surface data console (`expo/exact` native Wayland HUD + Marimo/Polars workbench) running on headless Omarchy-Lite (Arch + Hyprland + Lavapipe) on a GCP Spot VM (`uncharted-xo`, `us-central1`).

## Context Pointers

- **Plan & milestones** (`docs/poc-plan.md`): Read before starting, scoping, or signing off any milestone.
- **SDLC** (`docs/agents/sdlc.md`): Read before picking up an issue, opening or updating a PR, or closing a milestone.
- **Domain glossary & ADRs** (`CONTEXT.md`, `docs/adr/`): Read before naming domain types, metrics, fields, or changing architecture.
- **Analytics module design** (`docs/architecture/analytics-design.md`): Read before implementing or reviewing any `analytics/` module or seam.
- **GCP cost & Arch VM** (`docs/research/gcp-runtime.md`): Read when working on `infra/gcp/` Spot VM sizing, IAP tunnels, or the monthly cost estimate.
- **GCP guardrails** (`docs/research/gcp-guardrails.md`): Read when working on `infra/gcp/` billing budgets, instance schedules, firewall rules, the idle `poweroff`, or what a stopped VM bills.
- **Arch image build** (`docs/research/arch-image-builder.md`): Read when working on `infra/gcp/build-image.sh`, the `arch-base-xo` image, cloud-init, or SSH keys on the VM.
- **Omarchy & headless Wayland** (`docs/research/omarchy-headless-wayland.md`): Read when working on the `omarchy/` display stack: Hyprland configs, Lavapipe, `vkms`, or `wayvnc`.
- **Omarchy theme engine** (`docs/research/omarchy-theme-engine-lite.md`): Read when working on `omarchy/` theming: `omarchy/vendor/`, `omarchy-theme-set`, `colors.toml`, or the `theme-set` hook.
- **Exact runtime & Contract** (`docs/research/expo-exact-framework.md`): Read when working on `exact-app/`, `app.contract`, capability `grants`, or `host/linux` builds.
- **Polars, Marimo & Taipei feeds** (`docs/research/polars-marimo-taipei-viz.md`): Read when working on `analytics/`, Taipei JSON ingestion, Parquet schemas, or Altair charts.

## Python (`analytics/`)

- **Setup:** `cd analytics && uv sync --locked`
- **Test (offline):** `cd analytics && uv run pytest` — tests read only committed `analytics/fixtures/` and `tmp_path`.
- **Lint:** `cd analytics && uv run ruff check .`

## Shell (`infra/gcp/`, `omarchy/`)

- **Lint:** `shellcheck infra/gcp/*.sh`, `shellcheck omarchy/setup.sh omarchy/gate-report.sh omarchy/bin/* omarchy/test/*.sh omarchy/test/*.bash` and `shellcheck -s sh omarchy/config/profile.sh` (never `omarchy/vendor/`, Omarchy's unchanged code)
- **Test (offline):** `infra/gcp/test/run.sh` (bats; needs `qemu-utils` and `python3-yaml`) — tests run against the fake `gcloud` in `infra/gcp/test/bin/` or the fake `curl` in `infra/gcp/test/curl-bin/`, never the network; how to use them: `infra/gcp/README.md`.
- **Test (offline):** `omarchy/test/run.sh` (bats) — runs the vendored theme engine in a throwaway `$HOME`, and `omarchy/setup.sh` against a throwaway root with fake system commands; rules, SHA bumps and the networked Arch container check (`omarchy/test/container.sh`): `omarchy/README.md`.

## Workflow (`mattpocock-skills`)

Invoke as `mattpocock-skills:<name>`. `code-review` is the plugin's Standards + Spec review, distinct from the built-in `/code-review`.

- **Stress-test** a milestone plan or design assumption → `grilling` (question form: `docs/agents/issue-tracker.md` § Wayfinding operations).
- **Domain terms or ADRs** (`CONTEXT.md`, `docs/adr/`) → `domain-modeling`.
- **Module boundaries & seams** (`analytics/`, `exact-app/`, `omarchy/`) → `codebase-design`.
- **Python analytics & theme logic** (`analytics/src/analytics/`) → red-green-refactor with `tdd`.
- **Human-only GCP/OS setup** (auth, billing alerts, image build, VNC connect) → generate interactive bash scripts with `wizard` (`gcloud` only).
- **Unproven rendering or host seam** (`expo/exact` Canvas 2D under Lavapipe) → run a throwaway spike with `prototype`.
- **Self-review** a branch before its PR → `code-review`, plus the built-in `/code-review`, `code-review-and-quality` (Addy Osmani's) and the built-in `/security-review` (`docs/agents/sdlc.md` step 4). **Sign off** a milestone → `code-review`.
- **Wayland, Lavapipe, `wgpu`, or pipeline failures** → isolate root cause with `diagnosing-bugs`.
- **New external technology questions** → record primary-source findings under `docs/research/` with `research`.
- **Editing** `AGENTS.md`, `docs/agents/`, or skills → `writing-for-agents`.

## Project Invariants

- **GCP cost & access:** Provision x86_64 Spot VMs (`--instance-termination-action=STOP`; the one exception is `build-image.sh`'s throwaway builder: `DELETE`, `--max-run-duration=30m`, no service account, two 10 GB `pd-balanced` disks) in `us-central1` with `30 GB pd-standard` and ephemeral IPv4; enforce an NTD 100 (`100TWD`) billing alert; restrict SSH to `--tunnel-through-iap` (`35.235.240.0/20`, zero public port 22); bind `wayvnc` (`:5900`), Polars API (`:8787`), and Marimo (`:2718`) strictly to `127.0.0.1`; stop the VM after every session and run `teardown.sh` at M4 close.
- **Omarchy-Lite cloud mode:** Target x86_64 Arch without LUKS (self-built `arch-base-xo`); run Hyprland on the `vkms` virtual display through `seatd` (`arch` in the `seat` and `video` groups; [#65](https://github.com/kuangche-james/uncharted-xo/issues/65)), rendered by Mesa in software, with Lavapipe (`vulkan-swrast`) for Vulkan, using `tiny-skia` if `vello`/Lavapipe glitches.
- **Exact pinning, seam & grants:** Pin `expo/exact` to one verified Git SHA; start with `app.ts` + Hermes over `127.0.0.1:8787` (pivot to a Rust data crate if Arch Hermes blocks); declare every permission in `app.ts` `grants`.
- **Polars, state sync & Taipei hygiene:** Query `data/taipei_pulse.parquet` (24h rolling retention) with `pl.scan_parquet()` + `collect(engine="streaming")`; publish Parquet snapshots and `data/surface_state.json` via atomic write-and-rename so `mo.watch.file()` fires cleanly; compute immediate cross-district spatial z-scores on snapshot 1 (synthetic history only via `--backfill-demo`); isolate all 3 feeds with fixture fallback; filter `-9` parking sentinels and validate WGS84 bounds (`24.95–25.22°N, 121.45–121.67°E`).
- **Live theme sync:** Load `~/.local/state/omarchy/current/theme/colors.toml` (Tokyo Night fallback) in `analytics/src/analytics/theme.py`, serve `/theme`, and reload via `POST /theme/reload` from `~/.config/omarchy/hooks/theme-set`; run `omarchy-theme-set` in its normal mode and never set `OMARCHY_THEME_HEADLESS=1`, which skips that hook.
- **PR AI disclosure:** Include an `## AI Disclosure` section in every pull request description (following `.github/PULL_REQUEST_TEMPLATE.md`) naming contributing AI agents and verification steps.

## Agent skills

### Issue tracker

GitHub Issues for `kuangche-james/uncharted-xo` via the `gh` CLI, mirrored to Linear (project `uncharted-xo`). See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-role triage vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context layout (`CONTEXT.md` + `docs/adr/` at repo root). See `docs/agents/domain.md`.
