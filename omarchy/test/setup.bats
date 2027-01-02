#!/usr/bin/env bats
# omarchy/setup.sh turns arch-base-xo into Omarchy-Lite (#46; decided in #38).

bats_require_minimum_version 1.5.0
load setup-helpers

@test "a run ends with OMARCHY-LITE READY <commit> on the console and in the log" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE READY $(commit)" ]
  [ "$(tail -n1 "$ROOT/var/log/omarchy-setup.log")" = "OMARCHY-LITE READY $(commit)" ]
}

@test "a failing step ends with OMARCHY-LITE FAILED <step> and a nonzero exit" {
  FAKE_FAIL=pacman run_setup

  [ "$status" -ne 0 ]
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE FAILED packages" ]
  [ "$(tail -n1 "$ROOT/var/log/omarchy-setup.log")" = "OMARCHY-LITE FAILED packages" ]
}

@test "with the running kernel's modules gone and no terminal, it reboots after READY" {
  rm -r "$ROOT/usr/lib/modules/$KERNEL"

  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE READY $(commit) (rebooting into new kernel)" ]
  [ "$(tail -n1 "$CALLS")" = "reboot " ]
}

@test "with the running kernel's modules present, it does not reboot" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  ! called 'reboot.*'
}

@test "with the running kernel's modules gone, from a terminal it only warns to reboot" {
  rm -r "$ROOT/usr/lib/modules/$KERNEL"

  run_setup_on_terminal

  [ "$status" -eq 0 ] || { echo "$output" >&2; false; }
  [[ $output == *"Reboot soon"* ]]
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE READY $(commit)" ]
  ! called 'reboot.*'
}

@test "it installs the M2 packages, Chromium and the CJK fonts with pacman --needed" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  local install pkg
  install="$(grep -E '^pacman ' "$CALLS")"
  [ "$(wc -l <<< "$install")" -eq 1 ]
  [[ " $install " == *" --needed "* && " $install " == *" --noconfirm "* ]]
  for pkg in hyprland mesa vulkan-swrast vulkan-tools wayvnc wayland libxkbcommon \
    fontconfig seatd rustup bun uv chromium ttf-dejavu noto-fonts noto-fonts-cjk; do
    [[ " $install " == *" $pkg "* ]] || { echo "missing: $pkg" >&2; false; }
  done
}

@test "after the packages, it syncs the analytics environment as arch from the lock file" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  called "runuser -u arch -- uv --directory $REPO_DIR/analytics sync --locked"
  [ "$(grep -nE '^pacman ' "$CALLS" | cut -d: -f1)" -lt \
    "$(grep -nE ' uv .* sync ' "$CALLS" | cut -d: -f1)" ]
}

@test "it installs the theme engine's two scripts unchanged and the 28 stand-ins in /usr/local/bin" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  local bin="$ROOT/usr/local/bin" script
  for script in omarchy-theme-set omarchy-hook; do
    [ -x "$bin/$script" ]
    cmp "$OMARCHY_DIR/vendor/bin/$script" "$bin/$script"
  done
  [ "$(find "$bin" -name 'omarchy-*' -lname /usr/bin/true | wc -l)" -eq 28 ]
  [ "$(readlink "$bin/omarchy-restart-hyprctl")" = /usr/bin/true ]
}

@test "it copies every vendored theme to arch's ~/.config/omarchy/themes, owned by arch" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  local themes="$ROOT/home/arch/.config/omarchy/themes"
  [ "$(find "$themes" -name colors.toml | wc -l)" -eq 24 ]
  cmp "$OMARCHY_DIR/vendor/themes/tokyo-night/colors.toml" "$themes/tokyo-night/colors.toml"
  called "chown -R arch:arch $ROOT/home/arch/.config"
}

@test "it installs the theme-set hook where omarchy-hook looks for it, owned by arch" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  local hook="$ROOT/home/arch/.config/omarchy/hooks/theme-set"
  cmp "$OMARCHY_DIR/hooks/theme-set" "$hook"
  [ "$(stat -c %a "$hook")" = 755 ]
  called "chown -R arch:arch $ROOT/home/arch/.config"
}

@test "with no theme chosen yet, it sets tokyo-night once as arch with OMARCHY_THEME_WAIT=1" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  [ "$(grep -c 'omarchy-theme-set' "$CALLS")" -eq 1 ]
  called "runuser -u arch -- env OMARCHY_THEME_WAIT=1 /usr/local/bin/omarchy-theme-set tokyo-night"
}

@test "with a theme already chosen, it never sets one" {
  mkdir -p "$ROOT/home/arch/.local/state/omarchy/current"
  echo nord > "$ROOT/home/arch/.local/state/omarchy/current/theme.name"

  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  ! grep -q 'omarchy-theme-set' "$CALLS"
}

