# exact-app: the Taipei Pulse HUD

The native HUD, built with [`expo/exact`](https://github.com/expo/exact) at the commit in [`exact.pin`](exact.pin). It reads and writes the Writer on `127.0.0.1:8787` through Contract declared sources only ([ADR-0005](../docs/adr/0005-declared-source-seam-with-rust-fallback.md)), in layout B from [#80](https://github.com/kuangche-james/uncharted-xo/issues/80): a left control rail, the Surface State title, a 2 × 2 KPI grid, and Zone 2 ([#88](https://github.com/kuangche-james/uncharted-xo/issues/88)).

Zone 2 is the 24h trend, an SVG `polyline` through every `sparkline` point with a min–max label, then the top 8 Districts as rows of District, bar and value. The first bar is `palette.alert` and the rest `palette.accent`, on a `palette.muted` track. YouBike's Rebalancing Urgency and Parking Saturation are 0 to 1 and fill the bar at 1. **AirBox bars fill at 35 µg/m³ and stop there** (the scale from #80's prototype). A District with no reading for the Layer shows "–" and an empty bar. Thin data is said, each with a `testId`: under 3 points, "Trend after 3 live snapshots (*n*/3)" (`trend-warming`, *n* is `/kpi`'s `live_snapshot_count`, counted across the city), and once *n* reaches 3 with still no trend, as for a District with under 3 readings, "Fewer than 3 AirBox readings in 大安區 yet" (`trend-no-readings`); a flat series (its minimum and maximum read the same) is drawn along the middle and labelled "flat at X" (`trend-flat`).

Each Degraded Layer gets an alert-coloured tag in the rail (`origin-<Layer>`). The HUD and Workbench share `layer_tags` from the newest snapshot. A live Feed more than one hour old shows “old 2026-10-19” for a Parking reading from that date, for example. Missing or unreadable times show “time unknown”. Fallback and empty tags remain “last good”, “fixture”, “empty” or “unknown” for an unrecorded origin. Fixture runs ignore age.

| File | What it is |
| --- | --- |
| `exact.pin` | `EXACT_REPO`, `EXACT_SHA` and the date it was checked. Bump it only as `AGENTS.md` § Exact pin & seam says. |
| `app.contract` | The HUD: three declared sources (`kpi`, `theme` keyed on `theme_version`, POST `setFilter`), a 5 s poll of `/kpi`, the rail with its origin tags, the title, Zone 1 and Zone 2. Every zone and control has a `testId`; colours come only from `/theme`. |
| `app.test.contract` | Run by `bun exact.mjs test linux` against a live Writer. The smoke test: the three zones present, a District tap changes the Surface State, one screenshot per Layer (`hud.png` for YouBike, `hud-Parking.png`, `hud-AirBox.png`; git-ignored), the "Writer unreachable" line, and a Layer switch under loose `perf` ceilings (`query k <= 2`, `built "zone2" <= 20`, `evaluated "zone2" <= 150`) with `expect no failures` ([#123](https://github.com/kuangche-james/uncharted-xo/issues/123) Q4). Then one test per Zone 2 state, each fed a made-up `/kpi` with `answer fetch`: the trend and its range, a flat trend, warming up, the top 8 and the AirBox scale, and the rail tags. |
| `app.json`, `data/` | The manifest (Linux host only) and the empty Rust data crate the Linux build needs. |
| `exact.mjs`, `package.json`, `.gitignore` | Written by `exact new` at the pin. `exact.mjs` finds the checkout through `EXACT` or `.exact/checkout`. |
| `scripts/check.sh` | The check that agents run and the `exact-app` CI job runs (below). |
| `scripts/sandbox-root.sh` | Makes an Arch root to run `check.sh` in, inside an agent's sandbox. |
| `test/` | Offline bats tests of `check.sh`'s own logic, with fake tools. |

M4's end-to-end driver test, `python -m analytics.e2e` ([`analytics-design.md`](../docs/architecture/analytics-design.md) § End-to-end driver test), drives this app through `bun exact.mjs agent linux --stdin --json` against the live Writer and Workbench on the VM. It is not part of `check.sh` or CI.

A build writes `target/`, `.exact/` (the shells workspace and the checkout link) and `rust-toolchain.toml`; all are git-ignored.

## The check

`scripts/check.sh` runs on Arch only and needs the network. In order, it:

1. installs the Arch packages Exact's Linux build needs (`pacman -Syu --needed`, so it runs as root);
2. checks Exact out at `exact.pin` in `$EXACT_DIR` (default `~/exact`) and fails if `HEAD` is anything else;
3. runs the lean setup (`rustup toolchain install`, `bun install --frozen-lockfile`, the Hermes installer, `cargo fetch --locked`), then `bun scripts/exact.mjs setup --check --platform linux`;
4. builds the app (`bun exact.mjs linux`, the dev build in `target/host-dev/`);
5. starts the real Writer on fixtures, with its venv and data in a temporary folder, refusing to start if something already answers on `:8787`, and waits up to `WRITER_TIMEOUT` seconds (default 120) for a Pulse Snapshot on `/kpi`, printing the Writer's log if none comes;
6. runs `bun exact.mjs test linux`, prints the Writer's log if it fails, then stops the Writer whatever happened.

In a container, as the `exact-app` CI job does with a job-level `container: archlinux:latest` ([`.github/workflows/exact-app-ci.yml`](../.github/workflows/exact-app-ci.yml), [#91](https://github.com/kuangche-james/uncharted-xo/issues/91)):

```sh
docker run --rm -v "$PWD:/src" -w /src archlinux:latest exact-app/scripts/check.sh
```

In an agent's sandbox, which has no Docker, make an Arch root first and run it there, as root:

```sh
sudo exact-app/scripts/sandbox-root.sh                            # once: the root, with this repo at /src
sudo exact-app/scripts/sandbox-root.sh exact-app/scripts/check.sh
```

`sandbox-root.sh` keeps the root (default `/opt/arch-exact/root.x86_64`) between runs, mounted, so Exact's checkout and toolchains are reused, and `target/` lives in this repo. The root holds bind mounts of `/dev` and of this repo: run `sudo exact-app/scripts/sandbox-root.sh --unmount` before deleting it. It trusts `SANDBOX_CA` (default `~/.ccr/ca-bundle.crt`) for a proxy that re-signs TLS. In the sandbox on 2026-12-14 (4 vCPU), a run with a fresh Exact checkout and no `target/` took 13 min 15 s, about 11 minutes of it the first build; with a warm `target/` a contract change rebuilds in about 40 s.

## The CI job

`exact-app` (not a required check) runs `AGENTS.md`'s Exact HUD Lint command and the offline tests below, then `check.sh` as root in `archlinux:latest`, and uploads `hud.png`, `hud-Parking.png` and `hud-AirBox.png` as the `hud-screenshot` workflow artifact (no reference compare). It runs on PRs and pushes to `main` that change `exact-app/**`, `analytics/**` or the workflow, on Mondays at 01:00 UTC (09:00 Taipei) to catch Arch drift, and by hand (`workflow_dispatch`); `timeout-minutes: 60`. It caches `~/.rustup`, `~/.cargo` and Exact's checkout `~/exact` (a fresh clone gives Exact's crates new mtimes, so Cargo would rebuild them) keyed on the pinned SHA, and `target/` (built with `CARGO_PROFILE_DEV_DEBUG=0`) keyed on the pinned SHA, `data/Cargo.toml` (the app's `Cargo.lock` is written by the build) and the ISO week. Cargo doesn't notice Arch's libraries change, so the Monday run builds `target/` from scratch against that week's Arch and the week's later runs reuse it; if that run fails, runs build cold until one on `main` passes. PRs read `main`'s caches, and the Monday run keeps the toolchain cache past GitHub's 7-day expiry. Measured on 2026-12-15 (ubuntu-latest, 4 vCPU): 87 GB free before a cold run and 78 GB after; `target/` 3.1 GB, `~/exact` 1.8 GB, `~/.rustup` 0.9 GB and `~/.cargo` 0.9 GB on disk, 2.0 GB of cache together; a cold job took 13 min, 8.5 of them the first build. A warm job (both caches hit, no change to the app) took 2.6 min, 45 s of it the build.

The headless test host draws Latin text with DejaVu Sans, which has no CJK glyphs, so District names show as boxes in CI's screenshots, where no CJK font is installed. On the VM they render, in the headless host as in the Hyprland window, because `noto-fonts-cjk` is there.

## Offline tests

```sh
exact-app/test/run.sh    # bats; fakes git, rustup, bun, cargo, uv, curl and pacman on PATH
```

They cover what a real run rarely hits: the checkout pinned to `exact.pin`, a Writer that never answers or has no Pulse Snapshot yet, a failing smoke test, and a port already taken, each leaving no Writer behind.
