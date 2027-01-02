# uncharted-xo — Agent Guide

**Taipei Urban Pulse** — dual-surface data console (`expo/exact` native Wayland HUD + Marimo/Polars workbench) running on headless Omarchy-Lite (Arch + Hyprland + Lavapipe) on a GCP Spot VM (`uncharted-xo`, `us-central1`).

## Context Pointers

- **Plan & milestones** (`docs/poc-plan.md`): Read before starting, scoping, or signing off any milestone.
- **PoC report & reference baseline** (`docs/poc-report.md`, evidence in `docs/evidence/m4/`): Read before comparing a change with M4's versions, timings, memory or costs, or planning M5 and later.
- **SDLC** (`docs/agents/sdlc.md`): Read before picking up an issue, opening or updating a PR, or closing a milestone. Edits outside `*.md` or `docs/reviews/**` run in a remote Linux/cloud session (docs-only edits, PR replies, and review records may run locally on Windows).
- **Cloud session check** (`tools/cloud/README.md`): Read in a fresh or repaired session, before an issue's baseline, or when a tool or skill is missing.
- **Agent reviews on PRs** (`tools/review-checks/README.md`): Read when a `Review:`, `Review assignment` or advisory `Review record` check needs explaining, or when changing `tools/review-checks/`, `claude.yml`, `review-checks.yml` or `review-checks-record.yml`.
- **Frozen M1–M5 evidence** (`docs/evidence/m6/inventory.md`, `tools/evidence/README.md` § Frozen M1–M5 evidence): Read before counting PRs or review findings of M1 to M5, or changing a file under `docs/reviews/m4/` or `docs/reviews/m5/`.
- **Diff-cover follow-up trial** (`tools/evidence/diff-cover-trial.md`): Read when a PR changes `analytics/src/analytics/*.py`, until 20 PRs are enrolled.
- **Domain glossary & ADRs** (`CONTEXT.md`, `docs/adr/`): Read before naming domain types, metrics, fields, or changing architecture.
- **Analytics module design** (`docs/architecture/analytics-design.md`): Read before implementing or reviewing any `analytics/` module or seam.
- **GCP cost & Arch VM** (`docs/research/gcp-runtime.md`): Read when working on `infra/gcp/` Spot VM sizing, IAP tunnels, or the monthly cost estimate.
- **GCP guardrails** (`docs/research/gcp-guardrails.md`): Read when working on `infra/gcp/` billing budgets, instance schedules, firewall rules, the idle `poweroff`, or what a stopped VM bills.
- **Arch image build** (`docs/research/arch-image-builder.md`): Read when working on `infra/gcp/build-image.sh`, the `arch-base-xo` image, cloud-init, or SSH keys on the VM.
- **Omarchy & headless Wayland** (`docs/research/omarchy-headless-wayland.md`): Read when working on the `omarchy/` display stack: Hyprland configs, Lavapipe, `vkms`, or `wayvnc`.
- **Omarchy theme engine** (`docs/research/omarchy-theme-engine-lite.md`): Read when working on `omarchy/` theming: `omarchy/vendor/`, `omarchy-theme-set`, `colors.toml`, or the `theme-set` hook.
- **Exact HUD** (`docs/adr/0005-declared-source-seam-with-rust-fallback.md`, then in `docs/research/`: `exact-data-seam.md` for `app.contract` sources, `exact-linux-setup.md` for the pin, setup and painters, `exact-spike.md` for what ran on our stack): Read when working on `exact-app/`, `exact.pin`, or Exact builds on the VM or in CI.
- **Polars, Marimo & Taipei feeds** (`docs/research/polars-marimo-taipei-viz.md`): Read when working on `analytics/`, Taipei JSON ingestion, Parquet schemas, or Altair charts.

## Fast checks

**Optional pre-push hook.** In a trusted clone, check for existing hooks before running `git config core.hooksPath tools/git-hooks` once. This replaces the hooks directory for all linked worktrees. `tools/cloud/check.sh workflow` reports whether it is active. The hook runs quick lints for affected folders and checks changes to frozen M4 and M5 records. It stops a push that would interrupt a running review. With the owner's approval, override only that guard with `ALLOW_STALE_REVIEW=1 git push`. Unavailable checks and local checks whose inputs differ from the pushed tree are reported as skipped. The hook runs no tests. Keep the full checks below and CI.