@test "it writes the shared env file with TAIPEI_PULSE_DATA_DIR, loaded by login shells too" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  grep -qx 'TAIPEI_PULSE_DATA_DIR=/home/arch/uncharted-xo/data' "$ROOT/etc/uncharted-xo/pulse.env"
  ! grep -q OMARCHY_PATH "$ROOT/etc/uncharted-xo/pulse.env"
  run env -i bash -c "$(sed "s#/etc/#$ROOT/etc/#g" "$ROOT/etc/profile.d/uncharted-xo.sh")"'
    printenv TAIPEI_PULSE_DATA_DIR'
  [ "$output" = /home/arch/uncharted-xo/data ]
}

@test "it turns on linger for arch" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  called "loginctl enable-linger arch"
}

@test "it adds an sshd drop-in that closes a sleeping laptop's session in about 3 minutes" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  local dropin
  dropin="$(cat "$ROOT"/etc/ssh/sshd_config.d/*.conf)"
  grep -qx 'ClientAliveInterval 60' <<< "$dropin"
  grep -qx 'ClientAliveCountMax 3' <<< "$dropin"
}

@test "it installs and enables the idle poweroff timer as a system unit" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  [ -x "$ROOT/usr/local/bin/omarchy-idle-check" ]
  grep -qx 'ExecStart=/usr/local/bin/omarchy-idle-check' "$ROOT/etc/systemd/system/omarchy-idle.service"
  grep -q '^OnUnitActiveSec=' "$ROOT/etc/systemd/system/omarchy-idle.timer"
  called "systemctl enable --now omarchy-idle.timer"
}

# unit NAME: the text of arch's user unit NAME, as setup.sh installed it.
unit() {
  cat "$ROOT/home/arch/.config/systemd/user/$1"
}

@test "it installs and enables four user services for arch, each restarting on failure" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  local name
  for name in writer hyprland-headless wayvnc workbench; do
    unit "$name.service" | grep -qx 'Restart=on-failure' || { echo "$name" >&2; false; }
    unit "$name.service" | grep -qx 'WantedBy=default.target' || { echo "$name" >&2; false; }
  done
  called "systemctl --user -M arch@ enable writer.service hyprland-headless.service wayvnc.service workbench.service"
}

@test "the Writer runs poller --serve with the shared env file" {
  run_setup

  unit writer.service | grep -qx 'EnvironmentFile=/etc/uncharted-xo/pulse.env'
  unit writer.service | grep -qE '^ExecStart=.* -m analytics\.poller --serve$'
}

@test "Hyprland opens its seat through seatd, with Lavapipe for Vulkan" {
  run_setup

  # A lingering user unit has no logind session, so only seatd can give
  # Aquamarine a seat (#65).
  unit hyprland-headless.service | grep -qx 'Environment=LIBSEAT_BACKEND=seatd'
  # Aquamarine dropped this variable; it never made a headless start work (#65).
  ! unit hyprland-headless.service | grep -q 'AQ_NO_KMS_REQUIREMENT'
  # vulkan-swrast's manifest (checked against Arch's package in container.sh).
  unit hyprland-headless.service |
    grep -qx 'Environment=VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json'
}

@test "it loads vkms now and at every boot, so Aquamarine has a DRM device" {
  # #65: no GPU on the VM, so no /dev/dri without vkms.
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  [ "$(cat "$ROOT/etc/modules-load.d/vkms.conf" | grep -vE '^(#|$)')" = vkms ]
  called "modprobe vkms"
}

@test "with the running kernel's modules gone, it leaves loading vkms to the next boot" {
  rm -r "$ROOT/usr/lib/modules/$KERNEL"

  run_setup_on_terminal

  [ "$status" -eq 0 ] || { echo "$output" >&2; false; }
  [ -f "$ROOT/etc/modules-load.d/vkms.conf" ]
  ! called 'modprobe.*'
}

@test "it enables seatd and puts arch in the seat and video groups, before its user manager starts" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  called "systemctl enable --now seatd.service"
  # seat: libseat's seatd socket. video: Hyprland's renderer opens
  # /dev/dri/card0 itself, since vkms has no render node.
  called "usermod -aG seat,video arch"
  [ "$(grep -nE '^usermod ' "$CALLS" | cut -d: -f1)" -lt \
    "$(grep -nE '^systemctl start user@' "$CALLS" | cut -d: -f1)" ]
  ! called 'systemctl restart user@.*'
}

