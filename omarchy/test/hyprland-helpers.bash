# shellcheck shell=bash
# Shared bats helpers: Hyprland's instance folders in $RUNTIME/hypr, as
# $XDG_RUNTIME_DIR holds them on the VM. The suite sets WORK (its scratch
# folder) and RUNTIME, and calls stop_hyprland in its teardown.

# live_hyprland SIGNATURE: a running Hyprland, whose hyprland.lock names its
# PID and Wayland socket. The stand-in is a script named Hyprland, so its
# process name matches; it waits on a FIFO with bash's own `read`, as a
# symlinked `sleep` is refused by multicall coreutils (uutils).
live_hyprland() {
  mkfifo "$WORK/hyprland-fifo"
  # shellcheck disable=SC2016 # the stand-in's own $1
  printf '#!/bin/bash\nread -r -t 300 _ <> "$1"\n' > "$WORK/Hyprland"
  chmod +x "$WORK/Hyprland"
  "$WORK/Hyprland" "$WORK/hyprland-fifo" 3>&- &
  HYPRLAND_PID=$!
  mkdir -p "$RUNTIME/hypr/$1"
  printf '%s\nwayland-1\n' "$HYPRLAND_PID" > "$RUNTIME/hypr/$1/hyprland.lock"
}

# crashed_hyprland SIGNATURE [SOCKET]: the folder a crashed Hyprland leaves
# behind, whose lock names a PID no process has.
crashed_hyprland() {
  local pid=99999
  while [ -d "/proc/$pid" ]; do pid=$(( pid + 1 )); done
  mkdir -p "$RUNTIME/hypr/$1"
  printf '%s\n%s\n' "$pid" "${2:-wayland-1}" > "$RUNTIME/hypr/$1/hyprland.lock"
}

# stop_hyprland: ends the stand-in, if there is one.
stop_hyprland() {
  [ -z "${HYPRLAND_PID:-}" ] || kill "$HYPRLAND_PID" 2>/dev/null || true
}
