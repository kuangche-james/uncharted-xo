# omarchy

Omarchy-Lite: what turns `arch-base-xo` into the headless desktop. `setup.sh` does it ([#46](https://github.com/kuangche-james/uncharted-xo/issues/46); decided in [#38](https://github.com/kuangche-james/uncharted-xo/issues/38)), using Omarchy's vendored theme engine ([#45](https://github.com/kuangche-james/uncharted-xo/issues/45)). Background: [docs/research/omarchy-headless-wayland.md](../docs/research/omarchy-headless-wayland.md).

| Path | What it is |
| --- | --- |
| `vendor/` | Omarchy's theme engine, copied unchanged from the commit in `vendor/SOURCE` (the full SHA, our only file here): `bin/omarchy-theme-set`, `bin/omarchy-hook`, each theme's `colors.toml` (24 themes), and Omarchy's `LICENSE` (MIT). Nothing else from Omarchy. |
| `setup.sh` | The one idempotent setup script, run as root. See [setup.sh](#setupsh) below. |
| `packages` | The Arch packages `setup.sh` installs, one per line. All must be in Arch's official repos. |
| `stand-ins` | The 28 Omarchy commands the engine calls with stderr showing, which Omarchy-Lite leaves out. `setup.sh` links each to `/usr/bin/true` in `/usr/local/bin`, so a theme switch prints nothing on stderr. Three more calls the engine silences stay unstubbed; the file's header names them. |
| `user/` | `arch`'s four user services, installed in `~arch/.config/systemd/user/`. |
| `system/`, `bin/omarchy-idle-check` | The idle poweroff timer and its check, installed in `/etc/systemd/system/` and `/usr/local/bin/`. |
| `config/` | Our Hyprland config (`hypr/hyprland.lua`), the shared env file (`pulse.env`) and its login-shell loader (`profile.sh`), and the sshd ClientAlive drop-in. |
| `gate-report.sh` | The M2 gate report, run on the VM as `arch`. See [gate-report.sh](#gate-reportsh) below. |
| `test/` | Offline bats tests (`run.sh`) and the Arch container check (`container.sh`). |

## Why a vendored copy

The `omarchy` package hard-depends on `sddm`, Quickshell, `uwsm`, PipeWire and, on x86_64, the Limine boot stack, so Omarchy-Lite copies only the two scripts and the themes ([#31](https://github.com/kuangche-james/uncharted-xo/issues/31), decided in [#35](https://github.com/kuangche-james/uncharted-xo/issues/35)). On the VM (from #46) the scripts go in `/usr/local/bin`, the themes in `~arch/.config/omarchy/themes/<name>/colors.toml`, and `OMARCHY_PATH` stays unset. Only `colors.toml` is staged, which is all `analytics/src/analytics/theme.py` reads. Hyprland's border colors are fixed to Tokyo Night's in our own Hyprland config (`config/hypr/hyprland.lua`), not themed.

## Engine rules

Anything that calls `omarchy-theme-set` (scripts, systemd units, `setup.sh`) must follow these:

- **Never set `OMARCHY_THEME_HEADLESS=1`.** It skips the `theme-set` hook, so the Surfaces never reload. `OMARCHY_THEME_OFFLINE=1` does the same and is banned too.
- **Set `OMARCHY_THEME_WAIT=1` for non-terminal callers.** Without a terminal, the engine runs the hook in the background and returns first, and a systemd unit may kill the hook when it ends.
- **The hook path is exactly `~/.config/omarchy/hooks/theme-set` or a file in `~/.config/omarchy/hooks/theme-set.d/` (except `*.sample`).** A `theme-set*` glob does not work: `theme-set-foo` never runs.

The test enforces the first rule by refusing either variable anywhere under `omarchy/` outside `omarchy/vendor/`, `omarchy/test/` and Markdown.

## setup.sh

cloud-init runs it once at first boot (see `infra/gcp/README.md`). To move the VM to new code, over SSH:

```bash
cd ~/uncharted-xo && git fetch && git checkout --detach <commit> && sudo bash omarchy/setup.sh
```

It logs to `/var/log/omarchy-setup.log` and ends with one serial-console line: `OMARCHY-LITE READY <commit>`, or `OMARCHY-LITE FAILED <step>` and a nonzero exit. In order, it:

1. installs `packages` with `pacman -Syu --needed`, then runs `uv sync --locked` in `analytics/` as `arch`;
2. installs the theme engine (above) and, only if `~/.local/state/omarchy/current/theme.name` is missing, runs `OMARCHY_THEME_WAIT=1 omarchy-theme-set tokyo-night` as `arch`, so the Writer starts with a real `colors.toml`;
3. writes the shared env file `/etc/uncharted-xo/pulse.env` (`TAIPEI_PULSE_DATA_DIR=/home/arch/uncharted-xo/data`), loaded by the Writer and Workbench units and, through `/etc/profile.d/uncharted-xo.sh`, by login shells;
4. adds the sshd drop-in (`ClientAliveInterval 60`, `ClientAliveCountMax 3`) and the idle poweroff timer: every minute, `omarchy-idle-check` powers the VM off once no ESTABLISHED connection on port 22 has been seen for 60 minutes ([#28](https://github.com/kuangche-james/uncharted-xo/issues/28)); then it loads `vkms` now and at every boot (`/etc/modules-load.d/vkms.conf`; with a new kernel's modules missing, at the reboot in step 7), enables `seatd`, and puts `arch` in the `seat` and `video` groups (see [Hyprland's display](#hyprlands-display));
5. turns on linger for `arch` and enables four user services (if step 4 added the groups while `arch`'s user manager was running, it restarts that manager first, after a `WARNING` that the VNC session will drop, since a running manager keeps its old groups), each with `Restart=on-failure`: `writer` (`poller --serve`), `hyprland-headless` (`Hyprland` itself under systemd, `LIBSEAT_BACKEND=seatd`, monitor `Virtual-1`), `wayvnc` (`127.0.0.1:5900`, after Hyprland and stopped with it) and `workbench` (`marimo run … --host 127.0.0.1 --port 2718 --headless`). Check them with `systemctl --user status` and `journalctl --user` as `arch`;
6. restarts the Writer and the Workbench, always. Hyprland and `wayvnc` restart only when their unit or config changed, after a `WARNING` that the VNC session will drop, if they are running; otherwise they are only started. `wayvnc` is also wanted by Hyprland, so it comes back whenever Hyprland restarts;
7. if a kernel upgrade left the running kernel without its modules, reboots after the `READY` line (`… (rebooting into new kernel)`), but only at first boot: no terminal, and no earlier run finished. Otherwise it only warns you to reboot.

Only one run goes at a time: a run that finds another still going (`/run/omarchy-setup.lock`) exits nonzero and changes nothing, telling only its caller and the log, never the console line first boot is watched by. Don't `git checkout` while a run is going: a run whose checkout moved under it fails, at its final check (`OMARCHY-LITE FAILED checkout_moved`) or earlier at the step the move broke, and you rerun it. A second run changes none of the files it manages (it only appends to its log): each file is written only when its content differs, and a wrong mode alone is fixed in place. `/var/lib/omarchy-setup/` holds its state: `pending-<group>` marks a changed sshd, Hyprland or `wayvnc` file, or new `arch` groups, whose reload or restart hasn't happened yet (a run failed in between), so the next run does it; `first-boot-done` marks that a run finished.

`OMARCHY_ROOT=<dir>` prefixes the paths `setup.sh` writes itself. It is not a sandbox: `pacman`, `uv`, `omarchy-theme-set`, `systemctl` and the rest still act on the host, so only the offline tests use it, with all of those faked. `OMARCHY_CONTAINER=1` is container mode: it writes every file and adds the groups, but skips systemd, linger, `modprobe`, sshd reload and reboot.

## Hyprland's display

The GCE VM has no GPU and no `/dev/dri`, and Hyprland can't start without a DRM device ([#65](https://github.com/kuangche-james/uncharted-xo/issues/65)). Three things make it start, each shown to be needed on the VM's own kernel (`7.3.8-arch1-1`, under QEMU) with Hyprland 0.57.2 and Aquamarine 0.16.0:

- **`vkms`**, the kernel's virtual KMS driver, gives `/dev/dri/card0` with one always-connected output, `Virtual-1` (1920x1080). Aquamarine builds its buffer allocator from a DRM device; its headless backend has none, so without vkms it stops with `Cannot open backend: no allocator available` (Hyprland: `CBackend::create() failed!`). `AQ_NO_KMS_REQUIREMENT` is gone from Aquamarine and does nothing.
- **`seatd`** gives the seat. A lingering user unit has no logind session, so libseat's logind backend fails (`Could not get primary session for user`). `LIBSEAT_BACKEND=seatd` in the unit skips that attempt. `arch` is in the `seat` group for seatd's socket. A real logind session would need an autologin on a virtual console (a getty override and a PAM login), which ties Hyprland to a console login and is more to keep idempotent; seatd is one packaged daemon and leaves the units as they are.
- **The `video` group.** vkms has no render node, so Hyprland's renderer opens `/dev/dri/card0` itself (`root:video`, mode 660) and otherwise aborts with `Couldn't open a gbm fd`.

Mesa renders Hyprland on the CPU (llvmpipe, through GBM on vkms); Vulkan clients still get Lavapipe. A new group reaches `arch`'s services only when its user manager restarts, which `setup.sh` does once (or a reboot does).

## gate-report.sh

The M2 gate and bring-up checks a machine can read ([#48](https://github.com/kuangche-james/uncharted-xo/issues/48), decided in [#39](https://github.com/kuangche-james/uncharted-xo/issues/39)). Over IAP SSH, as `arch`:

```bash
~/uncharted-xo/omarchy/gate-report.sh
```

Paste what it prints into the M2 bring-up issue. It runs every check, even after a failure, and prints one Markdown block: the commit, `**Gate: PASS**` or `**Gate: FAIL**`, a PASS/FAIL line per check, and each check's raw output folded in `<details>`. It exits 1 if any gate check failed; bring-up checks are recorded only.

- **Gate:** Lavapipe as `deviceName` in `vulkaninfo --summary`; `Virtual-1` (vkms's output) in `hyprctl monitors` (with `-i 0` when the shell has no `HYPRLAND_INSTANCE_SIGNATURE`, as over SSH); nothing but `127.0.0.1:5900` listening on port 5900; `hyprland-headless` and `wayvnc` each `active` (`systemctl is-active` exits 0 when any one is, so every line is checked); the Writer's latest `Pulse Snapshot <time>: {origins}` journal line under 2 minutes old with YouBike `live`; and the lines of `python -m analytics.gate` (a live capture in a scratch folder, and both readouts under 100 ms on a synthetic 24h and on the real window; see `docs/architecture/analytics-design.md`).
- **Bring-up (record only):** all four user services active; `theme.name` is `tokyo-night`; `GET /theme` answers with `"is_fallback": false`; `df -BG /` size 27–31 GB, with free space recorded for the M3 disk check; at least one `fc-list :lang=zh-tw` font; the setup log's last `OMARCHY-LITE` line is `READY`.

It reads `TAIPEI_PULSE_DATA_DIR` from `/etc/uncharted-xo/pulse.env` when the shell has not set it, and never writes `data/`. A Python helper that prints no check lines FAILs the gate, so a broken venv can't pass it silently. Only the tests set `OMARCHY_GATE_PYTHON` (the helper's interpreter), `OMARCHY_PULSE_ENV` and `OMARCHY_SETUP_LOG`.

A failing monitor line names the monitors it saw, so bring-up ([#49](https://github.com/kuangche-james/uncharted-xo/issues/49)) can tell a wrong name from a missing output. The `stop.sh` proof, the VNC look and the Chromium smoke check are owner lines in the bring-up checklist; the first-invoice check moved to [#68](https://github.com/kuangche-james/uncharted-xo/issues/68).

## Testing

```bash
omarchy/test/run.sh   # offline; needs bats-core
docker run --rm -v "$PWD:/src:ro" archlinux:latest bash /src/omarchy/test/container.sh   # needs the network
```

`run.sh` runs four offline suites:

- **Theme engine** (`theme-engine.bats`): each test gets a throwaway `$HOME` laid out like the VM's `arch` user, with the stand-ins on `PATH` and `OMARCHY_THEME_WAIT=1`. It checks that a switch writes `current/theme/colors.toml` and `theme.name`, that the hook at the exact path runs, that stderr has no `command not found`, and that every vendored theme switches with nothing on stderr.
- **setup.sh** (`setup.bats`): runs `setup.sh` as a black box against a throwaway `OMARCHY_ROOT`, with fake `pacman`, `systemctl`, `loginctl`, `runuser`, `chown`, `id`, `uname` and `reboot` that only record their calls (`setup-helpers.bash`); the fake `systemctl` also remembers which units it started, for `is-active`. It checks the files written, the calls made, the rerun and restart rules and the final line.
- **Idle check** (`idle-check.bats`): `omarchy-idle-check` with a fake `ss` and file times set back.
- **Gate report** (`gate-report.bats`): `gate-report.sh` with fake `vulkaninfo`, `hyprctl`, `ss`, `systemctl`, `journalctl`, `curl`, `df`, `fc-list` and Python gate helper, checking each PASS and FAIL line, that every check runs, and the exit code.

`container.sh` runs `setup.sh` for real in container mode, twice, as a fresh `arch` user. It fails on a package missing from Arch's official repos (or only in the AUR), on a failed run, if the second run changes anything, on `systemd-analyze verify` errors, if the Lavapipe manifest the Hyprland unit names is missing, if `Hyprland --verify-config` rejects our config, or if `sshd -T` does not show the ClientAlive settings. Behind a TLS-intercepting proxy, mount its CA into the container's trust store and pass `-e UV_SYSTEM_CERTS=1`.

The `omarchy` CI workflow runs `shellcheck`, `run.sh` and, as the `setup-container` job, `container.sh`, on every change under `omarchy/`.

## Moving to a new Omarchy commit

1. Copy `bin/omarchy-theme-set`, `bin/omarchy-hook`, `LICENSE` and every `themes/*/colors.toml` from the new commit into `vendor/`, and write its full SHA to `vendor/SOURCE`.
2. Run `omarchy/test/run.sh`. A `command not found` failure names a command the new engine calls: add it to `stand-ins`. The test cannot see calls whose stderr the engine silences, so also diff the `omarchy-*` commands `omarchy-theme-set` calls against `stand-ins` and its header.
3. Re-check the three rules above against the new `omarchy-theme-set` (`OMARCHY_THEME_HEADLESS`, `OMARCHY_THEME_WAIT`, and how `omarchy-hook` finds hooks).