@test "it lets seatd write its socket in /run, which systemd 262.3 made read-only, before starting it" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  # As systemd read it at the last reload, which came right before the start.
  grep -vE '^#' "$CALLS.loaded/seatd.service.d/run.conf" |
    diff - <(printf '[Service]\nReadWritePaths=/run\n')
  [ "$(grep -B1 -x 'systemctl enable --now seatd.service' "$CALLS" | head -n1)" = "systemctl daemon-reload" ]
}

# seatd_failed: the run stopped at the display step and said where to look,
# before the long Exact build.
seatd_failed() {
  [ "$status" -ne 0 ] || return 1
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE FAILED display" ] || return 1
  grep -q "seatd isn't running.*journalctl -u seatd" "$ROOT/var/log/omarchy-setup.log" || return 1
  ! called '.*exact-build.sh.*'
}

# leftover_socket: the socket file that a seatd which died before left behind.
leftover_socket() {
  mkdir -p "$ROOT/run"
  python3 -c 'import socket, sys; socket.socket(socket.AF_UNIX).bind(sys.argv[1])' "$ROOT/run/seatd.sock"
}

@test "a seatd that dies right after its start ends the run FAILED display, naming seatd, also with an old socket" {
  leftover_socket
  FAKE_SEATD=dead run_setup
  seatd_failed
}

@test "a seatd that runs but doesn't listen ends the run FAILED display after 10 s, also with an old socket" {
  leftover_socket
  FAKE_SEATD=no-socket run_setup
  seatd_failed
  [ "$(last_run '.steps.display >= 10 and .steps.display < 11')" = true ]
}

@test "a seatd that takes a few seconds passes, and one that already runs costs no wait" {
  FAKE_SEATD=slow run_setup
  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  [ "$(last_run '.steps.display >= 3 and .steps.display < 4')" = true ]

  rerun
  [ "$status" -eq 0 ]
  ! called 'sleep .*'
}

@test "a dead seatd at a first boot with a new kernel fails instead of rebooting READY" {
  rm -r "$ROOT/usr/lib/modules/$KERNEL"
  FAKE_SEATD=dead run_setup
  seatd_failed
  ! called reboot
}

@test "container mode doesn't look for seatd" {
  OMARCHY_CONTAINER=1 FAKE_SEATD=dead run_setup
  [ "$status" -eq 0 ]
  ! called 'systemctl.*seatd.*'
}

@test "a rerun with arch already in both groups leaves its groups and user manager alone" {
  run_setup

  rerun

  ! called 'usermod.*'
  ! called 'systemctl restart user@.*'
}

@test "a rerun that adds the groups while arch's user manager runs restarts it, warning first" {
  # A VM set up before #65: arch's user manager runs without the groups.
  run_setup
  : > "$CALLS.groups"
  : > "$CALLS"

  run_setup_on_terminal

  [ "$status" -eq 0 ] || { echo "$output" >&2; false; }
  [[ $output == *"WARNING: arch joined the seat and video groups"* ]]
  called "systemctl restart user@1000.service"
  ! called 'systemctl start user@.*'
}

@test "a rerun that adds the groups while arch's user manager is still starting restarts it" {
  # Linger may have started it moments before; it still has the old groups.
  run_setup
  : > "$CALLS.groups"
  : > "$CALLS"

  FAKE_ACTIVATING=user@1000.service run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  called "systemctl restart user@1000.service"
}

@test "a first run, with no user manager yet, starts it rather than restarting it" {
  run_setup

  called "systemctl start user@1000.service"
  ! called 'systemctl restart user@.*'
}

@test "a user manager restart that brings in a changed Hyprland unit doesn't restart Hyprland again" {
  # A VM set up before #65: new groups and a new Hyprland unit in one rerun.
  run_setup
  : > "$CALLS.groups"
  echo '# changed' >> "$ROOT/home/arch/.config/systemd/user/hyprland-headless.service"
  : > "$CALLS"

  run_setup_on_terminal

  [ "$status" -eq 0 ] || { echo "$output" >&2; false; }
  called "systemctl restart user@1000.service"
  ! called 'systemctl --user -M arch@ restart .*hyprland-headless.service.*'
  [ "$(grep -c 'VNC session will drop' <<< "$output")" -eq 1 ]
}

@test "a user manager restart left pending by a failed run still happens on the next run" {
  run_setup
  : > "$CALLS.groups"
  # linger comes after the groups and before the user manager.
  FAKE_FAIL=loginctl run_setup
  [ "$status" -ne 0 ]
  : > "$CALLS"

  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  ! called 'usermod.*'
  called "systemctl restart user@1000.service"
}

@test "systemd runs Hyprland itself, so a failed start is retried" {
  run_setup

  # start-hyprland exits 0 when Hyprland fails before it initializes, which
  # Restart=on-failure would never retry.
  unit hyprland-headless.service | grep -qx 'ExecStart=/usr/bin/Hyprland'
}

