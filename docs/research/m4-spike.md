# Spike Report: The Integrated M4 Desktop Under QEMU

> **Throwaway research, superseded where it differs from the code.** It answers [#119](https://github.com/kuangche-james/uncharted-xo/issues/119), a ticket on the M4 map [#115](https://github.com/kuangche-james/uncharted-xo/issues/115). What gets built is decided in [#121](https://github.com/kuangche-james/uncharted-xo/issues/121) to [#127](https://github.com/kuangche-james/uncharted-xo/issues/127). None of the code under [m4-spike/](m4-spike/) is meant for `main`.

> **Scope.** The ticket asked for five things, all in the M3 QEMU rig:
> 1. Install a `theme-set` hook, switch themes, and check that the HUD and the Workbench restyle with no restart.
> 2. Place `exact-app` left and Chromium `--app` (the Workbench) right with Hyprland 0.57's Lua.
> 3. Tap a District through Exact's driver, and see `surface_state.json` change and the Workbench re-run.
> 4. Prototype a per-session acknowledgement from [#117](https://github.com/kuangche-james/uncharted-xo/issues/117)'s findings.
> 5. Time a cold and a warm start of each piece.
>
> **Labels.** **run** = seen in a run on 2026-12-16. **read** = read in source at a pinned version. **inferred** = reasoned from those, not checked.
>
> **Where it ran (2026-12-16, 14:25–16:20 UTC).** In the agent sandbox (Ubuntu 24.04, 4 vCPU, 15 GB, no KVM). The rig is recorded in [m4-spike/rig.sh](m4-spike/rig.sh).
> - **A. Arch root** (`exact-app/scripts/sandbox-root.sh`). `check.sh` built Exact at the pin `e525fdb` and the HUD, and the smoke test passed **12 of 12** (21 min 37 s, sharing the CPU with the guest). A production build was copied into the guest. The dev build stayed in A for the driver.
> - **B. QEMU guest.** A second Arch root, packed into a 24 GB ext4 disk and booted under TCG with `-smp 4 -m 8G -vga none`. It runs kernel `7.3.8-arch1-1`, Hyprland **0.57.2**, Chromium **159.0.8154.58** and Mesa llvmpipe. `omarchy/setup.sh` at `2955f26` ran in container mode, and its units were then enabled by hand. The Writer runs on fixtures through a drop-in, because the guest can't reach Taipei's APIs.
>
> **Times in B are emulated, roughly 5–20× slower than the VM** (M3's estimate, not re-measured). Use them to compare pieces with each other, not as VM numbers. [#120](https://github.com/kuangche-james/uncharted-xo/issues/120)'s VM check gives the real ones (§ 10).

## 1. Verdict

**All five work on our stack.**

- `omarchy-theme-set catppuccin-latte`, through a hook, restyled the HUD and the Workbench's charts with nothing restarted.
- A Hyprland 0.57 Lua layout put the HUD left and Chromium right at 50/50, whichever window mapped first.
- A tap on a District through `agent linux` reached the Writer. The Workbench in Chromium re-ran and acknowledged the new `state_id` 3–6 s later (emulated).
- A cold boot brought up the whole console (both tiles, plus the first acknowledgement) 131 s after the user services started (emulated).

Six facts change plans. They are listed in § 2, most important first.

## 2. Facts That Change the Plan

| # | Fact | How sure | Affects |
|---|---|---|---|
| F1 | **A Lua layout is named `lua:<name>`.** `hl.layout.register("console", …)` registers `lua:console`. `general.layout = "console"` is silently treated as unknown, and Hyprland falls back to dwindle with no config error. It works with `layout = "lua:console"`, in `hl.config` and in `hl.workspace_rule`. The `recalculate` callback sees each target's `window.class`, so the HUD can be put left by class rather than by map order. Two limits: a callback that errors or takes over **50 ms** (`LUA_TIMEOUT_LAYOUT_CALLBACK_MS`) falls back to a grid in map order, and `ctx:column(i, n)` counts from 1. | run, and read at `v0.57.2` (`hl.layout.register` error text; `src/config/lua/LuaCaller.hpp:40`; `src/config/lua/layout/LuaLayoutProvider.cpp` `applyDefaultGrid`; `LuaLayoutContext.cpp` `ctxColumn`) | #122 (split placement), #120 |
| F2 | **`exact-app.service` fails if it starts before Hyprland's Wayland socket exists.** `After=hyprland-headless.service` only waits for the unit to *start*. On cold boot 1, the HUD exited 0.6 s later with `Could not find wayland compositor`, and with `Restart=no` it stayed down. `wayvnc` hits the same race on every boot, but `Restart=on-failure` brings it back (two restarts at boot). Waiting for `$XDG_RUNTIME_DIR/wayland-1` first fixed it on boots 2 and 3. | run | #122 (launcher), #126 (gate after a reboot) |
| F3 | **Poll marimo's `/health`, never `/`.** Each `GET /` validates marimo's config on the server's one event-loop thread: about **2.1 s** of CPU here (py-spy: `MarimoConfigManager.get_config` ← `assets.index`). `GET /health` answers in 0.06 s. A probe polling `/` every 0.5 s with a 2 s timeout queued requests faster than they were served. The Workbench then answered nothing for 10+ minutes, even after Chromium closed. | run | #122 (launcher waits), #124/#125 (timing probes), #126 |
| F4 | **The Workbench tile restyles its charts, not its page.** Altair charts follow the theme live. marimo's own page (background, header, switch) stays light whatever the Omarchy theme, as the screenshots show. Whether "a live theme switch restyling both tiles" means charts only, or also needs marimo's page theme (`display.theme`, not live, **inferred**), is a decision. | run | #122, #126, #125 (what the screenshots claim) |
| F5 | **The hook fires after the command returns, and its failures are silent.** Run over SSH (no TTY, no `OMARCHY_THEME_WAIT`), `omarchy-theme-set` returned in 2.4–3.8 s. It then ran the batch, and the `theme-set` hook, detached: here about 0.8 s later. `omarchy-hook`'s "Hook failed" line goes to `/dev/null`, and a `OMARCHY_THEME_HEADLESS`/`OFFLINE` run skips hooks entirely (read). A hook therefore has to log on its own. Also, setup.sh's `first_theme` step fires the hook before the Writer is up. Its curl fails harmlessly, and the Writer reads `colors.toml` at start anyway. | run; headless skip read in `omarchy/vendor/bin/omarchy-theme-set:387-390,640` | #122 (hook), #123 (wait for the theme `state_id`, not for theme-set's exit) |
| F6 | **A per-session ack works end to end, and theme changes and filter changes can share it.** With the prototype (§ 5), every commit got a fresh `state_id`, and the Chromium session acked each one. On a settled desktop: a District commit was acked in **4.4–4.8 s**, and a theme switch in **8.0–11.1 s**, counted from the start of `omarchy-theme-set` (emulated). Right after a Workbench or Chromium restart, the same acks took 80–115 s, while the first render ran. | run | #121, #123, #124 |

Smaller findings:

- **Rig.** QEMU's default VGA adds a `bochs-drm` card. Hyprland then shows a second monitor (`Virtual-2`), and `grim` hung for over 100 s. `-vga none` gives one `Virtual-1`, as the VM has (**run**; the VM's single monitor is from M2/M3, not re-checked).
- **Donation nag.** On its first start in a fresh home, Hyprland 0.57.2 opened a floating `hyprland-donate-screen` window. It did not appear again on the next three boots, with `hl.config({ ecosystem = { no_donation_nag = true, no_update_news = true } })` set (**run**). The spike didn't separate whether the setting or a first-start-only nag explains that. A VM upgraded from M3 may never show it (**inferred**).
- **Classes.** The HUD's Wayland class is `tw.uncharted.taipeipulse`, which is `app.id` and the desktop entry's `StartupWMClass`. Chromium `--app=http://127.0.0.1:2718/` gets `chrome-127.0.0.1__-Default` (**run**).
- **Driver build.** A production build ignores `EXACT_AGENT` ("LLP 1069.007 D2"), so the driver needs the dev build. At the pin, both builds land in `target/host-dev/` (as found in #90) (**run**).
- **marimo restart.** Fixing `PYTHONHASHSEED` in `workbench.service` (a drop-in here) did its job. The tab left open across a Workbench restart reconnected to a new kernel under its old `session_id` and re-acked the current `state_id`. The Writer counted it as a repeat (`first=False`). A tab opened *before* the seed was fixed still got 401s once, as #117 predicted (**run**).

## 3. Theme Hook and Live Restyle

The hook is [m4-spike/theme-set-hook](m4-spike/theme-set-hook), installed as `~/.config/omarchy/hooks/theme-set`. `omarchy-hook` runs it as `bash <file> <theme>` once `colors.toml` is in place. It POSTs `http://127.0.0.1:8787/theme/reload` with a 2 s timeout and logs to `~/.local/state/omarchy/spike-hook.log`.

First run, `omarchy-theme-set catppuccin-latte` from tokyo-night (**run**):

| Step | Time from `omarchy-theme-set` |
|---|---|
| `omarchy-theme-set` returns | 3.8 s |
| Hook starts (its log line) | 4.6 s |
| Writer: `POST /theme/reload` 200, `theme_version` 1 → 2 | ≈ 5 s |
| HUD: `GET /theme` (its next 5 s `/kpi` poll saw the version) | ≈ 10 s |
| Screenshot at 34 s: HUD light, Workbench charts still dark, marimo's "running" hourglass showing | [theme-latte-hud-first.png](m4-spike/runs/theme-latte-hud-first.png) |
| Screenshot at 77 s: both light | [theme-latte-both.png](m4-spike/runs/theme-latte-both.png) |

With the ack prototype on a settled desktop, theme switch to Workbench ack took 11.1 s (to tokyo-night) and 8.0 s (to catppuccin-latte) ([runs/settled.jsonl](m4-spike/runs/settled.jsonl)). Nothing was restarted: the HUD process, marimo's kernel and Chromium kept their PIDs and session.

## 4. HUD Left, Workbench Right (Hyprland 0.57 Lua)

The layout is [m4-spike/console-layout.lua](m4-spike/console-layout.lua), appended to `~/.config/hypr/hyprland.lua` with `hl.config({ general = { layout = "lua:console" } })` and `hl.workspace_rule({ workspace = "1", layout = "lua:console" })`. `recalculate(ctx)` sorts `ctx.targets` by `t.window.class`: the HUD class goes to `ctx:column(1, 2)` and every other window to `ctx:column(2, 2)`. When one side is missing, it falls back to rows.

| Run | Start order | Result |
|---|---|---|
| dwindle (the M3 config) | Chromium, then HUD | Chromium left, HUD right: dwindle follows map order |
| `layout = "console"` (wrong name, F1) | Chromium, then HUD | Same as dwindle. `hyprctl workspaces` said `tiledLayout: dwindle` |
| `layout = "lua:console"` | Chromium, then HUD | **HUD `at [12,12] size [941,1056]`, Chromium `at [967,12] size [941,1056]`** ([split screenshot](m4-spike/runs/split-hud-left-workbench-right.png)) |
| `lua:console` on cold boots 2 and 3 | launcher: HUD, then Chromium | Same placement |

`hyprctl reload` switched the open workspace's layout in place, with no restart (**run**). `hyprctl eval '<lua>'` (0.57) prints a Lua error's text. That is how F1 was found: `layout 'lua:console' is already registered`.

## 5. The Acknowledgement Prototype

The patch is [m4-spike/ack-prototype.patch](m4-spike/ack-prototype.patch), against `analytics/` at `2955f26`, 68 lines. The analytics tests still passed with it: 185 passed, with the 5 tests in `test_performance.py` deselected because QEMU was using the CPU.

- **Writer.** `SurfaceState` gains `state_id`, a fresh `uuid4().hex[:12]` on every commit in `_commit_state`, so filter, theme reload and fallback recovery all get one. It is written to `surface_state.json`, and `updated_at` is kept.
  - `POST /ack {state_id, session_id, kernel_id, applied_at, latency_ms}` stores the first ack per `(state_id, session_id)` in memory and logs `INFO ack <state_id> <session_id> first=<bool>`.
  - `GET /acks` returns the current `state_id`, its `committed_at`, and its acks.
- **Workbench.** One cell takes `session_id` from `mo.app_meta().request.query_params["session_id"]` (#117) and mints a `kernel_id`. A second cell depends on the drawn cells (`header`, `map_chart`, `trend_panel`). It POSTs once per `state_id` per kernel with a 0.5 s timeout, and drops the id from its set on failure so the next run retries.
- **The HUD tolerated the new field.** `/filter`'s and `/kpi`'s JSON carried `state_id`, and the HUD kept working, both the production build in the guest and the dev build under the driver (**run**). It does not read it.

Not tried: ghost kernels after a tab reload (#117 covered them), and a Writer restart losing the in-memory acks (by design here). What "missing" and "late" mean is #121's to decide.

## 6. Tap a District Through the Driver

The harness is [m4-spike/e2e.mjs](m4-spike/e2e.mjs), the shape #116 proved. It ran in A, against the guest's Writer through `ssh -L 8787:127.0.0.1:8787`. The Writer listens on loopback only, and QEMU's `hostfwd` got a connection reset (**run**), presumably because it delivers to the guest's NIC address (**inferred**). For each District it does `tap district-<d>` and `clock data`, polls `GET /acks` every 100 ms until the `state_id` changes (the commit, which is the `surface_state.json` publish), then polls until an ack arrives, and then reads `state k`.

| Tap | Writer commit seen | First ack seen | Session | HUD `district` after |
|---|---|---|---|---|
| `district-中正區` | 1.15 s | 6.18 s | `s_v8gwzz` (the Chromium tile) | 中正區 |
| `district-all` | 0.61 s | 4.80 s | same | none |
| `district-大安區` | 1.48 s | 3.41 s | same | 大安區 |
| `district-all` | 1.31 s | 3.96 s | same | none |

Raw: [runs/e2e.jsonl](m4-spike/runs/e2e.jsonl). The commit time includes the agent's `clock data` (0.6–1.4 s, the POST round trip through the SSH tunnel to the emulated Writer). The ack's own `latency_ms` (Writer commit → kernel applied) was 3.0–5.5 s (emulated, against #117's native median of 0.53 s). Each ack means the kernel re-ran the drawn cells on the new state, because the ack cell depends on them (**inferred** from the cell graph).

## 7. Cold and Warm Starts (Emulated)

Probes: [m4-spike/start-probe.sh](m4-spike/start-probe.sh) (boot-time, launched by [spike-boot.service](m4-spike/spike-boot.service) with [console-launch.sh](m4-spike/console-launch.sh)) and [m4-spike/warm.sh](m4-spike/warm.sh). Boot-relative times come from `journalctl -o short-monotonic`. Window times come from polling `hyprctl clients` every 0.2–0.5 s, so they are upper bounds.

**Cold boot 3** (boot 1 hit F2, and boot 2's `/` probe hit F3; raw in [runs/](m4-spike/runs/)):

| Piece | Ready signal | Unit started (s since kernel start) | Ready (s) | Start → ready |
|---|---|---|---|---|
| user services | `Started` lines | 75.2 | | |
| Writer | first fixture Pulse Snapshot | 75.2 | 88.5 | 13.3 s |
| Hyprland | Wayland socket (the HUD's start waited on it) | 75.2 | ≈ 81 | ≈ 6 s |
| HUD | window mapped | 81.2 | ≤ 116.4 | ≤ 35 s |
| Workbench (marimo) | `URL:` line | 75.2 | 108.6 | 33.4 s |
| Chromium | window mapped | 112.2 | ≤ 151.5 | ≤ 39 s |
| Workbench first render in Chromium | first ack | 112.2 | 206.7 | 94.5 s |
| **Whole console** | both windows and an ack | 75.2 | 206.7 | **131.5 s** |

`systemd-analyze`: 1 min 21 s to 2 min 12 s to `graphical.target` across boots, which is mostly emulation.

**Warm restarts**, with the desktop up and each piece restarted alone (2 rounds, [runs/warm.jsonl](m4-spike/runs/warm.jsonl)):

| Piece | Signal | Round 1 | Round 2 |
|---|---|---|---|
| HUD (`systemctl --user start exact-app`) | window mapped | 14.8 s | 12.3 s |
| Writer (`restart writer`) | `/kpi` with `captured_at` | 26.0 s | 26.9 s |
| Chromium tile (new window, new session) | window / first ack | 29.8 s / 99.1 s | 25.9 s / 98.6 s |
| Workbench (`restart workbench`, tab left open) | `/health` / open tab re-acks | 51.8 s / 99.5 s | 63.7 s / 114.4 s |

The Workbench's first render in a new session is the slowest piece, cold or warm: about 95–100 s here. The HUD is the fastest window. The warm Writer is *slower* than at boot (26 s against 13 s), because a fixture capture shares four emulated vCPUs with Hyprland's software rendering and Chromium (**inferred**).

**At rest** (two windows up, 20 s sample): Hyprland 69% of one vCPU, Writer 9%, HUD 4%, marimo 2%. RSS: Chromium about 1.2 GB across its processes (pages shared between them counted more than once), Hyprland 253 MB, marimo 232 MB, Writer 198 MB, HUD 90 MB, wayvnc 51 MB. 1.1 GB used of 7.9 GB. Disk: 5.5 GB used, without Exact's checkout or build (copied in).

## 8. For the Next Tickets

- **[#120](https://github.com/kuangche-james/uncharted-xo/issues/120), VM check.** Run the same five things on the VM with one scripted command. The command should use the `lua:console` name (F1) and `/health` (F3), wait for the Wayland socket (F2), and take its timings from the journal and `hyprctl`, as § 7 did. On the VM, the HUD and the driver can both run on the VM itself, with no tunnel.
- **[#121](https://github.com/kuangche-james/uncharted-xo/issues/121), `state_id` and ack contract.** § 5 is one working shape: a Writer-minted id on every commit, POST per `(state_id, session_id)`, the Writer deduping, `INFO ack` log lines. Still to decide: whether acks persist past a Writer restart (they would need a file the Writer owns), "missing" against ghost kernels (#117), and a "late" budget. Native ack was 0.5 s (#117) and emulated 3–6 s, so check the budget on the VM.
- **[#122](https://github.com/kuangche-james/uncharted-xo/issues/122), launcher, `.desktop` and hook.** Placement by a Lua layout keyed on class makes start order irrelevant (F1). The launcher must wait for the Wayland socket before the HUD (F2), and for `/health` before Chromium (F3). The hook must log and must not block (F5). Also decide F4, the donation-nag line, and whether Chromium runs as a transient unit (`systemd-run --user --unit=workbench-window`, used here) or a real one.
- **[#123](https://github.com/kuangche-james/uncharted-xo/issues/123), end-to-end test.** The harness shape works across machines (§ 6). Wait on the ack for the new `state_id`, not a fixed sleep: 3–6 s emulated, and much longer right after a restart (F6).
- **[#124](https://github.com/kuangche-james/uncharted-xo/issues/124) and [#125](https://github.com/kuangche-james/uncharted-xo/issues/125), capture, report and cold start.** "Cold start" has several honest definitions: per unit, or the whole console up to the first ack (131.5 s emulated). The first Workbench render dominates it. Probes must not load what they measure (F3).
- **[#126](https://github.com/kuangche-james/uncharted-xo/issues/126), gate.** Run the gate after a reboot, so that F2 is exercised.

## 9. Files

Everything in [m4-spike/](m4-spike/) is throwaway:

| File | What it is |
|---|---|
| `rig.sh` | How A and B were built (a record, not a tested script) |
| `qemu-boot.sh`, `in-guest-root.sh`, `ssh-guest.sh` | Boot, chroot and SSH helpers |
| `theme-set-hook` | The hook (§ 3) |
| `console-layout.lua` | The Lua layout (§ 4) |
| `console-launch.sh`, `spike-boot.service` | The launcher used for the cold boots (§ 7) |
| `ack-prototype.patch` | Writer `state_id` + `/ack` + Workbench ack cell (§ 5) |
| `e2e.mjs` | The driver harness (§ 6) |
| `start-probe.sh`, `warm.sh`, `settled.sh`, `wait-class.sh` | The timing probes (§ 7, F6) |
| `vm-check-wizard.sh`, `vm-check.sh` | #120's VM check: Cloud Shell wizard and the script it runs on the VM (§ 10) |
| `runs/` | Raw JSON lines, journal extract, screenshots, both VM-check reports |

## 10. Confirmed on the VM (#120)

[#120](https://github.com/kuangche-james/uncharted-xo/issues/120) ran [vm-check-wizard.sh](m4-spike/vm-check-wizard.sh) from Cloud Shell on 2026-12-17: the retained VM (4 vCPU, 15 GB, checkout `b26befb`), spike files at `0dcbffe`. **Every check passed** and `restore` put the VM back as it was. Report: [runs/vm-check-vm-2026-12-17.txt](m4-spike/runs/vm-check-vm-2026-12-17.txt) (**run**).

| What | Emulated (§ 7) | VM |
|---|---|---|
| Split, Chromium mapped first | HUD left, Workbench right | same, 941×1056 each |
| Driver: taps committed and acked | 4 of 4 | 4 of 4 |
| Theme switch → Workbench ack | 8–11 s | 0.78 s and 0.81 s |
| New Chromium tile → first ack | 99 s | 2.3 s (12.1 s on the first open after `prepare`) |
| Workbench restart → open tab re-acks | 99–114 s | 1.8 s, no reload |
| Warm HUD / Writer | 12–15 s / 26 s | 0.23 s / 1.05 s |
| **Cold boot, whole console** | 131.5 s | **23.6 s**, HUD found the socket, split held |
| At rest | Hyprland 69% of a vCPU | Chromium 6%, everything else ≤ 2%; 1.4 GB of 16 GB used |

What still holds from § 2: F1 (`lua:console`), F2 (the launcher waited and the HUD found the socket), F3 (the check polled `/health`), F4 (marimo's page stays light; the report points at the screenshots, which stay off GitHub). F5 was not exercised: the hook never failed. F6's long post-restart acks were emulation: on the VM a restarted Workbench re-acks in under 2 s. Not checked on the VM: an `omarchy-theme-set` with the Writer down (the hook's failure path).
