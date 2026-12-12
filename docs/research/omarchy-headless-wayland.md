# Research Note: Omarchy & Headless Wayland on Arch Linux

> **Scope:** Adapting Omarchy (`basecamp/omarchy`) to run without a physical GPU/monitor on a GCP Arch Linux Spot VM via headless Hyprland, Mesa Lavapipe, and `wayvnc`.

---

## 1. Omarchy Architecture & Cloud VM Constraints

- **What Omarchy Is:** An opinionated developer workstation distribution built on **Arch Linux** + **Hyprland** (Wayland tiling compositor) + **Quickshell**, paired with a unified system-wide theming engine and modern developer stack (`rust`, `bun`, Neovim, Chromium, etc.).
- **CPU Architecture:** Upstream Omarchy officially targets **x86_64 exclusively** (installer scripts, AUR/package routing, and prebuilt binaries assume x86_64).
- **Why Standard ISO Install Does Not Fit GCE Directly:**
  - The official Omarchy ISO expects a clean wipe of a dedicated disk and enforces interactive **LUKS full-disk encryption** over Btrfs—blocking unattended headless cloud boots.
  - Although the ISO supports `cidata` (NoCloud) unattended provisioning, the lowest-friction GCP path is booting a clean **Arch Linux GCE base image** (no LUKS; the self-built `arch-base-xo` has no Google guest agent and uses cloud-init, [arch-image-builder.md](arch-image-builder.md)) and installing Omarchy's compositor, shell, configs, and theme layer manually on top.

---

## 2. Unified Theming Engine (`colors.toml` & Hooks)

Omarchy derives terminal, compositor, bar, and app themes from a single semantic TOML file:

- **Theme Directories:**
  - Built-in system themes: `/usr/share/omarchy/themes/<name>/` (packaged install only; Omarchy-Lite vendors its themes under `omarchy/vendor/`, [omarchy-theme-engine-lite.md](omarchy-theme-engine-lite.md))
  - User custom themes: `~/.config/omarchy/themes/<name>/`
  - Template sources: `/usr/share/omarchy/default/themed/` and user overrides in `~/.config/omarchy/themed/*.tpl`
- **Core Palette File (`colors.toml`):**
  Defines semantic tokens that drive all downstream templates: `background` (plus `dark_`/`darker_`/`lighter_background`), `foreground` (plus `dark_`/`light_`/`bright_foreground`), `accent`, `muted`, `selection`, the colors `red`, `green`, `yellow`, `blue`, `magenta`, `cyan` (and `bright_*` variants, usually `orange` and `brown`), and `mode`. There are no numbered `color0`–`color15` keys. The active theme is a staged copy at `~/.local/state/omarchy/current/theme/` with its name in the sibling `theme.name` file; Omarchy's quattro upgrade migrates the legacy `~/.config/omarchy/current/` location. Verified against `basecamp/omarchy@55c7264` (all 24 built-in themes, `bin/omarchy-theme-set`, `bin/omarchy-hook`).
- **Activation & Hook Lifecycle (`omarchy-theme-set <name>`):**
  1. Stages generated configs into `~/.local/state/omarchy/current/` (explicit hand-written files in the theme folder override `.tpl` expansion).
  2. **Batch 1 (Synchronous):** Updates active terminals and reloads the Hyprland compositor immediately.
  3. **Batch 2 (Asynchronous):** Retints background GUI apps (GTK, Chromium, editors).
  4. **Post-Theme Hooks:** Executes `~/.config/omarchy/hooks/theme-set` and `~/.config/omarchy/hooks/theme-set.d/*` except `*.sample` (not any `theme-set*` match), passing the active theme name as `$1`.
  5. Writes diagnostic logs to `~/.local/state/omarchy/theme-set.log`.

> **PoC Opportunity:** Both `exact-app` and Marimo's Altair/Vega-Lite theme can read `~/.local/state/omarchy/current/theme/colors.toml` (falling back to Tokyo Night) and register a `theme-set` hook so switching Omarchy themes restyles the entire data console in lockstep.

---

## 3. Headless Hyprland + Lavapipe + `wayvnc` Stack

Because GCP Spot VMs (`e2-standard-4`) have no physical GPU or monitor, Hyprland runs on the kernel's **`vkms`** virtual display through **`seatd`**, rendered by Mesa on the CPU, and Vulkan apps use **Mesa Lavapipe**. (Corrected in [#65](https://github.com/kuangche-james/uncharted-xo/issues/65): an earlier version said `AQ_NO_KMS_REQUIREMENT=1` made Aquamarine start headless with `HEADLESS-0`. That variable is gone from Aquamarine, and with no DRM device Hyprland stops with `CBackend::create() failed!`.)

### Required Arch Packages
```bash
sudo pacman -S hyprland mesa vulkan-swrast vulkan-tools wayvnc seatd wayland wayland-protocols libxkbcommon fontconfig
```
- `vulkan-swrast` installs **Lavapipe**, Mesa's CPU Vulkan ICD (`/usr/share/vulkan/icd.d/lvp_icd.json`; checked against `vulkan-swrast 1:26.3.1-3` on 2026-12-12 in #46, which no longer ships `lvp_icd.x86_64.json`).

### Environment Variables & Launch Sequence
1. **Verify Software Vulkan:**
   ```bash
   export VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json
   vulkaninfo --summary
   ```
2. **Give Hyprland a display and a seat** (as root; `omarchy/setup.sh` does this):
   ```bash
   modprobe vkms                      # and `vkms` in /etc/modules-load.d/vkms.conf
   systemctl enable --now seatd.service
   usermod -aG seat,video arch        # then restart arch's user manager, or reboot
   ```
   - `vkms` gives `/dev/dri/card0` with one always-connected output, **`Virtual-1`** (`1920x1080@60`). Aquamarine builds its buffer allocator from a DRM device, and its headless backend has none.
   - A lingering systemd user unit has no logind session, so libseat needs `seatd` (`seat` group for its socket).
   - vkms has no render node, so Hyprland's renderer opens `/dev/dri/card0` itself (`video` group).
   - Shown on the VM's kernel (`7.3.8-arch1-1`) with Hyprland 0.57.2 and Aquamarine 0.16.0, 2026-12-12 (#65).
3. **Start Hyprland:**
   ```bash
   export VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json
   export LIBSEAT_BACKEND=seatd
   Hyprland
   ```
4. **Stream Over Loopback `wayvnc`:**
   ```bash
   export WAYLAND_DISPLAY=wayland-1
   wayvnc 127.0.0.1 5900
   ```
   - Binding to `127.0.0.1` ensures VNC is reachable **only** via the `gcloud compute ssh ... -L 5900:127.0.0.1:5900` tunnel.

### Performance Tuning for Software Rendering
- Disable Hyprland blur, drop shadows, and heavy animations in the headless PoC config override to keep CPU utilization low on `e2-standard-4` when streaming over VNC.

---

## Primary Sources

- [Omarchy Official Site & Manual](https://omarchy.org/)
- [basecamp/omarchy on GitHub](https://github.com/basecamp/omarchy)
- [Hyprland Wiki — Headless / Aquamarine Configuration](https://wiki.hypr.land/)
- [wayvnc — VNC Server for wlroots/Wayland Compositors](https://github.com/any1/wayvnc)