@test "wayvnc listens only on 127.0.0.1:5900, after Hyprland and stopped with it" {
  run_setup

  unit wayvnc.service | grep -qE '^ExecStart=/usr/bin/wayvnc .*127\.0\.0\.1 5900$'
  unit wayvnc.service | grep -qx 'After=hyprland-headless.service'
  unit wayvnc.service | grep -qx 'BindsTo=hyprland-headless.service'
}

@test "the Workbench runs marimo on 127.0.0.1:2718 headless, with the shared env file" {
  run_setup

  unit workbench.service | grep -qx 'EnvironmentFile=/etc/uncharted-xo/pulse.env'
  unit workbench.service |
    grep -qE '^ExecStart=.*marimo run src/analytics/workbench\.py --host 127\.0\.0\.1 --port 2718 --headless$'
}

@test "our Hyprland config fixes the border colors to Tokyo Night's" {
  run_setup

  local config="$ROOT/home/arch/.config/hypr/hyprland.lua"
  grep -qE 'active_border += "rgb\(7aa2f7\)"' "$config"
  grep -qE 'inactive_border += "rgb\(414868\)"' "$config"
}

@test "a second run changes no file" {
  run_setup
  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  local before
  before="$(snapshot)"

  rerun

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  diff <(echo "$before") <(snapshot)
}

@test "every run restarts the Writer and the Workbench, to pick up new code" {
  run_setup
  called "systemctl --user -M arch@ restart writer.service workbench.service"

  rerun

  called "systemctl --user -M arch@ restart writer.service workbench.service"
}

@test "a first run starts Hyprland and wayvnc without a VNC warning" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  called "systemctl --user -M arch@ start hyprland-headless.service wayvnc.service"
  ! called "systemctl .* restart .*(hyprland|wayvnc).*"
  ! grep -q 'VNC session will drop' "$ROOT/var/log/omarchy-setup.log"
}

@test "a rerun with the desktop unchanged leaves Hyprland and wayvnc running" {
  run_setup

  rerun

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  ! called "systemctl .* restart .*(hyprland|wayvnc).*"
  ! grep -q 'VNC session will drop' "$ROOT/var/log/omarchy-setup.log"
}

@test "a rerun after the Hyprland config changed warns, then restarts Hyprland and wayvnc" {
  run_setup
  echo '-- an older config' >> "$ROOT/home/arch/.config/hypr/hyprland.lua"
  : > "$ROOT/var/log/omarchy-setup.log"

  rerun

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  called "systemctl --user -M arch@ restart hyprland-headless.service wayvnc.service"
  local warning restart
  warning="$(log_line 'VNC session will drop')"
  restart="$(log_line 'fake: systemctl .* restart hyprland-headless')"
  [ -n "$warning" ] && [ "$warning" -lt "$restart" ]
}

@test "a rerun after only the wayvnc unit changed restarts only wayvnc" {
  run_setup
  echo '# an older unit' >> "$ROOT/home/arch/.config/systemd/user/wayvnc.service"

  rerun

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  called "systemctl --user -M arch@ restart wayvnc.service"
  ! called "systemctl .* restart .*hyprland.*"
  grep -q 'VNC session will drop' "$ROOT/var/log/omarchy-setup.log"
}

@test "sshd reloads only when its drop-in changed" {
  run_setup
  called "systemctl reload sshd.service"

  rerun

  ! called "systemctl reload sshd.service"
}

@test "in container mode it writes every file but never touches systemd, linger or the kernel" {
  rm -r "$ROOT/usr/lib/modules/$KERNEL"

  OMARCHY_CONTAINER=1 run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  ! called '(systemctl|loginctl|modprobe|reboot)( .*)?'
  called "usermod -aG seat,video arch"
  [ -f "$ROOT/etc/modules-load.d/vkms.conf" ]
  [ -f "$ROOT/home/arch/.config/systemd/user/writer.service" ]
  [ -f "$ROOT/etc/systemd/system/omarchy-idle.timer" ]
  called "runuser -u arch -- env OMARCHY_THEME_WAIT=1 /usr/local/bin/omarchy-theme-set tokyo-night"
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE READY $(commit)" ]
}

@test "wayvnc comes back whenever Hyprland starts, so a Hyprland crash doesn't leave VNC down" {
  run_setup

  unit wayvnc.service | grep -qx 'WantedBy=hyprland-headless.service'
}

@test "a rerun after a failed run still restarts Hyprland for the config that run wrote" {
  run_setup
  echo '-- an older config' >> "$ROOT/home/arch/.config/hypr/hyprland.lua"
  # id runs after the config is written and before the restarts.
  FAKE_FAIL=id rerun
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE FAILED user_services" ]

  rerun

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  called "systemctl --user -M arch@ restart hyprland-headless.service wayvnc.service"
}