Run `python3 -B tools/fast-checks/run.py` from the repo root before opening a PR. It picks the suites below that your changes since `origin/main` can affect, runs them, and says why it skipped the others (`--list` shows the choice only). The `fast-checks` CI check runs the same command. A new suite, or a new dependency between folders, goes in its `SUITES` table. It points `GIT_DIR` and `GIT_INDEX_FILE` at a throwaway repository, and a suite that changes that one fails (`CODING_STANDARDS.md` § Tests never touch the caller's Git setup). It leaves out the Arch checks (`omarchy/test/container.sh`, `omarchy/test/systemd.sh`, `exact-app/scripts/check.sh`).

## Python (`analytics/`)

- **Setup:** `cd analytics && uv sync --locked`
- **Test (offline):** `cd analytics && uv run pytest` — tests read only committed `analytics/fixtures/` and `tmp_path`. The M6 report and rebuild tests also read the committed inputs and references in `docs/evidence/m6/`, `docs/reviews/m4/` and `docs/reviews/m5/`. Change only copies under `tmp_path`.
- **Lint:** `cd analytics && uv run ruff check .`

## Advisory PR analysis

For changes to `tools/pr-analysis/` or `.github/workflows/analytics-ci.yml`, run `tools/pr-analysis/test.sh` ([what it needs](tools/pr-analysis/README.md#local-verification-on-linux-x86-64)) and `actionlint .github/workflows/analytics-ci.yml` from the repo root.

## Review checks and evidence

For changes to `tools/review-checks/`, `tools/evidence/` or the review workflows, run these from the repo root (offline, with PyYAML): `python3 -B -m unittest discover -s tools/review-checks`, `python3 -B -m unittest discover -s tools/evidence` and `actionlint -ignore 'unexpected key "queue"' .github/workflows/claude.yml .github/workflows/review-checks*.yml` (actionlint 1.7.12 doesn't know GitHub's `queue` key).

## Shell (`infra/gcp/`, `omarchy/`)

- **Lint** (shellcheck 0.12, the version CI pins; locally, run each command below with `uvx --from shellcheck-py==0.12.0.1 shellcheck` in place of `shellcheck`): `shellcheck infra/gcp/*.sh infra/gcp/test/run.sh infra/gcp/test/*.bash infra/gcp/test/bin/gcloud infra/gcp/test/curl-bin/curl`, `shellcheck omarchy/setup.sh omarchy/exact-build.sh omarchy/gate-report.sh omarchy/capture-evidence.sh omarchy/bin/* omarchy/hooks/* omarchy/test/*.sh omarchy/test/*.bash` and `shellcheck -s sh omarchy/config/profile.sh` (never `omarchy/vendor/`, Omarchy's unchanged code)
- **Test (offline):** `infra/gcp/test/run.sh` (bats; needs `qemu-utils` and `python3-yaml`) — tests run against the fake `gcloud` in `infra/gcp/test/bin/` or the fake `curl` in `infra/gcp/test/curl-bin/`, never the network; how to use them: `infra/gcp/README.md`.
- **Test (offline):** `omarchy/test/run.sh` (bats; needs the Python Setup above) — runs the vendored theme engine in a throwaway `$HOME`, and `omarchy/setup.sh` against a throwaway root with fake system commands; rules, SHA bumps and the networked Arch container checks (`omarchy/test/container.sh`, and `omarchy/test/systemd.sh` on real systemd): `omarchy/README.md`.

- **Lint and Test, standards** (`omarchy/`, `infra/gcp/`, `exact-app/scripts/`, `tools/cloud/`): `tools/shell/shell-lint` (python3, no arguments) checks every covered script against `CODING_STANDARDS.md`; its own tests, and those of the `cleanup_on_exit` helper, are `tools/shell/test/run.sh` (bats), and its lint is `shellcheck tools/shell/cleanup.sh tools/shell/test/run.sh`.
- **Lint and Test, session check** (`tools/cloud/`): `shellcheck tools/cloud/check.sh tools/cloud/test/run.sh` and `tools/cloud/test/run.sh` (bats and git, offline).

## Exact HUD (`exact-app/`)

- **Check (networked, Arch only, as root):** `exact-app/scripts/check.sh` — Exact at `exact-app/exact.pin`, the lean setup, a build, then `bun exact.mjs test linux` (`exact-app/app.test.contract`) against the Writer on fixtures. In an agent's sandbox, run it inside the Arch root that `exact-app/scripts/sandbox-root.sh` makes: `sudo exact-app/scripts/sandbox-root.sh exact-app/scripts/check.sh` (`exact-app/README.md`). The `exact-app` CI check (`.github/workflows/exact-app-ci.yml`, not required) runs the Lint and Test commands below, then `check.sh` in `archlinux:latest`, and uploads one `hud*.png` screenshot per Layer (`exact-app/README.md` § The CI job).
- **Lint:** `shellcheck exact-app/scripts/*.sh exact-app/test/*.sh exact-app/test/*.bats`
- **Test (offline):** `exact-app/test/run.sh` (bats) — `check.sh`'s own logic against fake `git`, `rustup`, `bun`, `cargo`, `uv`, `curl` and `pacman`, never the network.

## Workflow (`mattpocock-skills`)

Invoke as `mattpocock-skills:<name>` when the plugin is installed, or read the vendored copy at `.agents/skills/<name>/SKILL.md`, the shared Agent Skills folder that Codex and Antigravity discover; Claude Code discovers only `.claude/skills/`, so it reads the file by path. Where a vendored skill says `GLOSSARY.md`, use `CONTEXT.md` (`docs/agents/domain.md`). `code-review` is the Standards + Spec review. The review/quality skills under `.agents/skills/` (`thermo-nuclear-review`, `security-and-hardening`, `ponytail-review`, `ponytail-audit`, `make-pr-easy-to-review`, `correct`) run only at the step `docs/agents/sdlc.md` names. A request like "review my PR" doesn't start `ponytail-review` in the session itself, and `make-pr-easy-to-review`'s History Cleanup never runs.

`blast-radius` is an optional check for a risky change: `docs/agents/sdlc.md` § Blast-radius check says when it is worth running and within which limits.

- **Stress-test** a milestone plan or design assumption → `grilling` (question form: `docs/agents/issue-tracker.md` § Wayfinding operations).
- **Domain terms or ADRs** (`CONTEXT.md`, `docs/adr/`) → `domain-modeling`.
- **Module boundaries & seams** (`analytics/`, `exact-app/`, `omarchy/`) → `codebase-design`.
- **Python analytics & theme logic** (`analytics/src/analytics/`) → red-green-refactor with `tdd`.
- **Human-only GCP/OS setup** (auth, billing alerts, image build, VNC connect) → generate interactive bash scripts with `wizard` (`gcloud` only).
- **Unproven rendering or host seam** (`expo/exact` Contract drawing under Lavapipe) → run a throwaway spike with `prototype`.
- **Self-review** a branch before its PR, the **PR description** pass after it opens, and milestone **sign-off** → the reviews and skills `docs/agents/sdlc.md` names in step 4, step 6 and § Milestone close.
- **Wayland, Lavapipe, `wgpu`, or pipeline failures** → isolate root cause with `diagnosing-bugs`.
- **New external technology questions** → record primary-source findings under `docs/research/` with `research`.
- **Editing** `AGENTS.md`, `docs/agents/`, or skills → `writing-for-agents`.

## Review guidelines

Codex, Claude (`.github/workflows/claude.yml`) and Antigravity (`tools/review-checks/README.md`) follow this section when they review a PR on GitHub; the step-4 self-reviews follow `docs/agents/sdlc.md` instead.

- **Skip** `docs/reviews/**`, `docs/evidence/**`, `.agents/skills/**`, `analytics/uv.lock`, `analytics/fixtures/**` and `omarchy/vendor/**`: the owner reviews those diffs.
- **Failure paths:** for each write, append, publish, rename or fsync in the diff, ask what a later reader concludes if that step fails, if the process dies right after it, or if two runs interleave.
- **Python (`analytics/`):** check it against `docs/architecture/analytics-design.md`. Flag a Pulse Snapshot column that doesn't match `PULSE_SCHEMA`, a third-party import outside `analytics/pyproject.toml`'s dependencies, and a test that touches the network, the real `data/` or `~/.config`. Flag a new write to `surface_state.json` or `taipei_pulse.parquet` that bypasses `PulseEngine`. Eager Parquet reads are fine in tests only.
- **Docs:** check every function, command, flag and gate check a doc names against the code.
- **Coding standards:** apply `CODING_STANDARDS.md` to shell scripts (failed probes, cancelled runs, deadlines), to any code that saves a result, measures time or reads a batch of records (power cuts, clocks, bad records), and to tests that run Git, and cite the rule by its heading.

## Project Invariants

- **GCP cost & access:** Provision x86_64 Spot VMs (`--instance-termination-action=STOP`; the one exception is `build-image.sh`'s throwaway builder: `DELETE`, `--max-run-duration=30m`, no service account, two 10 GB `pd-balanced` disks) in `us-central1` with `30 GB pd-standard` and ephemeral IPv4; enforce an NTD 100 (`100TWD`) billing alert; restrict SSH to `--tunnel-through-iap` (`35.235.240.0/20`, zero public port 22); bind `wayvnc` (`:5900`), Polars API (`:8787`), and Marimo (`:2718`) strictly to `127.0.0.1`; M4 acceptance uses only the remote Omarchy desktop (IAP + noVNC); stop the VM after every session and run `teardown.sh` only with the owner's explicit approval, after a clean restore is proven.
- **Omarchy-Lite cloud mode:** Target x86_64 Arch without LUKS (self-built `arch-base-xo`); run Hyprland on the `vkms` virtual display through `seatd` (`arch` in the `seat` and `video` groups; [#65](https://github.com/kuangche-james/uncharted-xo/issues/65)), rendered by Mesa in software, with Lavapipe (`vulkan-swrast`) for Vulkan; the HUD paints with `tiny-skia` (`EXACT_PAINTER=cpu`) by default, and any `vello` run sets `NODEVICE_SELECT=1`.
- **Exact pin & seam ([ADR-0005](docs/adr/0005-declared-source-seam-with-rust-fallback.md)):** Hold `expo/exact` at the SHA in `exact-app/exact.pin` (`e525fdb`) through M7. Bump it only for a blocker fixed upstream, through its own `diagnosing-bugs` issue that edits `exact.pin`, records the reason there, and passes `check.sh` and the `exact-app` CI check. Call the Writer on `127.0.0.1:8787` only through Contract declared sources, so the app has no `app.ts` and no `grants` line, and the Rust data crate the Linux build requires stays empty. A call that fails as a source moves into that crate; Hermes comes back only for what sources can't do (streams, retries, an `env`-driven origin). Draw Zone 2 in Contract: bar rows and an SVG `polyline` trend.
- **Polars, state sync & Taipei hygiene:** Query `data/taipei_pulse.parquet` (24h rolling retention) with `pl.scan_parquet()` + `collect(engine="streaming")`; publish Parquet snapshots and `data/surface_state.json` via atomic write-and-rename so `mo.watch.file()` fires cleanly; from M4, only the Writer appends `data/surface_log.jsonl`, the Surface Log, which is never trimmed ([ADR-0006](docs/adr/0006-acknowledgements-through-the-writer-into-one-surface-log.md)); compute immediate cross-district spatial z-scores on snapshot 1 (synthetic history only via `--backfill-demo`); isolate all 3 feeds with fixture fallback; filter `-9` parking sentinels and validate WGS84 bounds (`24.95–25.22°N, 121.45–121.67°E`).
- **Live theme sync:** Load `~/.local/state/omarchy/current/theme/colors.toml` (Tokyo Night fallback) in `analytics/src/analytics/theme.py`, serve `/theme`, and reload via `POST /theme/reload` from `~/.config/omarchy/hooks/theme-set`; run `omarchy-theme-set` in its normal mode and never set `OMARCHY_THEME_HEADLESS=1`, which skips that hook.
- **PR AI disclosure:** Include an `## AI Disclosure` section in every pull request description (following `.github/PULL_REQUEST_TEMPLATE.md`) naming the primary author, contributing AI agents and verification steps.

## Agent skills

### Issue tracker

Use GitHub Issues via `gh api` (REST) for engineering work. For implementation, before editing, on resume and before publishing, [verify your Linear claim](docs/agents/issue-tracker.md#claim-implementation-work). Follow the same guide for handoffs and release.

### Triage labels

Default five-role triage vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context layout (`CONTEXT.md` + `docs/adr/` at repo root). See `docs/agents/domain.md`.
