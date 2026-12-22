# omarchy

Omarchy-Lite: what turns `arch-base-xo` into the headless desktop. `setup.sh` does it ([#46](https://github.com/kuangche-james/uncharted-xo/issues/46); decided in [#38](https://github.com/kuangche-james/uncharted-xo/issues/38)), using Omarchy's vendored theme engine ([#45](https://github.com/kuangche-james/uncharted-xo/issues/45)). Background: [docs/research/omarchy-headless-wayland.md](../docs/research/omarchy-headless-wayland.md).

| Path | What it is |
| --- | --- |
| `vendor/` | Omarchy's theme engine, copied unchanged from the commit in `vendor/SOURCE` (the full SHA, our only file here): `bin/omarchy-theme-set`, `bin/omarchy-hook`, each theme's `colors.toml` (24 themes), and Omarchy's `LICENSE` (MIT). Nothing else from Omarchy. |
| `setup.sh` | The one idempotent setup script, run as root. See [setup.sh](#setupsh) below. |
| `exact-build.sh` | `setup.sh`'s `exact` step, run as `arch`: Exact at `exact-app/exact.pin` in `~/exact`, `exact setup`, and `exact-app`'s two builds. See [The exact step](#the-exact-step) below. |
| `packages` | The Arch packages `setup.sh` installs, one per line. All must be in Arch's official repos. |
| `stand-ins` | The 28 Omarchy commands the engine calls with stderr showing, which Omarchy-Lite leaves out. `setup.sh` links each to `/usr/bin/true` in `/usr/local/bin`, so a theme switch prints nothing on stderr. Three more calls the engine silences stay unstubbed; the file's header names them. |
| `user/` | `arch`'s four user services, the Console's `console.service`, and the two tile units it starts (`exact-app.service`, `workbench-window.service`), installed in `~arch/.config/systemd/user/`. See [The Console](#the-console) below. |
| `bin/console-launch`, `bin/console-wait` | The Console's launcher and its tiles' bounded wait, installed in `/usr/local/bin/`. |
| `hooks/theme-set` | Tells the Writer about each theme switch, installed as `arch`'s `~/.config/omarchy/hooks/theme-set`. See [The theme-set hook](#the-theme-set-hook) below. |
| `system/`, `bin/omarchy-idle-check` | The idle poweroff timer and its check, installed in `/etc/systemd/system/` and `/usr/local/bin/`. |
| `config/` | Our Hyprland config (`hypr/hyprland.lua`), the shared env file (`pulse.env`) and its login-shell loader (`profile.sh`, which also puts `~/.cargo/bin` on `PATH`), and the sshd ClientAlive drop-in. |
| `gate-report.sh` | The gate report (M3, with M2's checks as regression lines), run on the VM as `arch`. See [gate-report.sh](#gate-reportsh) below. |
| `bin/hud-window-check` | The M3 window and keyboard check for the HUD, run from the checkout as `arch` (not installed). See [hud-window-check](#hud-window-check) below. |
| `bin/live-hyprland` | Finds the live Hyprland's instance signature and Wayland socket for `hud-window-check` and `gate-report.sh`, run from the checkout (not installed). `console-wait`, installed alone, keeps its own copy. |
| `test/` | Offline bats tests (`run.sh`) and the Arch container check (`container.sh`). |

## Why a vendored copy

The `omarchy` package hard-depends on `sddm`, Quickshell, `uwsm`, PipeWire and, on x86_64, the Limine boot stack, so Omarchy-Lite copies only the two scripts and the themes ([#31](https://github.com/kuangche-james/uncharted-xo/issues/31), decided in [#35](https://github.com/kuangche-james/uncharted-xo/issues/35)). On the VM (from #46) the scripts go in `/usr/local/bin`, the themes in `~arch/.config/omarchy/themes/<name>/colors.toml`, and `OMARCHY_PATH` stays unset. Only `colors.toml` is staged, which is all `analytics/src/analytics/theme.py` reads. Hyprland's border colors are fixed to Tokyo Night's in our own Hyprland config (`config/hypr/hyprland.lua`), not themed.

## Engine rules

Anything that calls `omarchy-theme-set` (scripts, systemd units, `setup.sh`) must follow these:

- **Never set `OMARCHY_THEME_HEADLESS=1`.** It skips the `theme-set` hook, so the Surfaces never reload. `OMARCHY_THEME_OFFLINE=1` does the same and is banned too.
- **Set `OMARCHY_THEME_WAIT=1` in a systemd unit, and wherever the next step needs the hook to have run.** Without a terminal, the engine runs the hook in the background and returns first, and a systemd unit may kill the hook when it ends. A script that waits for the `theme` Commit Verdict ([ADR-0006](../docs/adr/0006-acknowledgements-through-the-writer-into-one-surface-log.md)) doesn't need it ([#122](https://github.com/kuangche-james/uncharted-xo/issues/122) Q11).
- **The hook path is exactly `~/.config/omarchy/hooks/theme-set` or a file in `~/.config/omarchy/hooks/theme-set.d/` (except `*.sample`).** A `theme-set*` glob does not work: `theme-set-foo` never runs.

The test enforces the first rule by refusing either variable anywhere under `omarchy/` outside `omarchy/vendor/`, `omarchy/test/` and Markdown.

### The theme-set hook

`omarchy-theme-set` runs `hooks/theme-set` with the theme's name at the end of every switch. The hook sends the Writer one `POST /theme/reload` with a 2 s limit and never retries ([#133](https://github.com/kuangche-james/uncharted-xo/issues/133), decided in [#122](https://github.com/kuangche-james/uncharted-xo/issues/122) Q5). Each run logs one line; read them with `journalctl -t uncharted-theme-hook`:

```text
theme=nord status=200 state_id=0f8fad5bd9cb469fa16570867728950e
theme=nord status=500 state_id=none
theme=nord status="curl 7: Failed to connect to 127.0.0.1 port 8787 after 0 ms: Couldn't connect to server" state_id=none
```

The hook exits non-zero unless the status is 2xx, but `omarchy-hook` ignores that, so the switch itself still succeeds. First boot logs the third kind of line once: `setup.sh` sets the first theme before the Writer runs, and the Writer reads that theme when it starts.

## setup.sh

cloud-init runs it once at first boot (see `infra/gcp/README.md`). To move the VM to new code, over SSH:

```bash
cd ~/uncharted-xo && git fetch && git checkout --detach <commit> && sudo bash omarchy/setup.sh
```

It logs to `/var/log/omarchy-setup.log` and ends with one serial-console line: `OMARCHY-LITE READY <commit>`, or `OMARCHY-LITE FAILED <step>` and a nonzero exit. In order, it:

1. installs `packages` with `pacman -Syu --needed`, then runs `uv sync --locked` in `analytics/` as `arch`;
2. installs the theme engine and the `theme-set` hook (above) and, only if `~/.local/state/omarchy/current/theme.name` is missing, runs `OMARCHY_THEME_WAIT=1 omarchy-theme-set tokyo-night` as `arch`, so the Writer starts with a real `colors.toml`;
3. writes the shared env file `/etc/uncharted-xo/pulse.env` (`TAIPEI_PULSE_DATA_DIR=/home/arch/uncharted-xo/data`), loaded by the Writer and Workbench units and, through `/etc/profile.d/uncharted-xo.sh`, by login shells, which also get `~/.cargo/bin` on `PATH`;
4. adds the sshd drop-in (`ClientAliveInterval 60`, `ClientAliveCountMax 3`) and the idle poweroff timer: every minute, `omarchy-idle-check` powers the VM off once no ESTABLISHED connection on port 22 has been seen for 60 minutes ([#28](https://github.com/kuangche-james/uncharted-xo/issues/28)). A running `setup.sh` (its lock, below, held) also counts as activity, so a long run such as the Exact build is never powered off and the 60 minutes start when it ends; the check reads `/proc/locks` instead of trying the lock, so it can never make a run starting at that moment refuse ([#89](https://github.com/kuangche-james/uncharted-xo/issues/89)); then it loads `vkms` now and at every boot (`/etc/modules-load.d/vkms.conf`; with a new kernel's modules missing, at the reboot in step 9), enables `seatd`, and puts `arch` in the `seat` and `video` groups (see [Hyprland's display](#hyprlands-display));
5. turns on linger for `arch`, installs `exact-app.service` and `workbench-window.service` without enabling them, enables `console.service` (see [The Console](#the-console)), and enables four user services (if step 4 added the groups while `arch`'s user manager was running, it restarts that manager first, after a `WARNING` that the VNC session will drop, since a running manager keeps its old groups), each with `Restart=on-failure`: `writer` (`poller --serve`), `hyprland-headless` (`Hyprland` itself under systemd, `LIBSEAT_BACKEND=seatd`, monitor `Virtual-1`), `wayvnc` (`127.0.0.1:5900`, after Hyprland and stopped with it) and `workbench` (`marimo run … --host 127.0.0.1 --port 2718 --headless`). Check them with `systemctl --user status` and `journalctl --user` as `arch`;
6. restarts the Writer and the Workbench, always. Hyprland and `wayvnc` restart only when their unit or config changed, after a `WARNING` that the VNC session will drop, if they are running; otherwise they are only started. `wayvnc` is also wanted by Hyprland, so it comes back whenever Hyprland restarts;
7. builds Exact and `exact-app` as `arch` (the `exact` step, below), restarts `exact-app.service` only if it was running when the run began (a Hyprland restart in step 6 stops it) or is running after the build (the Console started it on the old copy when Hyprland started), prints the free space left in `/home/arch` and fails the step below 5 GiB. A failed build still gets the restart (on the last good copy) and the free-space line, and a failed restart still gets the free-space line; a `df` that can't measure the space also fails the step. A failed `exact` step doesn't stop the run: the checkout check and first boot's kernel reboot (step 9) still happen, since the desktop doesn't need the HUD, and the run then ends `OMARCHY-LITE FAILED exact` (with ` (rebooting into new kernel)` when it reboots) and a nonzero exit;
8. starts `console.service`: a no-op when the Console is up, even if a tile stopped after a good start, and a rerun of `console-launch` when it failed (at first boot the HUD tile failed to start when Hyprland started the Console, before the build). It never restarts the Workbench's Chromium window, and with the running kernel's modules gone (no `vkms`, so no Hyprland) it leaves the Console to step 9's reboot. Like a failed `exact` step, a Console that fails to start doesn't stop the run, which then ends `OMARCHY-LITE FAILED console` (`FAILED exact` wins when both failed);
9. if a kernel upgrade left the running kernel without its modules, reboots after the `READY` line (`… (rebooting into new kernel)`), but only at first boot: no terminal, and no earlier run finished. Otherwise it only warns you to reboot.

Only one run goes at a time: a run that finds another still going (`/run/omarchy-setup.lock`) exits nonzero and changes nothing, telling only its caller and the log, never the console line first boot is watched by. Don't `git checkout` while a run is going: a run whose checkout moved under it fails, at its final check (`OMARCHY-LITE FAILED checkout_moved`) or earlier at the step the move broke, and you rerun it. A second run changes none of the files it manages (it only appends to its log): each file is written only when its content differs, and a wrong mode alone is fixed in place. `/var/lib/omarchy-setup/` holds its state: `pending-<group>` marks a changed sshd, Hyprland or `wayvnc` file, or new `arch` groups, whose reload or restart hasn't happened yet (a run failed in between), so the next run does it; `first-boot-done` marks that a run finished.

`OMARCHY_ROOT=<dir>` prefixes the paths `setup.sh` writes itself. It is not a sandbox: `pacman`, `uv`, `omarchy-theme-set`, `systemctl` and the rest still act on the host, so only the offline tests use it, with all of those faked. `OMARCHY_CONTAINER=1` is container mode: it writes every file and adds the groups, but skips systemd, linger, `modprobe`, sshd reload and reboot.

### The exact step

Decided in [#81](https://github.com/kuangche-james/uncharted-xo/issues/81), built in [#90](https://github.com/kuangche-james/uncharted-xo/issues/90). It runs last, once the desktop is up, so a long or failed build never holds Hyprland, `wayvnc`, the Writer or the Workbench back. `setup.sh` runs `exact-build.sh` as `arch` with `~/.cargo/bin` first on `PATH` (`runuser` reads no profile, and `exact setup` fails without it). In order, `exact-build.sh`:

1. checks Exact out at `exact-app/exact.pin` in `~arch/exact`: it makes the checkout if there is none (with `EXACT_REPO` as `origin`, which `exact-app/scripts/check.sh` fetches from), moves an existing one to the pin (fetched by SHA straight from `EXACT_REPO`, leaving the checkout's remotes alone), and stops if Exact's tracked files have local changes;
2. runs `bun scripts/exact.mjs setup` there (plain `setup`, every platform: at the pin, `--platform linux` works only with `--check`);
3. makes `exact-app`'s production build (`EXACT_UPDATE_TRUST=production bun exact.mjs linux`) and copies the binary to `~/.local/lib/exact-app/exact-app` and its desktop entry beside it, each under a temporary name and then renamed, since a running binary can't be overwritten; a copy already the same is left alone. The copied entry's `Exec=` names the copy (the step fails, copying nothing, if Exact's entry has an `Exec=` it can't rewrite), and its `Path=` stays `exact-app/`, where the host reads its assets;
4. makes the dev build (`bun exact.mjs linux`), which stays in `exact-app/target/host-dev/`. At the pin both builds land there, so the production one is copied out first.

A fresh first boot takes about 30 minutes longer; a rerun rebuilds incrementally. The 30 GB disk is not grown: the step prints the free space left and fails below 5 GiB. In container mode it builds nothing and checks no free space; `container.sh` still checks the packages, the second run, the units, the configs, sshd, the groups, the `theme-set` hook and the first theme, and puts a stand-in at the copied binary's path so `systemd-analyze verify` can check the unit.

`exact-app.service` runs the copied production build in Hyprland (`After=` and `BindsTo=hyprland-headless.service`, `WAYLAND_DISPLAY=wayland-1`, working directory `exact-app/`), with `EXACT_PAINTER=cpu` (tiny-skia), `NODEVICE_SELECT=1` and `Restart=no`, so a crash stays visible. Before it starts, `console-wait socket 60` waits for Hyprland's Wayland socket (see [The Console](#the-console)). It is never enabled: `console-launch` starts it, as does the M3 gate script. A rerun restarts it on the new copy only if it was running when the rerun began or after the build.

## The Console

The **Console** is the HUD and the Workbench side by side on the remote desktop, the HUD on the left ([#131](https://github.com/kuangche-james/uncharted-xo/issues/131); decided in [#122](https://github.com/kuangche-james/uncharted-xo/issues/122)). It comes up at boot and comes back whenever Hyprland restarts:

- **`console.service`** (enabled, `Type=oneshot`, `RemainAfterExit=yes`) runs `console-launch`. Like `wayvnc`, it is `BindsTo=` and `WantedBy=hyprland-headless.service`, so it stops with Hyprland and starts again with it, at boot and after `Restart=on-failure`.
- **`console-launch`** starts `exact-app.service` (the HUD) and then `workbench-window.service`. Both tile units are `Type=exec`, so a start fails when the program can't run (at first boot the HUD isn't built yet). A tile that fails to start doesn't stop the other; the launch then fails with one line per failed tile, so `console.service` fails and `setup.sh`'s last step retries it. A tile already running is left as it is. A tile that stops after a good start leaves `console.service` active; rerun the launcher by hand as `arch` (`console-launch`, or `systemctl --user restart console.service`) to bring it back.
- **`workbench-window.service`** runs Chromium on the Workbench (`--app=http://127.0.0.1:2718/`, Wayland) with its own persistent profile in `~/.local/state/workbench-window/`, no first-run page, `--password-store=basic` and no "restore pages?" bubble. `BindsTo=` Hyprland, `Restart=no`, never enabled, and never restarted by `setup.sh`.
- **`console-wait`** is each tile's bounded wait, its unit's `ExecStartPre`: `socket 60` waits up to 60 s for `$XDG_RUNTIME_DIR/wayland-1` before the HUD (Hyprland counts as started before its socket exists, [#119](https://github.com/kuangche-james/uncharted-xo/issues/119) F2; `hyprland-headless.service` removes a crashed Hyprland's leftover socket before it starts, so the wait can't take it for the new one), and `health 180` polls marimo's `/health` (never `/`, F3), with `curl --max-time 2`, for up to 180 s before Chromium. A timeout fails the unit with one line naming the wait and what it saw last, and shows the same line on screen for 10 minutes with `hyprctl notify` on the live Hyprland (found as `live-hyprland` finds it). A notify that fails gets a line of its own; the unit fails either way.
- **Placement** is our Hyprland config's `lua:console` layout, on every workspace: the window of class `tw.uncharted.taipeipulse` (the HUD) takes the left half and every other tiled window the right half, in any start order. With one side missing, whatever is there fills the screen.
- **`workbench.service`** runs with `PYTHONHASHSEED=0`: marimo's run-mode skew token is a Python `hash()`, so with a random seed a restarted Workbench answers an open Chromium page's clicks 401 until it reloads ([#117](https://github.com/kuangche-james/uncharted-xo/issues/117)).

To roll the VM back to a commit before the Console, first run `systemctl --user disable --now console.service` and then `systemctl --user stop exact-app.service workbench-window.service` as `arch`. An older `setup.sh` doesn't know the Console, so it leaves the unit enabled and its files in place. Stopping `console.service` doesn't stop the tiles it started.

Not yet checked on the VM (#131): that Chromium 159 still takes `--hide-crash-restore-bubble` and `--password-store=basic` (if a restore bubble still shows, the fallback is a fresh profile per start), and `hyprctl notify`'s syntax on Hyprland 0.57 (if it changed, the unit's failure line alone tells you).

## Hyprland's display

The GCE VM has no GPU and no `/dev/dri`, and Hyprland can't start without a DRM device ([#65](https://github.com/kuangche-james/uncharted-xo/issues/65)). Three things make it start, each shown to be needed on the VM's own kernel (`7.3.8-arch1-1`, under QEMU) with Hyprland 0.57.2 and Aquamarine 0.16.0:

- **`vkms`**, the kernel's virtual KMS driver, gives `/dev/dri/card0` with one always-connected output, `Virtual-1` (1920x1080). Aquamarine builds its buffer allocator from a DRM device; its headless backend has none, so without vkms it stops with `Cannot open backend: no allocator available` (Hyprland: `CBackend::create() failed!`). `AQ_NO_KMS_REQUIREMENT` is gone from Aquamarine and does nothing.
- **`seatd`** gives the seat. A lingering user unit has no logind session, so libseat's logind backend fails (`Could not get primary session for user`). `LIBSEAT_BACKEND=seatd` in the unit skips that attempt. `arch` is in the `seat` group for seatd's socket. A real logind session would need an autologin on a virtual console (a getty override and a PAM login), which ties Hyprland to a console login and is more to keep idempotent; seatd is one packaged daemon and leaves the units as they are.
- **The `video` group.** vkms has no render node, so Hyprland's renderer opens `/dev/dri/card0` itself (`root:video`, mode 660) and otherwise aborts with `Couldn't open a gbm fd`.

Mesa renders Hyprland on the CPU (llvmpipe, through GBM on vkms); Vulkan clients still get Lavapipe. A new group reaches `arch`'s services only when its user manager restarts, which `setup.sh` does once (or a reboot does).

## gate-report.sh

The gate and bring-up checks a machine can read: M3's ([#93](https://github.com/kuangche-james/uncharted-xo/issues/93), decided in [#82](https://github.com/kuangche-james/uncharted-xo/issues/82)), then M2's as regression lines ([#48](https://github.com/kuangche-james/uncharted-xo/issues/48), decided in [#39](https://github.com/kuangche-james/uncharted-xo/issues/39)). Over IAP SSH, as `arch`, in the foreground while you watch noVNC:

```bash
~/uncharted-xo/omarchy/gate-report.sh
```

Paste what it prints into the M3 bring-up issue ([#94](https://github.com/kuangche-james/uncharted-xo/issues/94); results in `docs/poc-plan.md` § Milestone 3); it also writes the same block to `~/gate.md`, replacing the last run's (a report it can't save there makes it exit 1, whatever the gate said). Cancelled with Ctrl-C or SIGTERM, or cut off by a dropped SSH session (SIGHUP), during the smoke test, it puts your saved Surface State back. It runs every check, even after a failure, and prints one Markdown block: the commit, `**Gate: PASS**` or `**Gate: FAIL**`, the gate and bring-up lists (each with the M3 lines first, then `M2 regression`), the owner's line, and each check's raw output folded in `<details>`. It exits 1 if any gate check failed; bring-up checks are recorded only.

- **M3 gate:** every monitor at scale 1.0 in `hyprctl -j monitors` (a scaled monitor is the known cause of a blurry window); `bun scripts/exact.mjs setup --check --platform linux` in `~/exact` and `bun exact.mjs test linux` (exact-app's smoke test, against the running Writer) in `exact-app/`, each passing on exit 0, with its last line as the detail (the smoke test assumes YouBike and All Taipei, so the report sets that first and then puts your saved Surface State back, pass or fail, with its own "Surface State restored after the smoke test" line; an unreachable Writer FAILs it without running); one line per painter from a headless run of the dev build (`target/host-dev/exact-app-linux`) with `EXACT_SMOKE=1`, `EXACT_PAINTER=cpu` (tiny-skia) or `gpu` (vello), `WAYLAND_DISPLAY` unset and `NODEVICE_SELECT=1`, passing when it exits 0, its `painter:` line names that painter (a vello run that fell back to the CPU fails) and its `boot` line ends `error none`; and the PASS/FAIL lines of [`hud-window-check`](#hud-window-check), copied in as printed.
- **M3 bring-up (record only):** `hud-window-check`'s `- RECORD` lines (time to window, CPU and RSS per painter); `~/exact` at the commit in `exact-app/exact.pin`; at least 5 GiB free in the home folder for the next Exact build, measured in MiB and shown in tenths of a GiB rounded down, as `setup.sh`'s exact step does.
- **Owner:** `- OWNER crisp in noVNC (tick in the bring-up issue)`: whether the HUD looks crisp is your call, ticked in the bring-up issue.
- **M2 gate:** Lavapipe as `deviceName` in `vulkaninfo --summary`; `Virtual-1` (vkms's output) in `hyprctl monitors` (both this and the scale check ask the live Hyprland that `omarchy/bin/live-hyprland` finds, never `-i 0`, which can be one that crashed, and FAIL naming `$XDG_RUNTIME_DIR/hypr` when there is none, [#107](https://github.com/kuangche-james/uncharted-xo/issues/107)); nothing but `127.0.0.1:5900` listening on port 5900; `hyprland-headless` and `wayvnc` each `active` (`systemctl is-active` exits 0 when any one is, so every line is checked); the Writer's latest `Pulse Snapshot <time>: {origins}` journal line under 2 minutes old with YouBike `live`; and the lines of `python -m analytics.gate` (a live capture in a scratch folder, and both readouts under 100 ms on a synthetic 24h and on the real window; see `docs/architecture/analytics-design.md`).
- **M2 bring-up (record only):** all four user services active; `theme.name` is `tokyo-night`; `GET /theme` answers with `"is_fallback": false`; `df -BG /` size 27–31 GB, with free space recorded for the M3 disk check; at least one `fc-list :lang=zh-tw` font; the setup log's last `OMARCHY-LITE` line is `READY`.

It reads `TAIPEI_PULSE_DATA_DIR` from `/etc/uncharted-xo/pulse.env` when the shell has not set it, puts `~/.cargo/bin` on `PATH` for Exact (an SSH command reads no profile), and never writes `data/` itself; the smoke test and the keyboard check change the Surface State through the Writer, which saves it, and put it back. A helper (`python -m analytics.gate` or `hud-window-check`) that prints no check lines, or exits non-zero with no FAIL line, FAILs the gate, so a broken venv or script can't pass it silently. Only the tests set `OMARCHY_GATE_PYTHON` (the helper's interpreter), `OMARCHY_PULSE_ENV`, `OMARCHY_SETUP_LOG`, `OMARCHY_EXACT_DIR`, `OMARCHY_HUD_DEV_BINARY` and `OMARCHY_HUD_WINDOW_CHECK`.

A failing monitor line names the monitors it saw, so bring-up ([#49](https://github.com/kuangche-james/uncharted-xo/issues/49)) can tell a wrong name from a missing output. The `stop.sh` proof, the VNC look and the Chromium smoke check are owner lines in the bring-up checklist; the first-invoice check moved to [#68](https://github.com/kuangche-james/uncharted-xo/issues/68).

## hud-window-check

The M3 window and keyboard checks for the HUD under Hyprland ([#92](https://github.com/kuangche-james/uncharted-xo/issues/92), decided in [#82](https://github.com/kuangche-james/uncharted-xo/issues/82) Q3–Q6 and [#83](https://github.com/kuangche-james/uncharted-xo/issues/83) Q6). The gate report's M3 section ([#93](https://github.com/kuangche-james/uncharted-xo/issues/93)) calls it and copies its PASS/FAIL and RECORD lines in. It also runs alone, over IAP SSH as `arch`, while you watch in noVNC:

```bash
~/uncharted-xo/omarchy/bin/hud-window-check
```

- **Session:** it finds `WAYLAND_DISPLAY` and `HYPRLAND_INSTANCE_SIGNATURE` itself, with `omarchy/bin/live-hyprland` (which `gate-report.sh` uses too), ignoring inherited values, which may name a Hyprland that has died; `XDG_RUNTIME_DIR` is kept when set (as `pam_systemd` sets it over SSH) and is `/run/user/<uid>` otherwise. Each instance directory in `$XDG_RUNTIME_DIR/hypr/` holds a `hyprland.lock` with Hyprland's PID and Wayland socket; the live instance is the one whose PID is still a running `Hyprland`, since a crashed Hyprland leaves its directory behind. With none, it prints one FAIL line and starts nothing.
- **Clean start:** it stops `exact-app` and the vello unit `hud-window-check-vello`, clears that unit's failed state, and re-tiles any window left floating, so a rerun after a dropped session or a Spot stop just works.
- **Each painter:** `tiny-skia` through `systemctl --user start exact-app`, on the unit's fixed `WAYLAND_DISPLAY=wayland-1` (Hyprland's first socket, as for `wayvnc`), not the socket the script found; `vello` through `systemd-run --user --unit=hud-window-check-vello` on the same production binary with `EXACT_PAINTER=gpu NODEVICE_SELECT=1`, in `exact-app/` of the checkout the script runs from. On the window mapped to the unit's PID it runs the spike's loop through Lua `hyprctl dispatch`, each naming the window by `address:`: tile, float, 20 resizes 0.2 s apart, re-tile. A dispatch that doesn't answer `ok` is reported on stderr. PASS lines: float, last resize and re-tile took effect in `hyprctl clients -j`, the unit is still active, the window is still mapped to its PID, and the unit's journal since the start has no `panic` (a journal that can't be read FAILs). A failed `grim` shot fails no check. A window that doesn't map within 60 s FAILs that painter's window line, its unit and journal lines still print, and the other painter still runs. Time to window, CPU and RSS are `- RECORD` lines (data for M4). `grim` saves `<painter>-{tiled,floating,after-burst,retiled}.png` to `~/gate-shots/`; they are never posted.
- **Keyboard:** on the tiny-skia window, from the YouBike Layer (a failed POST for that start FAILs the line), it sends Tab then Space with `hl.dsp.send_shortcut` and polls `GET /kpi` for 2 s for the Layer. Focus can't be read, so after each miss it moves focus on, for a full lap of the rail's 17 controls. When `send_shortcut` never reaches Parking it focuses the HUD and repeats with `wtype`; if Hyprland won't focus the HUD, it FAILs rather than type into another window. The line says which path worked and FAILs only if both did not. The Surface State is put back with `POST /filter` either way (also after a failed POST, which the Writer may still have applied), and its own line checks that `/kpi` shows it back.

It exits 1 if any line FAILed. Cancelled with Ctrl-C or SIGTERM, or cut off by a dropped SSH session (SIGHUP), it stops the HUD unit it has running and puts back a Surface State the keyboard check changed. `jq`, `grim` and `wtype` come from `packages`.

## Testing

```bash
omarchy/test/run.sh   # offline; needs bats-core
docker run --rm -v "$PWD:/src:ro" archlinux:latest bash /src/omarchy/test/container.sh   # needs the network
```

`run.sh` runs the offline suites, among them:

- **Theme engine** (`theme-engine.bats`): each test gets a throwaway `$HOME` laid out like the VM's `arch` user, with the stand-ins on `PATH` and `OMARCHY_THEME_WAIT=1`. It checks that a switch writes `current/theme/colors.toml` and `theme.name`, that the hook at the exact path runs, that stderr has no `command not found`, and that every vendored theme switches with nothing on stderr. Two tests run the engine with our own hook in place, once with a Writer that answers and once with none, as at first boot.
- **The theme-set hook** (`theme-hook.bats`): `hooks/theme-set` with the real `curl`, sent to a throwaway server on a free loopback port instead of 8787 (`serve` in `helpers.bash`), and a fake `logger`. It checks the logged line and the exit status for a 200, a 500, a refused connection and the 2 s timeout, and that the hook asks only once.
- **setup.sh** (`setup.bats`): runs `setup.sh` as a black box against a throwaway `OMARCHY_ROOT`, with fake `pacman`, `systemctl`, `loginctl`, `runuser`, `chown`, `id`, `uname`, `reboot` and `df` that only record their calls (`setup-helpers.bash`); the fake `systemctl` also remembers which units it started, for `is-active`. It checks the files written, the calls made, the rerun and restart rules and the final line.
- **The exact step** (`exact-build.bats`): `exact-build.sh` with a fake `git` and a fake `bun` whose `exact.mjs linux` writes a binary holding its trust and a desktop entry, as Exact's build does at the pin. It checks the fresh checkout, the move to the pin, the refusal of local edits, `exact setup`, the production copy and its `Exec=`, and that the dev build comes after the copy.
- **Idle check** (`idle-check.bats`): `omarchy-idle-check` with a fake `ss` and file times set back, and a real `flock` holding a throwaway setup lock for a running `setup.sh`.
- **Window check** (`hud-window-check.bats`): `hud-window-check` with fake `hyprctl`, `systemctl`, `systemd-run`, `journalctl`, `curl`, `wtype`, `grim`, `ps`, `sleep` and `date` that keep state: `hyprctl`'s dispatches change what `clients -j` reports, starting a HUD unit maps its window, a fake HUD turns Tab and Space into Surface State changes on a fake Writer (`curl`), and `sleep` is instant, moving the clock that `date` reads. A script named `Hyprland` stands in for the live compositor's PID. It checks the session it finds, the clean start, every PASS line for both painters, the vello unit, the FAIL lines for an unmapped window, a panic, an unreadable journal, a dead unit and an ignored resize, that a failed shot skips nothing and fails no line, a rejected dispatch, a window that stays floating, a unit that fails to start, each keyboard path (also with the HUD's change reaching the Writer late, with the Writer refusing the YouBike start or losing its reply, and with the HUD unfocusable), that the Surface State is restored, and that a window address that isn't hex never reaches a Lua dispatch, that an inherited `HYPRLAND_INSTANCE_SIGNATURE` and `WAYLAND_DISPLAY` are ignored, and that a cancelled run cleans up.
- **Gate report** (`gate-report.bats`): `gate-report.sh` with fake `vulkaninfo`, `hyprctl` (only the live instance answers, `-j monitors` apart), `ss`, `systemctl`, `journalctl`, `curl`, `df`, `fc-list`, `bun`, `git` (for the Exact checkout only), Python gate helper, dev-build binary and a canned `hud-window-check`, checking each PASS, FAIL, RECORD and OWNER line, that the monitor checks ask the live Hyprland and not a crashed one's leftover folder, that every check runs, the M3-then-M2 layout, `~/gate.md`, and the exit code.

`container.sh` runs `setup.sh` for real in container mode, twice, as a fresh `arch` user. It fails on a package missing from Arch's official repos (or only in the AUR), on a failed run, if the second run changes anything, on `systemd-analyze verify` errors, if the Lavapipe manifest the Hyprland unit names is missing, if the `theme-set` hook is not installed for `arch`, if `Hyprland --verify-config` rejects our config, or if `sshd -T` does not show the ClientAlive settings. Behind a TLS-intercepting proxy, mount its CA into the container's trust store and pass `-e UV_SYSTEM_CERTS=1`.

The `omarchy` CI workflow runs `shellcheck`, `run.sh` and, as the `setup-container` job, `container.sh`, on every change under `omarchy/` or `tools/shell/`, whose `cleanup.sh` the gate report and the window check source.

## Moving to a new Omarchy commit

1. Copy `bin/omarchy-theme-set`, `bin/omarchy-hook`, `LICENSE` and every `themes/*/colors.toml` from the new commit into `vendor/`, and write its full SHA to `vendor/SOURCE`.
2. Run `omarchy/test/run.sh`. A `command not found` failure names a command the new engine calls: add it to `stand-ins`. The test cannot see calls whose stderr the engine silences, so also diff the `omarchy-*` commands `omarchy-theme-set` calls against `stand-ins` and its header.
3. Re-check the three rules above against the new `omarchy-theme-set` (`OMARCHY_THEME_HEADLESS`, `OMARCHY_THEME_WAIT`, and how `omarchy-hook` finds hooks).