@test "a rerun after a failed run still reloads sshd for the drop-in that run wrote" {
  run_setup
  echo '# older' >> "$ROOT/etc/ssh/sshd_config.d/50-client-alive.conf"
  # systemctl daemon-reload runs after the drop-in is written, before the reload.
  FAKE_FAIL=systemctl rerun
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE FAILED system" ]

  rerun

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  called "systemctl reload sshd.service"
}

@test "after first boot finished, a run with no terminal only warns about a new kernel" {
  run_setup
  rm -r "$ROOT/usr/lib/modules/$KERNEL"

  rerun

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  ! called 'reboot.*'
  grep -q 'Reboot soon' "$ROOT/var/log/omarchy-setup.log"
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE READY $(commit)" ]
}

@test "a rerun restores a file whose mode was changed, even if its content was not" {
  run_setup
  chmod 644 "$ROOT/usr/local/bin/omarchy-idle-check"

  rerun

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  [ -x "$ROOT/usr/local/bin/omarchy-idle-check" ]
}

@test "a Hyprland restart left pending still happens when wayvnc's unit is installed afresh" {
  run_setup
  echo '-- an older config' >> "$ROOT/home/arch/.config/hypr/hyprland.lua"
  FAKE_FAIL=id rerun
  rm "$ROOT/home/arch/.config/systemd/user/wayvnc.service"

  rerun

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  called "systemctl --user -M arch@ restart hyprland-headless.service wayvnc.service"
}

@test "the idle check runs every minute, so only a session shorter than that can go unseen" {
  run_setup

  grep -qx 'OnUnitActiveSec=1min' "$ROOT/etc/systemd/system/omarchy-idle.timer"
}

@test "a second run while one is still going stops at once and changes nothing" {
  mkdir -p "$ROOT/run"
  flock "$ROOT/run/omarchy-setup.lock" sleep 10 &
  local holder=$!
  sleep 0.5

  run_setup

  kill "$holder"
  [ "$status" -ne 0 ]
  [[ $output == *"Another setup.sh run is still going"* ]]
  # The console is first boot's: up.sh's poll must not read a rerun's refusal
  # as first boot's result.
  [ ! -s "$ROOT/dev/console" ]
  ! called 'pacman.*'
}

@test "a run whose checkout moved under it ends FAILED, not READY for a mix of commits" {
  FAKE_HEAD_MOVES_TO=0000000000000000000000000000000000000000 run_setup

  [ "$status" -ne 0 ]
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE FAILED checkout_moved" ]
}

@test "a Hyprland restart still happens when its unit changed and its config was missing" {
  run_setup
  echo '# an older unit' >> "$ROOT/home/arch/.config/systemd/user/hyprland-headless.service"
  rm "$ROOT/home/arch/.config/hypr/hyprland.lua"

  rerun

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  called "systemctl --user -M arch@ restart hyprland-headless.service wayvnc.service"
}

@test "a running Hyprland restarts when its unit and config were both missing" {
  run_setup
  rm "$ROOT/home/arch/.config/systemd/user/hyprland-headless.service" \
    "$ROOT/home/arch/.config/hypr/hyprland.lua"

  rerun

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  called "systemctl --user -M arch@ restart hyprland-headless.service wayvnc.service"
}

# The exact step (#90; decided in #81 Q1, Q3-Q5, Q7).

@test "it installs Exact's build tools with the other packages" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  local install pkg
  install="$(grep -E '^pacman ' "$CALLS")"
  for pkg in base-devel clang lld git; do
    [[ " $install " == *" $pkg "* ]] || { echo "missing: $pkg" >&2; false; }
  done
}

@test "once the desktop is up, it runs exact-build.sh as arch with ~/.cargo/bin first on PATH" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  local build="runuser -u arch -- env PATH=/home/arch/\.cargo/bin:[^ ]* bash $OMARCHY_DIR/exact-build\.sh"
  called "$build"
  [ "$(grep -nF 'start hyprland-headless.service wayvnc.service' "$CALLS" | cut -d: -f1)" -lt \
    "$(grep -nE "^$build\$" "$CALLS" | cut -d: -f1)" ]
}

@test "after the exact build it prints the free space left in arch's home" {
  FAKE_FREE_MB=22733 run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  called "df --output=avail -B1M $ROOT/home/arch"
  [ "$(grep -nF 'exact-build.sh' "$CALLS" | cut -d: -f1)" -lt "$(grep -nE '^df ' "$CALLS" | cut -d: -f1)" ]
  grep -qxF "Free space in /home/arch after the exact step: 22.2 GiB" "$ROOT/var/log/omarchy-setup.log"
}

