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
| `gate-report.sh` | The gate report (M4, with M3's and M2's checks as regression lines), run on the VM as `arch`. See [gate-report.sh](#gate-reportsh) below. |
| `capture-evidence.sh` | Packs M4's evidence into `~/m4-evidence.tar.gz`, run on the VM as `arch` after the gate. See [capture-evidence.sh](#capture-evidencesh) below. |
| `bin/hud-window-check` | The M3 window and keyboard check for the HUD, run from the checkout as `arch` (not installed). See [hud-window-check](#hud-window-check) below. |
| `bin/m4-bench` | M4's cold-start, idle and painter measurements on the VM, run from the checkout as `arch` (not installed). See [m4-bench](#m4-bench) below. |
| `bin/live-hyprland` | Finds the live Hyprland's instance signature and Wayland socket for `hud-window-check`, `gate-report.sh` and `m4-bench`, run from the checkout (not installed). `console-wait`, installed alone, keeps its own copy. |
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

Only one run goes at a time: a run that finds another still going (`/run/omarchy-setup.lock`) exits nonzero and changes nothing, telling only its caller and the log, never the console line first boot is watched by. Don't `git checkout` while a run is going: a run whose checkout moved under it fails, at its final check (`OMARCHY-LITE FAILED checkout_moved`) or earlier at the step the move broke, and you rerun it. A second run changes none of the files it manages (it only appends to its log and replaces `last-run.json`): each file is written only when its content differs, and a wrong mode alone is fixed in place. `/var/lib/omarchy-setup/` holds its state: `pending-<group>` marks a changed sshd, Hyprland or `wayvnc` file, or new `arch` groups, whose reload or restart hasn't happened yet (a run failed in between), so the next run does it; `first-boot-done` marks that a run finished; `last-run.json` is the last run's record.

`last-run.json` ([#138](https://github.com/kuangche-james/uncharted-xo/issues/138), decided in [#124](https://github.com/kuangche-james/uncharted-xo/issues/124) Q5) is the rebuild record M4's evidence keeps:

```json
{"commit": "<sha>", "mode": "rerun",
 "started_at": "2026-12-23T01:00:00Z", "ended_at": "2026-12-23T01:01:14Z", "total_s": 74.31,
 "steps": {"start": 0.00, "lock": 0.01, "packages": 9.80, "…": 0.00},
 "free_mib": 11200, "result": "READY"}
```

`mode` is `first_boot` until a run has finished, then `rerun`. `steps` holds each step's seconds, in order, up to the one that failed, counted on the clock since boot, which nothing sets. `free_mib` is what the `exact` step measured in `/home/arch`: `null` if the run didn't get there, couldn't measure it, or ran in container mode. `result` is `READY` or `FAILED <step>`. A run deletes the last record when it starts, so a run that was killed leaves none. A run that can't delete that one for good stops there, `FAILED lock`. A run that can't write the new one, or can't sync it to disk, leaves none too: it does everything else and then ends `OMARCHY-LITE FAILED record`.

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

The gate and bring-up checks a machine can read: M4's ([#137](https://github.com/kuangche-james/uncharted-xo/issues/137), decided in [#126](https://github.com/kuangche-james/uncharted-xo/issues/126)), then M3's ([#93](https://github.com/kuangche-james/uncharted-xo/issues/93), decided in [#82](https://github.com/kuangche-james/uncharted-xo/issues/82)) and M2's ([#48](https://github.com/kuangche-james/uncharted-xo/issues/48), decided in [#39](https://github.com/kuangche-james/uncharted-xo/issues/39)) as regression lines. Over IAP SSH, as `arch`, in the foreground while you watch noVNC:

```bash
~/uncharted-xo/omarchy/gate-report.sh
```

Paste what it prints into the M4 bring-up issue ([#139](https://github.com/kuangche-james/uncharted-xo/issues/139)); it also writes the same block to `~/gate.md` and `~/m4-stage/gate.md`, replacing the last run's (a report it can't save in both makes it exit 1, whatever the gate said). However it ends, also cancelled with Ctrl-C or SIGTERM or cut off by a dropped SSH session (SIGHUP), it puts your saved Surface State and the Console's HUD back, and leaves the theme on `tokyo-night`; what it could not put back, it names on stderr. SIGKILL or a power-off puts nothing back, and after a SIGKILL the check that was running goes on, and can still change the selection and write to `~/m4-stage/`. Start no other run until it has ended; then run `omarchy-theme-set tokyo-night` and `systemctl --user start exact-app`, and pick your District and Layer again. While one run is going, a second one waits 2 seconds for it to end, then says so on stderr, exits 1 and changes nothing ([#169](https://github.com/kuangche-james/uncharted-xo/issues/169)): it would take the first's test selection for yours, and clear its `~/m4-stage/`. After a dropped SSH session the first run can go on for a few minutes, so wait and try again. It runs every check, even after a failure, and prints one Markdown block: the commit, `**Gate: PASS**` or `**Gate: FAIL**`, the gate and bring-up lists (each with the M4 lines first, then `M3 regression` and `M2 regression`), the owner's lines, and each check's raw output folded in `<details>`. It exits 1 if any gate check failed; bring-up checks are recorded only.

- **M4 gate**, in this order, before M3's and M2's checks:
  - `console.service`, `exact-app.service` and `workbench-window.service` active;
  - in `hyprctl -j clients`, one HUD window (`tw.uncharted.taipeipulse`) left of one Workbench window (`chrome-127.0.0.1__-Default`) on the same workspace, neither floating, not overlapping, and as wide as each other to 4 px;
  - the filter and theme steps, each a line: `tokyo-night` with YouBike / All Taipei, the filter to 中正區 and back, `omarchy-theme-set catppuccin-latte` and back to `tokyo-night`. A step passes once the Writer serves the new state (for a theme, `GET /theme` names it and isn't the fallback) and its Surface Commit has a *confirmed* Commit Verdict (`python -m analytics.surface_log wait`; for a *superseded* one, the commit that replaced it must be confirmed instead, and hold the same filter: don't click the HUD while the steps run). A Console already on the first step's theme and filter has no new commit to confirm, so that step only takes its screenshot. Each step then waits 6 s, for the HUD's 5 s `/kpi` poll and both paints, and three save a `grim` screenshot, unless the step has already failed;
  - the Console's HUD, checked at the end of each of those steps, before and after its screenshot, and once more, on a line of its own, 6 s after the end-to-end test and the restored Surface State ([#168](https://github.com/kuangche-james/uncharted-xo/issues/168)): `exact-app` active, still the process it was before the first step, and with its window in `hyprctl -j clients`. The first line that fails names the step the HUD stopped, lost its window or was started again in; the steps after it fail too, unless only the window was lost and it came back. A screenshot that `grim` failed on, or without the HUD up before and after it, is not kept;
  - `python -m analytics.e2e`, its PASS/FAIL lines copied in as printed; then your saved Surface State is put back, with a line of its own;
  - `~/m4-stage/` holds this run's files (below), since the run deletes the last run's first;
  - after M3's and M2's checks, `exact-app.service` is restarted, as `hud-window-check` stops it, and the split must be back within 60 s.
- **M4 bring-up (record only):** `~/.config/omarchy/hooks/theme-set` executable; `workbench.service` with `PYTHONHASHSEED=0`; the end-to-end test's `- RECORD` lines.
- **M4 staging:** `~/m4-stage/` is what `capture-evidence.sh` ([#138](https://github.com/kuangche-james/uncharted-xo/issues/138)) picks up: `screenshots/console-{baseline-tokyo-night,filtered-district,theme-switched}.png`, the end-to-end test's `e2e-district.png`, `e2e-layer-Parking.png` and `e2e-summary.json`, `scripted-window.json` (`started_at` and `ended_at` in UTC, around the filter and theme steps and the end-to-end test, and `alt_theme`) and `gate.md`.
- **M3 gate:** every monitor at scale 1.0 in `hyprctl -j monitors` (a scaled monitor is the known cause of a blurry window); `bun scripts/exact.mjs setup --check --platform linux` in `~/exact` and `bun exact.mjs test linux` (exact-app's smoke test, against the running Writer) in `exact-app/`, each passing on exit 0, with its last line as the detail (the smoke test assumes YouBike and All Taipei, so the report sets that first and then puts your saved Surface State back, pass or fail, with its own "Surface State restored after the smoke test" line; an unreachable Writer FAILs it without running); one line per painter from a headless run of the dev build (`target/host-dev/exact-app-linux`) with `EXACT_SMOKE=1`, `EXACT_PAINTER=cpu` (tiny-skia) or `gpu` (vello), `WAYLAND_DISPLAY` unset and `NODEVICE_SELECT=1`, passing when it exits 0, its `painter:` line names that painter (a vello run that fell back to the CPU fails) and its `boot` line ends `error none`; and the PASS/FAIL lines of [`hud-window-check`](#hud-window-check), copied in as printed.
- **M3 bring-up (record only):** `hud-window-check`'s `- RECORD` lines (time to window, CPU and RSS per painter); `~/exact` at the commit in `exact-app/exact.pin`; at least 5 GiB free in the home folder for the next Exact build, measured in MiB and shown in tenths of a GiB rounded down, as `setup.sh`'s exact step does.
- **Owner:** three `- OWNER` lines only you can judge, ticked in the bring-up issue: the 50/50 split and both painters crisp in noVNC; the live theme switch visibly restyling the HUD and the Workbench's charts; and the `owner-operated` walkthrough responsive.
- **M2 gate:** Lavapipe as `deviceName` in `vulkaninfo --summary`; `Virtual-1` (vkms's output) in `hyprctl monitors` (both this and the scale check ask the live Hyprland that `omarchy/bin/live-hyprland` finds, never `-i 0`, which can be one that crashed, and FAIL naming `$XDG_RUNTIME_DIR/hypr` when there is none, [#107](https://github.com/kuangche-james/uncharted-xo/issues/107)); nothing but `127.0.0.1:5900` listening on port 5900; `hyprland-headless` and `wayvnc` each `active` (`systemctl is-active` exits 0 when any one is, so every line is checked); the Writer's latest `Pulse Snapshot <time>: {origins}` journal line under 2 minutes old with YouBike `live`; and the lines of `python -m analytics.gate` (a live capture in a scratch folder, and both readouts under 100 ms on a synthetic 24h and on the real window; see `docs/architecture/analytics-design.md`).
- **M2 bring-up (record only):** all four user services active; `theme.name` is `tokyo-night`; `GET /theme` answers with `"is_fallback": false`; `df -BG /` size 27–31 GB, with free space recorded for the M3 disk check; at least one `fc-list :lang=zh-tw` font; the setup log's last `OMARCHY-LITE` line is `READY`.

It reads `TAIPEI_PULSE_DATA_DIR` from `/etc/uncharted-xo/pulse.env` when the shell has not set it, puts `~/.cargo/bin` on `PATH` for Exact (an SSH command reads no profile), and never writes `data/` itself; the filter and theme steps, the end-to-end test, the smoke test and the keyboard check change the Surface State through the Writer, which saves it, and it is put back. A helper (`python -m analytics.gate`, `python -m analytics.e2e` or `hud-window-check`) that prints no check lines, or exits non-zero with no FAIL line, FAILs the gate, so a broken venv or script can't pass it silently. Only the tests set `OMARCHY_GATE_PYTHON` (the Python helpers' interpreter), `OMARCHY_PULSE_ENV`, `OMARCHY_SETUP_LOG`, `OMARCHY_EXACT_DIR`, `OMARCHY_HUD_DEV_BINARY` and `OMARCHY_HUD_WINDOW_CHECK`.

A failing monitor line names the monitors it saw, so bring-up ([#49](https://github.com/kuangche-james/uncharted-xo/issues/49)) can tell a wrong name from a missing output. The `stop.sh` proof, the VNC look and the Chromium smoke check are owner lines in the bring-up checklist; the first-invoice check moved to [#68](https://github.com/kuangche-james/uncharted-xo/issues/68).

## capture-evidence.sh

M4's evidence for `docs/evidence/m4/` ([#138](https://github.com/kuangche-james/uncharted-xo/issues/138), decided in [#124](https://github.com/kuangche-james/uncharted-xo/issues/124) and [#125](https://github.com/kuangche-james/uncharted-xo/issues/125)). Over IAP SSH, as `arch`, after the reboot and `gate-report.sh`, with noVNC open for the walkthrough:

```bash
~/uncharted-xo/omarchy/capture-evidence.sh [--no-walkthrough] [--skip-cold-start] [--skip-steady-state] [--skip-painter-bench]
```

In order, it:

1. copies `~/m4-stage/`, and stops if `gate-report.sh` left it incomplete. It only warns when `setup.sh` or the gate last ran on another commit than the checkout's;
2. captures what a rebuilt Console should be: `rebuild.json` (`setup.sh`'s `last-run.json`), `expected/theme.json`, `expected/kpi.json` and `expected/surface_state.json` (on `tokyo-night` and YouBike / All Taipei; it stops if the Console shows anything else, since it never changes it), `packages-pacman.txt` (`pacman -Q`, sorted) and `baseline.json` (the headline versions, the commit, the pins and the disk). Then `analytics.evidence` checks that it can use every file so far;
3. runs `m4-bench cold-start`;
4. asks you to press Enter, waits while you use the Console in noVNC, and ends at your next Enter: the `owner-operated` session. Click a District or Layer at least once, since a session with no Surface Commit fails the evidence. Then it waits 6 s for the last Commit Verdict;
5. runs `m4-bench steady-state`, copies the Surface Log, and runs `m4-bench painter-bench`, last because it stops the Console's HUD (and starts it again);
6. runs `python -m analytics.evidence` and packs `~/m4-evidence/` into `~/m4-evidence.tar.gz`, whose files unpack straight into `docs/evidence/m4/`.

A failure in steps 1 to 3 stops the run, before you spend time on the walkthrough. After it, a failed probe is recorded as `null`, and evidence that fails (a late Commit Verdict, say) is packed all the same, so you can defer it ([#126](https://github.com/kuangche-james/uncharted-xo/issues/126) Q5); the run then names what failed and exits 1. Files `analytics.evidence` can't use are never packed. Each run first clears `~/m4-evidence/` and moves the last tarball to `~/m4-evidence.last.tar.gz`, and a cancelled run leaves no tarball, only the folder. A gate that failed, or a `setup.sh` that ended `FAILED`, is packed as it is recorded, without a word. Only one goes at a time.

`inputs/` in the tarball holds the session windows and the probes' JSON, which `analytics.evidence` takes by flag, so the close-out can run it again with `--bringup` added. A probe that failed leaves `<probe>.failed` there instead; one you skipped leaves nothing. Only the tests set `OMARCHY_M4_BENCH` and `OMARCHY_LAST_RUN`.

## hud-window-check

The M3 window and keyboard checks for the HUD under Hyprland ([#92](https://github.com/kuangche-james/uncharted-xo/issues/92), decided in [#82](https://github.com/kuangche-james/uncharted-xo/issues/82) Q3–Q6 and [#83](https://github.com/kuangche-james/uncharted-xo/issues/83) Q6). The gate report's M3 section ([#93](https://github.com/kuangche-james/uncharted-xo/issues/93)) calls it, copies its PASS/FAIL and RECORD lines in, and later restarts the Console's HUD, which it leaves stopped ([#154](https://github.com/kuangche-james/uncharted-xo/issues/154)). It also runs alone, over IAP SSH as `arch`, while you watch in noVNC:

```bash
~/uncharted-xo/omarchy/bin/hud-window-check
```

- **Session:** it finds `WAYLAND_DISPLAY` and `HYPRLAND_INSTANCE_SIGNATURE` itself, with `omarchy/bin/live-hyprland` (which `gate-report.sh` uses too), ignoring inherited values, which may name a Hyprland that has died; `XDG_RUNTIME_DIR` is kept when set (as `pam_systemd` sets it over SSH) and is `/run/user/<uid>` otherwise. Each instance directory in `$XDG_RUNTIME_DIR/hypr/` holds a `hyprland.lock` with Hyprland's PID and Wayland socket; the live instance is the one whose PID is still a running `Hyprland`, since a crashed Hyprland leaves its directory behind. With none, it prints one FAIL line and starts nothing.
- **Clean start:** it stops `exact-app` and the vello unit `hud-window-check-vello`, clears that unit's failed state, and re-tiles any window left floating, so a rerun after a dropped session or a Spot stop just works.
- **Each painter:** `tiny-skia` through `systemctl --user start exact-app`, on the unit's fixed `WAYLAND_DISPLAY=wayland-1` (Hyprland's first socket, as for `wayvnc`), not the socket the script found; `vello` through `systemd-run --user --unit=hud-window-check-vello` on the same production binary with `EXACT_PAINTER=gpu NODEVICE_SELECT=1`, in `exact-app/` of the checkout the script runs from. On the window mapped to the unit's PID it runs the spike's loop through Lua `hyprctl dispatch`, each naming the window by `address:`: tile, float, 20 resizes 0.2 s apart, re-tile. A dispatch that doesn't answer `ok` is reported on stderr. PASS lines: float, last resize and re-tile took effect in `hyprctl clients -j`, the unit is still active, the window is still mapped to its PID, and the unit's journal since the start has no `panic` (a journal that can't be read FAILs). A failed `grim` shot fails no check. A window that doesn't map within 60 s FAILs that painter's window line, its unit and journal lines still print, and the other painter still runs. Time to window, CPU and RSS are `- RECORD` lines (data for M4). `grim` saves `<painter>-{tiled,floating,after-burst,retiled}.png` to `~/gate-shots/`; they are never posted.
- **Keyboard:** on the tiny-skia window, from the YouBike Layer (a failed POST for that start FAILs the line), it sends Tab then Space with `hl.dsp.send_shortcut` and polls `GET /kpi` for 2 s for the Layer. Focus can't be read, so after each miss it moves focus on, for a full lap of the rail's 17 controls. When `send_shortcut` never reaches Parking it focuses the HUD and repeats with `wtype`; if Hyprland won't focus the HUD, it FAILs rather than type into another window. The line says which path worked and FAILs only if both did not. The Surface State is put back with `POST /filter` either way (also after a failed POST, which the Writer may still have applied), and its own line checks that `/kpi` shows it back.

It exits 1 if any line FAILed. Cancelled with Ctrl-C or SIGTERM, or cut off by a dropped SSH session (SIGHUP), it stops the HUD unit it has running and puts back a Surface State the keyboard check changed. `jq`, `grim` and `wtype` come from `packages`.

## m4-bench

M4's three measurements on the VM ([#135](https://github.com/kuangche-james/uncharted-xo/issues/135), decided in [#125](https://github.com/kuangche-james/uncharted-xo/issues/125) Q1–Q3), for `capture-evidence.sh` ([#138](https://github.com/kuangche-james/uncharted-xo/issues/138)), which hands each to `python -m analytics.evidence`. Run it as `arch`. Each subcommand prints one JSON object on stdout; when it can't measure, it says why on stderr, exits non-zero and prints no JSON.

```bash
~/uncharted-xo/omarchy/bin/m4-bench cold-start                  # after a reboot
~/uncharted-xo/omarchy/bin/m4-bench steady-state [--seconds N]  # the Console idle; 10 s by default
~/uncharted-xo/omarchy/bin/m4-bench painter-bench               # last: it stops the Console's HUD
```

- **`cold-start`** polls nothing: it reads this boot's user journal, `systemd-analyze` and the Surface Log.
  - `boot_to_console_s` runs from the kernel's start to the first Acknowledgement after it, and `services_to_console_s` from the start of `writer.service` (the VM spike's 23.6 s). `systemd_analyze_s` is systemd's own split of the boot; `firmware` and `loader` come before the kernel's start.
  - `milestones_s`, in seconds since the kernel's start: `writer_started`, `writer_first_live_snapshot` (the first `Pulse Snapshot` line with YouBike `live`), `hyprland_socket` (nothing logs it, so this is the time on the socket's file), `exact_app_started`, `workbench_serving` (marimo's `URL:` line, printed as it starts to answer `/health`), `workbench_window_started`, `console_up` and `first_acknowledgement`. Each is the first since boot, so a later restart changes none.
  - It fails when a milestone is missing, naming it, and when a Surface Log line from this boot, before the first Acknowledgement, can't be read (a torn last line is skipped). It also fails when Hyprland or the Writer has restarted since boot (a newer socket, a newer start in the Surface Log), when the clock was set after the Workbench came up, and when an earlier clock change leaves the time of the socket in doubt: reboot and measure again.
- **`steady-state`** reads the six Console units: `writer`, `workbench`, `hyprland-headless`, `wayvnc`, `exact-app` and `workbench-window`.
  - `units` holds each one's `rss_kb` (comparable to M3's), `pss_kb` (a page that processes share, as Chromium's do, counted once) and `cpu_percent`, the average over the sample in percent of one CPU, from its cgroup. `vm` holds the whole VM's `mem_total_kb`, `mem_used_kb` (total less available) and `mem_available_kb`, and `seconds` the sample's real length.
  - Chromium moves itself out of its unit's cgroup into a scope of its own at start, so each unit counts its main process's cgroup as well.
  - It fails when a unit isn't running, or restarts during the sample. Whoever calls it sees to it that the Console is idle.
- **`painter-bench`** starts the production build four times: `tiny-skia` cold and warm, then `vello` cold and warm. Both painters run as the transient unit `m4-bench-hud`, so nothing but the painter differs.
  - Before a cold start it clears `~/.cache/mesa_shader_cache*` and Exact's compiled shaders (`~/.cache/exact/pipelines-*`), and drops the page cache. The rest of `~/.cache/exact` stays, because it holds tools `exact setup` downloaded.
  - Each run gives `window_ms` (from the start to its window in `hyprctl clients -j`, asked every 50 ms, in steps of 10 ms), and `cpu_percent`, `rss_kb` and `pss_kb` 5 s after that. `cpu_percent` is the average since the start.
  - It starts `exact-app.service` again at the end, after a failure, and when cancelled with Ctrl-C, SIGTERM or a dropped SSH session, also when it wasn't running before. The run fails if that HUD doesn't start or shows no window within 60 s. A second run at the same time is refused, but not the gate or `hud-window-check`, which start a HUD too: don't run them together. After a `kill -9`, which nothing can clean up after, run `systemctl --user stop m4-bench-hud; systemctl --user start exact-app`.

`steady-state` and `painter-bench` use `arch`'s passwordless `sudo`, to read each process's memory and to drop the page cache.

## Testing

```bash
(cd analytics && uv sync --locked)   # once: capture-evidence.bats runs analytics.evidence
omarchy/test/run.sh   # offline; needs bats-core
docker run --rm -v "$PWD:/src:ro" archlinux:latest bash /src/omarchy/test/container.sh   # needs the network
```

`run.sh` runs the offline suites, among them:

- **Theme engine** (`theme-engine.bats`): each test gets a throwaway `$HOME` laid out like the VM's `arch` user, with the stand-ins on `PATH` and `OMARCHY_THEME_WAIT=1`. It checks that a switch writes `current/theme/colors.toml` and `theme.name`, that the hook at the exact path runs, that stderr has no `command not found`, and that every vendored theme switches with nothing on stderr. Two tests run the engine with our own hook in place, once with a Writer that answers and once with none, as at first boot.
- **The theme-set hook** (`theme-hook.bats`): `hooks/theme-set` with the real `curl`, sent to a throwaway server on a free loopback port instead of 8787 (`serve` in `helpers.bash`), and a fake `logger`. It checks the logged line and the exit status for a 200, a 500, a refused connection and the 2 s timeout, and that the hook asks only once.
- **setup.sh** (`setup.bats`): runs `setup.sh` as a black box against a throwaway `OMARCHY_ROOT`, with fake `pacman`, `systemctl`, `loginctl`, `runuser`, `chown`, `id`, `uname`, `reboot` and `df` that only record their calls (`setup-helpers.bash`; `pacman` and the Exact build also move the clock in `/proc/uptime` on); the fake `systemctl` also remembers which units it started, for `is-active`. It checks the files written, the calls made, the rerun and restart rules, the final line and `last-run.json`.
- **The exact step** (`exact-build.bats`): `exact-build.sh` with a fake `git` and a fake `bun` whose `exact.mjs linux` writes a binary holding its trust and a desktop entry, as Exact's build does at the pin. It checks the fresh checkout, the move to the pin, the refusal of local edits, `exact setup`, the production copy and its `Exec=`, and that the dev build comes after the copy.
- **Idle check** (`idle-check.bats`): `omarchy-idle-check` with a fake `ss` and file times set back, and a real `flock` holding a throwaway setup lock for a running `setup.sh`.
- **Window check** (`hud-window-check.bats`): `hud-window-check` with fake `hyprctl`, `systemctl`, `systemd-run`, `journalctl`, `curl`, `wtype`, `grim`, `ps`, `sleep` and `date` that keep state: `hyprctl`'s dispatches change what `clients -j` reports, starting a HUD unit maps its window, a fake HUD turns Tab and Space into Surface State changes on a fake Writer (`curl`), and `sleep` is instant, moving the clock that `date` reads. A script named `Hyprland` stands in for the live compositor's PID. It checks the session it finds, the clean start, every PASS line for both painters, the vello unit, the FAIL lines for an unmapped window, a panic, an unreadable journal, a dead unit and an ignored resize, that a failed shot skips nothing and fails no line, a rejected dispatch, a window that stays floating, a unit that fails to start, each keyboard path (also with the HUD's change reaching the Writer late, with the Writer refusing the YouBike start or losing its reply, and with the HUD unfocusable), that the Surface State is restored, and that a window address that isn't hex never reaches a Lua dispatch, that an inherited `HYPRLAND_INSTANCE_SIGNATURE` and `WAYLAND_DISPLAY` are ignored, and that a cancelled run cleans up.
- **Benchmarks** (`m4-bench.bats`): `m4-bench` with fake `journalctl`, `systemd-analyze`, `systemctl`, `systemd-run`, `hyprctl`, `sudo`, `sync`, `sleep` and `date`, and a throwaway `/proc` and cgroup folder (`OMARCHY_ROOT`, which only the tests set). The fake HUD maps its window later the more caches were cleared, and `sleep` is instant, moving `/proc/uptime` on and `date`'s wall clock back, which no measurement may follow. It checks each number against a boot, an idle Console and a HUD made up by hand, with a clock set at different moments of the boot, every failure's message and lack of JSON, and that `exact-app` runs again after each way out, INT, TERM and HUP included.
- **Gate report** (`gate-report.bats`): `gate-report.sh` with fake `vulkaninfo`, `hyprctl` (only the live instance answers, `-j monitors` apart), `ss`, `systemctl`, `journalctl`, `curl`, `df`, `fc-list`, `bun`, `git` (for the Exact checkout only), `omarchy-theme-set`, `grim`, `sleep` and `date`, the Python helpers (`analytics.gate`, `analytics.e2e` and `analytics.surface_log`), the dev-build binary and a canned `hud-window-check`. The fakes keep state (the fake Writer's Surface State, commits and theme, and whether the HUD runs, has its window or was restarted, also from a chosen call on), `sleep` is instant, moving the clock that `date` reads, and one call log shows the order. They check each PASS, FAIL, RECORD and OWNER line, that the monitor checks ask the live Hyprland and not a crashed one's leftover folder, that every check runs, in the order M4, M3, M2, Console restore, that each screenshot comes after a *confirmed* verdict and 6 s, `~/gate.md` and `~/m4-stage/`, what a cancelled run puts back, that a second run started during the first refuses and changes nothing, also after the first got a hang-up, that a run killed with SIGKILL doesn't block the next one, and the exit code.
- **Evidence capture** (`capture-evidence.bats`): `capture-evidence.sh` with fake `pacman`, `curl` (the Writer), `uname`, `rustc`, `cargo`, `df`, `sleep` and `m4-bench`, and the real `python -m analytics.evidence`. It checks the unpacked tarball, each thing that stops the run, what is packed after a failed probe or a late Commit Verdict, and a cancelled run; the walkthrough runs on a pseudo-terminal, with a filter that is acknowledged only during the 6 s wait.

`container.sh` runs `setup.sh` for real in container mode, twice, as a fresh `arch` user. It fails on a package missing from Arch's official repos (or only in the AUR), on a failed run, if a run leaves no `last-run.json` that `arch` can read, if the second run changes anything else, on `systemd-analyze verify` errors, if the Lavapipe manifest the Hyprland unit names is missing, if the `theme-set` hook is not installed for `arch`, if `Hyprland --verify-config` rejects our config, or if `sshd -T` does not show the ClientAlive settings. Behind a TLS-intercepting proxy, mount its CA into the container's trust store and pass `-e UV_SYSTEM_CERTS=1`.

The `omarchy` CI workflow runs `shellcheck`, `run.sh` and, as the `setup-container` job, `container.sh`, on every change under `omarchy/` or `tools/shell/`, whose `cleanup.sh` the gate report, the evidence capture, the window check and `m4-bench` source, and on every change under `analytics/`.

## Moving to a new Omarchy commit

1. Copy `bin/omarchy-theme-set`, `bin/omarchy-hook`, `LICENSE` and every `themes/*/colors.toml` from the new commit into `vendor/`, and write its full SHA to `vendor/SOURCE`.
2. Run `omarchy/test/run.sh`. A `command not found` failure names a command the new engine calls: add it to `stand-ins`. The test cannot see calls whose stderr the engine silences, so also diff the `omarchy-*` commands `omarchy-theme-set` calls against `stand-ins` and its header.
3. Re-check the three rules above against the new `omarchy-theme-set` (`OMARCHY_THEME_HEADLESS`, `OMARCHY_THEME_WAIT`, and how `omarchy-hook` finds hooks).
