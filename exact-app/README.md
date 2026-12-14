# exact-app: the Taipei Pulse HUD

The native HUD, built with [`expo/exact`](https://github.com/expo/exact) at the commit in [`exact.pin`](exact.pin). It reads and writes the Writer on `127.0.0.1:8787` through Contract declared sources only ([ADR-0005](../docs/adr/0005-declared-source-seam-with-rust-fallback.md)), in layout B from [#80](https://github.com/kuangche-james/uncharted-xo/issues/80): a left control rail, the Surface State title, and a 2 × 2 KPI grid. Zone 2 (the trend and the top 8), the thin-data lines and the rail's Layer origin tags come in [#88](https://github.com/kuangche-james/uncharted-xo/issues/88).

| File | What it is |
| --- | --- |
| `exact.pin` | `EXACT_REPO`, `EXACT_SHA` and the date it was checked. Bump it only as `AGENTS.md` § Exact pin & seam says. |
| `app.contract` | The HUD: three declared sources (`kpi`, `theme` keyed on `theme_version`, POST `setFilter`), a 5 s poll of `/kpi`, the rail, the title and Zone 1. Every zone and control has a `testId`; colours come only from `/theme`. |
| `app.test.contract` | The smoke test, run by `bun exact.mjs test linux` against a live Writer: zones present, a District tap changes the Surface State, a screenshot (`hud.png`, git-ignored), and the "Writer unreachable" line. |
| `app.json`, `data/` | The manifest (Linux host only) and the empty Rust data crate the Linux build needs. |
| `exact.mjs`, `package.json`, `.gitignore` | Written by `exact new` at the pin. `exact.mjs` finds the checkout through `EXACT` or `.exact/checkout`. |
| `scripts/check.sh` | The check that agents run now and CI will run from #91 (below). |
| `scripts/sandbox-root.sh` | Makes an Arch root to run `check.sh` in, inside an agent's sandbox. |
| `test/` | Offline bats tests of `check.sh`'s own logic, with fake tools. |

A build writes `target/`, `.exact/` (the shells workspace and the checkout link) and `rust-toolchain.toml`; all are git-ignored.

## The check

`scripts/check.sh` runs on Arch only and needs the network. In order, it:

1. installs the Arch packages Exact's Linux build needs (`pacman -Syu --needed`, so it runs as root);
2. checks Exact out at `exact.pin` in `$EXACT_DIR` (default `~/exact`) and fails if `HEAD` is anything else;
3. runs the lean setup (`rustup toolchain install`, `bun install --frozen-lockfile`, the Hermes installer, `cargo fetch --locked`), then `bun scripts/exact.mjs setup --check --platform linux`;
4. builds the app (`bun exact.mjs linux`, the dev build in `target/host-dev/`);
5. starts the real Writer on fixtures, with its venv and data in a temporary folder, refusing to start if something already answers on `:8787`, and waits up to `WRITER_TIMEOUT` seconds (default 120) for a Pulse Snapshot on `/kpi`, printing the Writer's log if none comes;
6. runs `bun exact.mjs test linux`, prints the Writer's log if it fails, then stops the Writer whatever happened.

In a container (as the `exact-app` CI job will, once [#91](https://github.com/kuangche-james/uncharted-xo/issues/91) adds it):

```sh
docker run --rm -v "$PWD:/src" -w /src archlinux:latest exact-app/scripts/check.sh
```

In an agent's sandbox, which has no Docker, make an Arch root first and run it there, as root:

```sh
sudo exact-app/scripts/sandbox-root.sh                            # once: the root, with this repo at /src
sudo exact-app/scripts/sandbox-root.sh exact-app/scripts/check.sh
```

`sandbox-root.sh` keeps the root (default `/opt/arch-exact/root.x86_64`) between runs, mounted, so Exact's checkout and toolchains are reused, and `target/` lives in this repo. The root holds bind mounts of `/dev` and of this repo: run `sudo exact-app/scripts/sandbox-root.sh --unmount` before deleting it. It trusts `SANDBOX_CA` (default `~/.ccr/ca-bundle.crt`) for a proxy that re-signs TLS. In the sandbox on 2026-12-14 (4 vCPU), a run with a fresh Exact checkout and no `target/` took 13 min 15 s, about 11 minutes of it the first build; with a warm `target/` a contract change rebuilds in about 40 s.

The headless test host draws with DejaVu Sans, which has no CJK glyphs, so District names show as boxes in `hud.png`. In a Hyprland window the HUD uses `noto-fonts-cjk` and they render.

## Offline tests

```sh
exact-app/test/run.sh    # bats; fakes git, rustup, bun, cargo, uv, curl and pacman on PATH
```

They cover what a real run rarely hits: the checkout pinned to `exact.pin`, a Writer that never answers or has no Pulse Snapshot yet, a failing smoke test, and a port already taken, each leaving no Writer behind.