@test "with less than 5 GiB free after the exact build, the exact step fails" {
  FAKE_FREE_MB=5119 run_setup

  [ "$status" -ne 0 ]
  grep -qxF "Free space in /home/arch after the exact step: 4.9 GiB" "$ROOT/var/log/omarchy-setup.log"
  grep -qF "Less than 5 GiB free" "$ROOT/var/log/omarchy-setup.log"
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE FAILED exact" ]
}

@test "it installs exact-app.service for arch, never enabled: the copied production build in Hyprland, tiny-skia, no restart" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  local line
  for line in After=hyprland-headless.service BindsTo=hyprland-headless.service \
    Environment=WAYLAND_DISPLAY=wayland-1 Environment=EXACT_PAINTER=cpu Environment=NODEVICE_SELECT=1 \
    WorkingDirectory=/home/arch/uncharted-xo/exact-app ExecStart=/home/arch/.local/lib/exact-app/exact-app \
    Restart=no; do
    unit exact-app.service | grep -qxF "$line" || { echo "missing: $line" >&2; false; }
  done
  run ! grep -qF '[Install]' "$ROOT/home/arch/.config/systemd/user/exact-app.service"
  run ! grep -E 'systemctl .* enable .*exact-app' "$CALLS"
}

@test "a rerun with exact-app running restarts it after the build, on the new copy" {
  echo exact-app.service >> "$CALLS.active"

  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  called "systemctl --user -M arch@ restart exact-app.service"
  [ "$(grep -nF 'exact-build.sh' "$CALLS" | cut -d: -f1)" -lt \
    "$(grep -nxF 'systemctl --user -M arch@ restart exact-app.service' "$CALLS" | cut -d: -f1)" ]
}

@test "a run with exact-app not running leaves it stopped" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  run ! grep -E 'systemctl .*(start|restart) .*exact-app' "$CALLS"
}

@test "in container mode it installs exact-app.service but builds nothing and checks no free space" {
  OMARCHY_CONTAINER=1 FAKE_FREE_MB=100 run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  [ -f "$ROOT/home/arch/.config/systemd/user/exact-app.service" ]
  run ! grep -E 'exact-build\.sh|^df ' "$CALLS"
}

@test "a rerun that restarts Hyprland, which stops a running exact-app, still restarts exact-app" {
  run_setup
  echo exact-app.service >> "$CALLS.active"
  echo '-- an older config' >> "$ROOT/home/arch/.config/hypr/hyprland.lua"

  rerun

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  called "systemctl --user -M arch@ restart hyprland-headless.service wayvnc.service"
  called "systemctl --user -M arch@ restart exact-app.service"
}

@test "a failed exact build still prints the free space and restarts a running exact-app, then fails the step" {
  echo exact-app.service >> "$CALLS.active"

  FAKE_FAIL=exact-build FAKE_FREE_MB=22733 run_setup

  [ "$status" -ne 0 ]
  grep -qxF "Free space in /home/arch after the exact step: 22.2 GiB" "$ROOT/var/log/omarchy-setup.log"
  called "systemctl --user -M arch@ restart exact-app.service"
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE FAILED exact" ]
}

@test "a failed restart of exact-app still prints the free space, then fails the exact step" {
  echo exact-app.service >> "$CALLS.active"

  FAKE_FAIL=exact-app-restart FAKE_FREE_MB=22733 run_setup

  [ "$status" -ne 0 ]
  grep -qxF "exact-app.service didn't restart; journalctl --user -u exact-app says why." "$ROOT/var/log/omarchy-setup.log"
  grep -qxF "Free space in /home/arch after the exact step: 22.2 GiB" "$ROOT/var/log/omarchy-setup.log"
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE FAILED exact" ]
}

@test "when df can't measure the free space, the exact step fails but the run still reaches the kernel check" {
  rm -r "$ROOT/usr/lib/modules/$KERNEL"

  FAKE_FAIL=df run_setup

  [ "$status" -ne 0 ]
  grep -qxF "Couldn't measure the free space in /home/arch." "$ROOT/var/log/omarchy-setup.log"
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE FAILED exact (rebooting into new kernel)" ]
}

@test "at first boot with a new kernel, a failed exact step still reboots into it, then reports FAILED exact" {
  rm -r "$ROOT/usr/lib/modules/$KERNEL"

  FAKE_FAIL=exact-build run_setup

  [ "$status" -ne 0 ]
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE FAILED exact (rebooting into new kernel)" ]
  [ "$(tail -n1 "$CALLS")" = "reboot " ]
  [ -e "$ROOT/var/lib/omarchy-setup/first-boot-done" ]
}

