# Research Note: Running Omarchy's Theme Engine Without the Full Omarchy Install

> **Superseded where it differs from the code.** This is the research as done on 2026-12-07, kept as written. What was built is in `omarchy/vendor/`, `omarchy/setup.sh` and `omarchy/README.md` (themes under `~arch/.config/omarchy/themes/`, `OMARCHY_PATH` unset; Hyprland on `vkms`, not `AQ_NO_KMS_REQUIREMENT=1`, per [#65](https://github.com/kuangche-james/uncharted-xo/issues/65)).

> **Scope:** Can `omarchy-theme-set`, the staging of `colors.toml` into `~/.local/state/omarchy/current/theme/`, and the `~/.config/omarchy/hooks/theme-set` hook run on the headless Omarchy-Lite VM (Arch, Hyprland with `AQ_NO_KMS_REQUIREMENT=1`, Lavapipe, loopback `wayvnc`) without installing Omarchy? This note answers [#31](https://github.com/kuangche-james/uncharted-xo/issues/31) for [M2 deliverable 4](../poc-plan.md#milestone-2-gcp-spot-vm--headless-omarchy-lite-desktop).
>
> **Pinned sources:** `basecamp/omarchy@a5874a3` (`a5874a35ffd4c5ce111ed113776f858789504d98`, `main` on 2026-12-07) and `omacom-io/omarchy-pkgs@e557477` (`e557477a1753f0a0d4f506f344e3e25ddfa808f9`). [omarchy-headless-wayland.md](omarchy-headless-wayland.md) verified against `55c7264`. `a5874a3` is 35 commits later. Between the two, `bin/omarchy-theme-set`, `bin/omarchy-hook`, `bin/omarchy-theme-set-templates`, `bin/omarchy-theme-color`, `themes/` and `default/themed/` did not change. Only `bin/omarchy-shell` (1 line) and `bin/omarchy-theme-bg-boot-intro` changed, and neither is on the minimal path.

---

## 1. Answer

**Yes, by copying files from a pinned commit, not with Omarchy's installer.** `omarchy-theme-set` is a plain Bash script without `set -e`. Every app retint it starts runs as a separate command, and a failed one only goes into a "Theme retint failed" list. A missing command never stops the script and never changes its exit status. Two scripts plus a theme folder that holds a `colors.toml` are enough to stage the theme, write `theme.name`, and run the `theme-set` hook.

One trap: **`OMARCHY_THEME_HEADLESS=1` skips the hook entirely** (§4). The VM must run `omarchy-theme-set` in its normal mode.

The `omarchy` pacman package cannot be installed partly. It hard-depends on `sddm`, `quickshell`, `uwsm`, `pipewire`, `omarchy-settings` and, on x86_64, the `omarchy-boot` (Limine) bootloader stack (§6).

---

## 2. What `omarchy-theme-set` does, in order

From [`bin/omarchy-theme-set`](https://github.com/basecamp/omarchy/blob/a5874a35ffd4c5ce111ed113776f858789504d98/bin/omarchy-theme-set):

1. **Resolve the theme.** It looks for `$OMARCHY_PATH/themes/<name>` (L24) or `~/.config/omarchy/themes/<name>`. If neither exists it prints `Theme '<name>' does not exist` and exits 1 (L398). If `OMARCHY_PATH` is unset, the built-in path becomes `/themes`, so only user themes are found.
2. **Take a lock** with `flock` on `${XDG_RUNTIME_DIR:-/tmp}/omarchy-theme-set.lock`.
3. **Stage** into `~/.local/state/omarchy/current/next-theme`. It copies the built-in theme, overlays the user theme, and copies backgrounds from `/usr/share/omarchy/themes/<name>/backgrounds` if that folder exists. It derives `colors.toml` from `alacritty.toml` if needed. If the theme has no background, it calls `omarchy-theme-bg-generate || true` (L449), which needs ImageMagick.
4. **Render templates** with `omarchy-theme-set-templates` (L503). This reads `$OMARCHY_PATH/default/themed/*.tpl` and `~/.config/omarchy/themed/*.tpl`, parses colors through `omarchy-theme-color`, then calls `omarchy-theme-set-glass`.
5. **Swap** with `rm -rf current/theme` then `mv next-theme current/theme` (L512–513), write `theme.generation`, then write `theme.name` (L524).
6. **Tell the desktop shell.** In headless mode it only links the background and runs `omarchy-theme-set-icons || true`. Otherwise it calls `omarchy-shell` (Quickshell IPC, wrapped in `timeout 2` and `|| true`) and `owe` for wallpaper transitions. It then releases the lock (L547).
7. **Retint, non-headless only** (L640). It runs `visible_theme_commands` in parallel and waits for them. Those are `omarchy-theme-set-icons`, `-restart-terminal`, `-theme-set-foot`, `-tmux`, `-restart-btop`, `-opencode`, `-helix`, `-theme-set-hunk`, `-tiny`, plus `omarchy-restart-hyprctl` when no intro video plays.
8. **Run `apply_other_theme_commands`, non-headless only.** This runs `other_theme_commands` in parallel (`-gnome`, `-qt`, `-pi`, `-claude`, `-hermes`, `-t3code`, `-herdr-app`, `-browser`, `-splash`, `-vscode`, `-obsidian`, `-retroarch`, `-keyboard`, `-fcitx5`). Then it runs **`omarchy-hook theme-set "$THEME_NAME" >/dev/null`** (L631) and reports failed retints.
9. **Run `setsid omarchy-theme-set-herdr-machines`** in the background, non-headless only (L661).

Note: current Omarchy does **not** restart or signal waybar, mako or swayosd. None of the theme-set commands mention them, and their restart scripts no longer exist in `bin/`. The Quickshell desktop shell (`omarchy-shell`) replaced them.

---

## 3. Dependencies and what happens when each is missing

`run_parallel` (L46–58) starts each command as `"$command" &` and `wait`s for it. A missing command exits 127 and is added to `FAILED_THEME_COMMANDS`. The theme switch still exits 0. The other calls are guarded with `|| true`, `2>/dev/null` or `timeout`.

| Dependency | Used for | When missing |
| :--- | :--- | :--- |
| `$OMARCHY_PATH` (normally `/usr/share/omarchy`, set by `default/bash/env-bootstrap`) | Built-in `themes/` and `default/themed/` templates | Built-in themes are not found. User themes in `~/.config/omarchy/themes/` still work. No templates are rendered. |
| `omarchy-theme-set-templates` (+ `omarchy-theme-color`, `omarchy-theme-set-glass`) | Generates `hyprland.lua`, `btop.theme`, `shell.toml` and the other files from `.tpl` | Prints "command not found" and continues. Only `colors.toml` and the theme's own files are staged, which is all `analytics/src/analytics/theme.py` reads. |
| `omarchy-theme-bg-generate` (+ `magick`) | Draws `backgrounds/omarchy.png` for themes without stills | Guarded with `\|\| true`. There is then no background to link. |
| `omarchy-notification-send`, `omarchy-i18n` | "No background" notice and failure notifications | Prints "command not found" and continues. |
| `omarchy-shell` → `qs` (Quickshell), `owe` | Bar and wallpaper palette, transitions, intros | `timeout 2 … \|\| true` and `2>/dev/null`. Silent. |
| `hyprctl`, `jq` | Intro check (`hyprctl -j getoption animations:enabled`), `omarchy-restart-hyprctl` | The intro is skipped. `omarchy-restart-hyprctl` itself ends `hyprctl … reload \|\| true`. With headless Hyprland running, a reload only re-reads Hyprland's own config. |
| The 23 retint scripts in §2 steps 7–8 | App configs: terminals, GTK (`gsettings`, needs a user D-Bus session), browser policy (writes a root-owned policy through sudo or pkexec), boot splash (sudoers rule), keyboard RGB, editors | Each exits 127. Combined with `omarchy-theme-set-icons`, that makes the 24 commands listed in `Theme retint failed: …` on stderr. Exit status stays 0. |
| `omarchy-theme-bg-cache`, `omarchy-theme-set-herdr-machines` | Background thumbnails, herdr SSH mirroring | Output goes to `/dev/null` or to `theme-set-herdr-machines.log`. Silent. |
| `flock` (util-linux), `find`, `sed`, `base64`, `mktemp` | Locking and staging | Required. All are in Arch `base`. |

**Executed check.** I copied only `omarchy-theme-set` and `omarchy-hook` into an empty `bin/`, with `OMARCHY_PATH` unset, a throwaway `$HOME`, and `tokyo-night/colors.toml` under `~/.config/omarchy/themes/`. No Hyprland, Quickshell or Omarchy apps were present. Then I ran `env -i HOME=… PATH=bin:/usr/bin:/bin OMARCHY_THEME_WAIT=1 omarchy-theme-set tokyo-night`. Result:
- exit status 0 in 0.05 s;
- `current/theme/colors.toml`, `theme.name` (`tokyo-night`) and `theme.generation` were written;
- the `theme-set` hook ran with `$1=tokyo-night`;
- stderr showed 28 "command not found" lines and one `Theme retint failed:` line naming 24 commands.

The other scenarios below (headless mode, detached mode, failing hooks) come from reading the source. A sandbox permission rule blocked running them.

---

## 4. Do hooks still run when part of the theme switch fails?

- **Yes, after any retint failure.** Retint failures are only collected. `omarchy-hook theme-set` runs unconditionally after `other_theme_commands` (L631), and a later theme switch does not cancel it either ("its hook still runs", per `docs/theming.md`).
- **No in headless mode.** `OMARCHY_THEME_HEADLESS=1` or `OMARCHY_THEME_OFFLINE=1` (L388) skips the whole block at L640, including the hook. Omarchy uses headless mode only for ISO/chroot first-theme seeding (`install/user/theme.sh`, `omarchy-upgrade-to-quattro`). **The Omarchy-Lite VM must not set it.**
- **Detached by default when not on a terminal.** When stdin is not a TTY and `OMARCHY_THEME_WAIT` is not `1` (L653), the second batch and the hook run in a background subshell, and `omarchy-theme-set` returns before the hook runs (L657). Two consequences:
  - A systemd oneshot or a test script that calls `omarchy-theme-set` must set `OMARCHY_THEME_WAIT=1`, or systemd may kill the hook when the unit ends.
  - A scripted M4 check must otherwise poll `/theme` instead of reading it right away.
- **`omarchy-hook` behaviour** ([`bin/omarchy-hook`](https://github.com/basecamp/omarchy/blob/a5874a35ffd4c5ce111ed113776f858789504d98/bin/omarchy-hook)). It uses `set -e`, but each hook runs as `bash "$hook" "$@" || echo "Hook failed: …"`, so one failing hook does not stop the rest.
  - It runs exactly `~/.config/omarchy/hooks/theme-set`, then every file in `~/.config/omarchy/hooks/theme-set.d/` except `*.sample`. No exec bit is needed.
  - **It does not match a `theme-set*` glob.** A file named `theme-set-foo` is never run. Omarchy's own `docs/theming.md` and this repo's earlier note say `theme-set*`, but the code does not.
  - `omarchy-theme-set` sends the hook's stdout, including the `Hook failed:` message, to `/dev/null`. **A failing hook is silent unless it writes to stderr.** stderr goes to the caller's terminal in wait mode, or to `~/.local/state/omarchy/theme-set.log` in detached mode.

---

## 5. GPU, seat, or display manager

`omarchy-theme-set` and `omarchy-hook` need none of them. Every step that touches the desktop is optional and guarded (§3): Quickshell IPC, `owe` wallpaper and video, `hyprctl` reload. Running outside the Hyprland session (for example over IAP SSH) also works: the lock falls back to `/tmp`, and `omarchy-restart-hyprctl` targets `--instance 0` when `HYPRLAND_INSTANCE_SIGNATURE` is unset.

The things that do assume a real desktop are optional retints and the package's dependencies, not the theme engine:
- `omarchy-theme-set-gnome` needs a user D-Bus session.
- `omarchy-theme-set-browser` and `omarchy-theme-set-splash` need sudo or pkexec.
- The `omarchy` package pulls in `sddm`, a display manager.

---

## 6. Why not Omarchy's installer or package

- **Layout** ([`docs/file-layout.md`](https://github.com/basecamp/omarchy/blob/a5874a35ffd4c5ce111ed113776f858789504d98/docs/file-layout.md)). Omarchy ships as two pacman packages from `pkgs.omarchy.org`, built in `omarchy-pkgs`:
  - `omarchy` holds `bin/` → `/usr/bin/omarchy-*`, plus `install/`, `themes/` and `shell/` under `/usr/share/omarchy`.
  - `omarchy-settings` holds `/etc/skel`, `/etc` drop-ins, the mkinitcpio, Limine, snapper and Plymouth configs, and fonts.
  - The ISO pacstraps `install/omarchy-base.packages`, and `omarchy-provision-user` finalizes `$HOME`.
- **Hard dependencies** ([`pkgbuilds/omarchy/PKGBUILD`](https://github.com/omacom-io/omarchy-pkgs/blob/e557477a1753f0a0d4f506f344e3e25ddfa808f9/pkgbuilds/omarchy/PKGBUILD)). The package (v4.6.0, built from `_commit 1b37ae9`, not `main`) requires:
  - `omarchy-settings=<same version>`, `omarchy-keyring`, `omarchy-themes-intros`, `omarchy-themes-backgrounds`;
  - `hyprland`, `quickshell`, `uwsm`, **`sddm`**, `xdg-desktop-portal-hyprland`, `pipewire`, `wireplumber`, `gnome-keyring`, `gum`, `jq`, `git`, `perl`;
  - on x86_64, **`omarchy-boot`** (Limine).

  On a GCE `arch-base-xo` image this would replace the bootloader and initramfs setup and add a display manager. That breaks the "Omarchy-Lite" premise, and the installer has no switch to install the theme engine alone.
- **No headless server edition yet.** `plans/server.md` proposes one (no Hyprland or Quickshell, a terminal-only `omarchy-theme-set`), but it is only a plan at `a5874a3`.

---

## 7. Recommended minimal Omarchy-Lite theme setup

**Files** (copy from `basecamp/omarchy@<pinned SHA>`, provisioned by an `omarchy/` script):

| Source in the repo | Install to | Required? |
| :--- | :--- | :--- |
| `bin/omarchy-theme-set` | `/usr/local/bin/omarchy-theme-set` | Yes |
| `bin/omarchy-hook` | `/usr/local/bin/omarchy-hook` | Yes |
| `themes/` (24 folders; only `colors.toml` is read) | `$OMARCHY_PATH/themes/`, for example `/usr/local/share/omarchy-lite/themes/` | Yes, or put user themes in `~/.config/omarchy/themes/<name>/colors.toml` and leave `OMARCHY_PATH` unset |
| — | `/etc/profile.d/omarchy-lite.sh`: `export OMARCHY_PATH=/usr/local/share/omarchy-lite` | Only when using built-in themes |
| (ours) | `~/.config/omarchy/hooks/theme-set`: `curl -fsS -X POST http://127.0.0.1:8787/theme/reload >&2 \|\| echo "theme reload failed" >&2` | Yes (M4 deliverable 2) |
| Optional: no-op stubs (`ln -s /usr/bin/true`) in a `PATH` directory for the 24 retint commands plus `omarchy-theme-set-templates`, `omarchy-theme-bg-generate`, `omarchy-notification-send` and `omarchy-i18n` | `/usr/local/lib/omarchy-lite/stubs/` | Optional. Removes the 28 "command not found" lines and the `Theme retint failed` line on each switch. Re-derive the list from the two arrays in `omarchy-theme-set` whenever the SHA changes. |

Leave out `omarchy-theme-set-templates`, `omarchy-theme-color`, `default/themed/`, `omarchy-shell`, `owe`, backgrounds and ImageMagick. Neither Surface needs generated app configs or wallpapers. Add the templates later only if the headless Hyprland should take Omarchy's generated `hyprland.lua` border colors.

**Packages:**
- `bash`, `coreutils`, `util-linux` (`flock`), `findutils`, `sed`, `grep`: all in Arch `base`, nothing extra.
- `curl` for the hook.
- `jq` is optional (only used on the background or intro path) and cheap.
- No GPU, seat, D-Bus session, display manager, Quickshell or Omarchy package is needed.

**Invocation rules:**
- Never set `OMARCHY_THEME_HEADLESS=1`.
- Set `OMARCHY_THEME_WAIT=1` when the caller is a script or a systemd unit.
- Name the hook exactly `theme-set`, or place it in `theme-set.d/`.

---

## 8. What changes in M2 deliverable 4

Deliverable 4's goal holds. Its wording should say *how* the engine gets onto the VM:

> plus Omarchy's `colors.toml` theme engine, vendored from a pinned `basecamp/omarchy` SHA (`bin/omarchy-theme-set`, `bin/omarchy-hook`, `themes/` under `OMARCHY_PATH`), not the `omarchy` package. That package pulls in sddm, Quickshell, uwsm, PipeWire and the Limine boot stack. The hook goes at `~/.config/omarchy/hooks/theme-set`. Never run with `OMARCHY_THEME_HEADLESS=1`, which skips hooks. Set `OMARCHY_THEME_WAIT=1` for non-TTY callers.

Also correct `theme-set*` to "`theme-set` and `theme-set.d/*`" in [omarchy-headless-wayland.md](omarchy-headless-wayland.md) §2. That note's "Built-in system themes: `/usr/share/omarchy/themes/`" path applies only to the packaged install.

---

## 9. Open questions

1. **Read window during the swap.** `rm -rf current/theme` then `mv` (L512–513) leaves a moment with no `colors.toml`. `theme.name` is written after the swap (L524). A `/theme` read that lands in that window, outside the hook, gets the Tokyo Night fallback or a mismatched name. The hook itself runs after both writes, so a hook-driven reload is safe. Does the engine cache the palette until `POST /theme/reload`, or re-read the file on every `GET /theme`?
2. **Where the vendored copy lives.** Commit the two scripts plus `themes/*/colors.toml` under `omarchy/vendor/` with the SHA recorded, or fetch them at provision time from the pinned SHA?
3. **Theme the compositor too?** Should headless Hyprland's borders follow the theme? That would add `omarchy-theme-set-templates`, `omarchy-theme-color`, `default/themed/hyprland.lua.tpl` and a Hyprland config that loads the generated Lua.

---

## Primary Sources

- [basecamp/omarchy `bin/omarchy-theme-set` @ a5874a3](https://github.com/basecamp/omarchy/blob/a5874a35ffd4c5ce111ed113776f858789504d98/bin/omarchy-theme-set)
- [basecamp/omarchy `bin/omarchy-hook` @ a5874a3](https://github.com/basecamp/omarchy/blob/a5874a35ffd4c5ce111ed113776f858789504d98/bin/omarchy-hook)
- [basecamp/omarchy `bin/omarchy-theme-set-templates` @ a5874a3](https://github.com/basecamp/omarchy/blob/a5874a35ffd4c5ce111ed113776f858789504d98/bin/omarchy-theme-set-templates)
- [basecamp/omarchy `bin/omarchy-theme-color` @ a5874a3](https://github.com/basecamp/omarchy/blob/a5874a35ffd4c5ce111ed113776f858789504d98/bin/omarchy-theme-color)
- [basecamp/omarchy `bin/omarchy-theme-bg-generate` @ a5874a3](https://github.com/basecamp/omarchy/blob/a5874a35ffd4c5ce111ed113776f858789504d98/bin/omarchy-theme-bg-generate)
- [basecamp/omarchy `bin/omarchy-restart-hyprctl` @ a5874a3](https://github.com/basecamp/omarchy/blob/a5874a35ffd4c5ce111ed113776f858789504d98/bin/omarchy-restart-hyprctl)
- [basecamp/omarchy `bin/omarchy-shell` @ a5874a3](https://github.com/basecamp/omarchy/blob/a5874a35ffd4c5ce111ed113776f858789504d98/bin/omarchy-shell)
- [basecamp/omarchy `default/bash/env-bootstrap` @ a5874a3](https://github.com/basecamp/omarchy/blob/a5874a35ffd4c5ce111ed113776f858789504d98/default/bash/env-bootstrap)
- [basecamp/omarchy `install/user/theme.sh` @ a5874a3](https://github.com/basecamp/omarchy/blob/a5874a35ffd4c5ce111ed113776f858789504d98/install/user/theme.sh)
- [basecamp/omarchy `docs/theming.md` @ a5874a3](https://github.com/basecamp/omarchy/blob/a5874a35ffd4c5ce111ed113776f858789504d98/docs/theming.md)
- [basecamp/omarchy `docs/file-layout.md` @ a5874a3](https://github.com/basecamp/omarchy/blob/a5874a35ffd4c5ce111ed113776f858789504d98/docs/file-layout.md)
- [basecamp/omarchy `plans/server.md` @ a5874a3](https://github.com/basecamp/omarchy/blob/a5874a35ffd4c5ce111ed113776f858789504d98/plans/server.md)
- [basecamp/omarchy `themes/tokyo-night/` @ a5874a3](https://github.com/basecamp/omarchy/tree/a5874a35ffd4c5ce111ed113776f858789504d98/themes/tokyo-night)
- [basecamp/omarchy compare 55c7264...a5874a3](https://github.com/basecamp/omarchy/compare/55c726481e4ca05a8244d0f2fb34ce382e4d8724...a5874a35ffd4c5ce111ed113776f858789504d98)
- [omacom-io/omarchy-pkgs `pkgbuilds/omarchy/PKGBUILD` @ e557477](https://github.com/omacom-io/omarchy-pkgs/blob/e557477a1753f0a0d4f506f344e3e25ddfa808f9/pkgbuilds/omarchy/PKGBUILD)