@test "a failed exact step still runs the checkout check, so a moved checkout is reported instead" {
  FAKE_FAIL=exact-build FAKE_HEAD_MOVES_TO=0000000000000000000000000000000000000000 run_setup

  [ "$status" -ne 0 ]
  grep -qxF "exact-build.sh failed; its output is above." "$ROOT/var/log/omarchy-setup.log"
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE FAILED checkout_moved" ]
}

@test "it installs the Console's launcher and wait in /usr/local/bin and its two units for arch" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  local script name
  for script in console-launch console-wait; do
    [ -x "$ROOT/usr/local/bin/$script" ] || { echo "not executable: $script" >&2; false; }
    cmp "$OMARCHY_DIR/bin/$script" "$ROOT/usr/local/bin/$script"
  done
  for name in console.service workbench-window.service; do
    cmp "$OMARCHY_DIR/user/$name" "$ROOT/home/arch/.config/systemd/user/$name"
  done
}

@test "it enables console.service, and never the tiles' own units" {
  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  called "systemctl --user -M arch@ enable console.service"
  run ! grep -E 'systemctl .* enable .*(exact-app|workbench-window)' "$CALLS"
}

@test "a run ends by starting console.service, after the exact step, and never restarts the Workbench window" {
  run_setup
  echo workbench-window.service >> "$CALLS.active"

  rerun

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  called "systemctl --user -M arch@ start console.service"
  [ "$(grep -nF 'exact-build.sh' "$CALLS" | cut -d: -f1)" -lt \
    "$(grep -nxF 'systemctl --user -M arch@ start console.service' "$CALLS" | cut -d: -f1)" ]
  run ! grep -E 'systemctl .*(restart|stop) .*workbench-window' "$CALLS"
}

@test "a Console that fails to start doesn't stop the run, which ends FAILED console" {
  FAKE_FAIL=console-start FAKE_HEAD_MOVES_TO=0000000000000000000000000000000000000000 run_setup
  [ "$status" -ne 0 ]
  grep -qxF "console.service didn't start; journalctl --user -u console.service -u exact-app.service -u workbench-window.service says why." \
    "$ROOT/var/log/omarchy-setup.log"
  # The checkout check still ran after it.
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE FAILED checkout_moved" ]

  FAKE_FAIL=console-start rerun

  [ "$status" -ne 0 ]
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE FAILED console" ]
}

@test "with the running kernel's modules gone, it leaves starting the Console to the reboot" {
  rm -r "$ROOT/usr/lib/modules/$KERNEL"

  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  run ! grep -F 'start console.service' "$CALLS"
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE READY $(commit) (rebooting into new kernel)" ]
}

@test "a HUD the Console started during the run, on the old copy, restarts on the new one after the build" {
  FAKE_HUD_STARTS_DURING_BUILD=1 run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  [ "$(grep -nF 'exact-build.sh' "$CALLS" | cut -d: -f1)" -lt \
    "$(grep -nxF 'systemctl --user -M arch@ restart exact-app.service' "$CALLS" | cut -d: -f1)" ]
}

@test "last-run.json records a first boot: its commit, times, seconds per step, free space and READY" {
  local before after
  before="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

  run_setup

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  after="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  [ "$(last_run 'del(.started_at, .ended_at, .steps)')" = \
    "{\"commit\":\"$(commit)\",\"mode\":\"first_boot\",\"total_s\":690.5,\"free_mib\":22000,\"result\":\"READY\"}" ]
  [ "$(last_run '.steps | with_entries(select(.value > 0))')" = '{"packages":90.5,"exact":600}' ]
  # Every step, in the order they ran.
  [ "$(last_run '.steps | keys_unsorted | join(" ")')" = \
    '"start lock packages analytics theme_engine first_theme system display linger user_services restarts exact console checkout_moved kernel"' ]
  jq -e --arg before "$before" --arg after "$after" \
    '$before <= .started_at and .started_at <= .ended_at and .ended_at <= $after' "$ROOT/var/lib/omarchy-setup/last-run.json"
  # capture-evidence.sh reads it as arch.
  [ "$(stat -c %a "$ROOT/var/lib/omarchy-setup/last-run.json")" = 644 ]
}

@test "last-run.json records a rerun as one" {
  run_setup
  rerun

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  [ "$(last_run '[.mode, .result, .total_s]')" = '["rerun","READY",690.5]' ]
}

@test "with a private umask, arch can still read last-run.json" {
  # A run before last-run.json existed may have left the folder private.
  mkdir -p "$ROOT/var/lib/omarchy-setup"
  chmod 700 "$ROOT/var/lib/omarchy-setup"

  (umask 077 && run_setup)

  [ "$(stat -c %a "$ROOT/var/lib/omarchy-setup")" = 755 ]
  [ "$(stat -c %a "$ROOT/var/lib/omarchy-setup/last-run.json")" = 644 ]
}

@test "last-run.json records a failed run, with the steps up to the one that failed" {
  FAKE_FAIL=pacman run_setup

  [ "$(last_run '[.mode, .result, .total_s, .free_mib]')" = '["first_boot","FAILED packages",90.5,null]' ]
  [ "$(last_run '.steps | keys_unsorted')" = '["start","lock","packages"]' ]

  # Two steps' failures wait for the end of the run.
  FAKE_FREE_MB=5000 run_setup
  [ "$(last_run '[.result, .free_mib]')" = '["FAILED exact",5000]' ]
  FAKE_FAIL=console-start run_setup
  [ "$(last_run .result)" = '"FAILED console"' ]
  FAKE_FAIL=df run_setup
  [ "$(last_run '[.result, .free_mib]')" = '["FAILED exact",null]' ]
}

@test "last-run.json is written before first boot reboots into a new kernel" {
  rm -r "$ROOT/usr/lib/modules/$KERNEL"
  printf '#!/usr/bin/env bash\ncp "$OMARCHY_ROOT/var/lib/omarchy-setup/last-run.json" "$FAKE_CALLS.at-reboot"\n' > "$FAKE_BIN/reboot"

  run_setup

  [ "$(jq -r .result "$CALLS.at-reboot")" = READY ]
}

@test "a run that never ends leaves no last-run.json of the run before it" {
  run_setup
  printf '#!/usr/bin/env bash\nkill -9 "$PPID"\n' > "$FAKE_BIN/pacman"

  rerun

  [ "$status" -ne 0 ]
  [ ! -e "$ROOT/var/lib/omarchy-setup/last-run.json" ]
}

@test "a run that can't write last-run.json does all the rest, then ends FAILED record" {
  # A folder in the way of the file it writes first.
  mkdir -p "$ROOT/var/lib/omarchy-setup/last-run.json.new"

  run_setup

  [ "$status" -ne 0 ]
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE FAILED record" ]
  called "systemctl --user -M arch@ start console.service"
}

# fake_sync [FAIL_AT]: a `sync` that logs what it is given and the result in
# last-run.json at that moment, and fails its FAIL_ATth call.
fake_sync() {
  cat > "$FAKE_BIN/sync" <<FAKE
#!/usr/bin/env bash
state="\$OMARCHY_ROOT/var/lib/omarchy-setup"
result="\$(jq -r .result "\$state/last-run.json" 2>/dev/null)"
paths="\$*"
echo "sync \${paths//"\$OMARCHY_ROOT/var/lib"/} \${result:-none}" >> "\$FAKE_CALLS"
[ "\$(grep -c '^sync' "\$FAKE_CALLS")" -ne "${1:-0}" ]
FAKE
  chmod +x "$FAKE_BIN/sync"
}

@test "last-run.json survives a power-off: its removal, content and name are each synced" {
  run_setup
  fake_sync

  rerun

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  # The state folder's own name too, as the first boot makes it.
  [ "$(grep -E '^(sync|pacman)' "$CALLS" | sed 's/^pacman.*/pacman/' | uniq)" = \
    "$(printf '%s\n' 'sync /omarchy-setup  none' pacman 'sync /omarchy-setup/last-run.json.new none' \
      'sync /omarchy-setup READY')" ]
}

@test "a run whose last-run.json can't be synced ends FAILED record and leaves none" {
  local fail_at
  for fail_at in 2 3; do
    fake_sync "$fail_at"

    rerun

    [ "$status" -ne 0 ]
    [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE FAILED record" ]
    [ ! -e "$ROOT/var/lib/omarchy-setup/last-run.json" ]
    # Nor after a power-off: the name that was there for a moment is gone.
    [ "$(grep '^sync' "$CALLS" | tail -n1)" = "sync /omarchy-setup none" ]
  done
}

@test "a run refused because another is going leaves last-run.json alone" {
  run_setup
  local before
  before="$(last_run .)"
  exec 8>> "$ROOT/run/omarchy-setup.lock"
  flock 8

  rerun

  [ "$status" -ne 0 ]
  [ "$(last_run .)" = "$before" ]
}

@test "a run that fails before it has the lock says so, and writes no record" {
  mkdir -p "$ROOT/run/omarchy-setup.lock" "$ROOT/var/lib/omarchy-setup"
  run_setup
  [ "$status" -ne 0 ]
  [ ! -e "$ROOT/var/lib/omarchy-setup/last-run.json" ]

  rm "$ROOT/proc/uptime"
  run_setup
  [ "$status" -ne 0 ]
  [ "$(tail -n1 "$ROOT/dev/console")" = "OMARCHY-LITE FAILED start" ]
}
