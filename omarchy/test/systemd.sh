#!/usr/bin/env bash
# Checks what the offline tests' fake systemctl can only imitate, against real
# systemd in a throwaway Arch container: setup.sh's wait for seatd (#180), and
# hud-window-check's stops and restart of the HUD's unit (#186, #154). Needs
# Docker and the network (Arch's mirrors). CI's `omarchy` workflow runs it as:
#
#   omarchy/test/systemd.sh
#
# Arguments go to `docker run`, for a proxy's settings and CA
# (tools/cloud/README.md). It takes about a minute. The container is privileged,
# as systemd needs cgroups of its own, and is removed at the end.
set -euo pipefail

step() { printf '\n== %s\n' "$*"; }
fail() { echo "FAIL: $*" >&2; exit 1; }

if [ "${1:-}" != --inside ]; then
  repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
  container="uncharted-xo-systemd-$$"
  trap 'docker rm -f "$container" > /dev/null 2>&1' EXIT
  # A privileged container shares the host's devices, terminals and kernel
  # settings: no udev or login prompt, and /proc/sys is read-only, as systemd
  # would set Arch's sysctl.d there. systemd runs on cgroup v2 only, which a host
  # with v1 mounts elsewhere.
  # shellcheck disable=SC2016 # the container's own shell
  docker run -d --name "$container" --privileged --tmpfs /run -e container=docker -v "$repo:/src:ro" "$@" \
    archlinux:latest bash -c '
      ln -s /dev/null /etc/systemd/system/systemd-udevd.service
      ln -s /dev/null /etc/systemd/system/systemd-udev-trigger.service
      ln -s /dev/null /etc/systemd/system/getty.target
      mount --bind /proc/sys /proc/sys && mount -o remount,bind,ro /proc/sys
      if [ ! -e /sys/fs/cgroup/cgroup.controllers ]; then
        umount -R /sys/fs/cgroup && mount -t cgroup2 none /sys/fs/cgroup
      fi
      exec /usr/lib/systemd/systemd' > /dev/null
  # In the foreground, so that Ctrl-C stops it.
  status=0
  timeout --foreground 600 docker exec "$container" bash /src/omarchy/test/systemd.sh --inside || status=$?
  [ "$status" -ne 124 ] || fail "the check didn't finish in 600 s"
  exit "$status"
fi

step "A booted Arch with seatd, an arch user and the checkout"
for _ in $(seq 60); do
  [ ! -S /run/systemd/private ] || break
  sleep 1
done
[ -S /run/systemd/private ] || fail "systemd didn't start in 60 s"
timeout 60 systemctl is-system-running --wait || true
systemctl --version | head -n1
update-ca-trust
pacman -Syu --needed --noconfirm seatd openssh git jq diffutils > /dev/null
useradd -m arch
loginctl enable-linger arch
CHECKOUT=/home/arch/uncharted-xo
cp -a /src "$CHECKOUT"
chown -R arch:arch "$CHECKOUT"
# setup.sh reloads sshd for its drop-in.
systemctl start sshd.service

# setup.sh runs for real on this root, up to the step after seatd's: pacman and
# what it runs as arch do nothing, and loginctl fails, which ends the run there.
FAKES=/opt/fakes
mkdir "$FAKES"
printf '#!/bin/sh\n' | tee "$FAKES/pacman" > "$FAKES/runuser"
printf '#!/bin/sh\nexit 1\n' > "$FAKES/loginctl"
chmod +x "$FAKES"/*

# setup_ends LINE: setup.sh's run ends with LINE; its output is in $OUTPUT.
setup_ends() {
  OUTPUT="$(PATH="$FAKES:$PATH" bash "$CHECKOUT/omarchy/setup.sh" < /dev/null 2>&1)" && fail "setup.sh passed"
  [ "$(tail -n1 <<< "$OUTPUT")" = "$1" ] || fail "setup.sh didn't end $1: $(tail -n5 <<< "$OUTPUT")"
}

# seatd_runs COMMAND: from its next start on, seatd.service runs COMMAND.
seatd_runs() {
  printf '[Service]\nExecStart=\nExecStart=%s\n' "$1" > /etc/systemd/system/seatd.service.d/zz-test.conf
  systemctl daemon-reload
  systemctl stop seatd.service
  systemctl reset-failed seatd.service
}

step "setup.sh goes on once seatd listens, and on a rerun"
setup_ends "OMARCHY-LITE FAILED linger"
systemctl is-active --quiet seatd.service || fail "seatd isn't running"
setup_ends "OMARCHY-LITE FAILED linger"

step "setup.sh stops for a seatd that dies, with the socket of the last one left behind"
systemctl kill -s KILL seatd.service
seatd_runs "/bin/sh -c 'sleep 0.2; exit 1'"
[ -S /run/seatd.sock ] || python3 -c 'import socket; socket.socket(socket.AF_UNIX).bind("/run/seatd.sock")' ||
  fail "no leftover socket to test with"
setup_ends "OMARCHY-LITE FAILED display"
grep "seatd isn't running.*journalctl -u seatd" <<< "$OUTPUT" || fail "setup.sh doesn't name seatd"

step "setup.sh stops for a seatd that runs but never listens"
seatd_runs "/usr/bin/sleep infinity"
setup_ends "OMARCHY-LITE FAILED display"
grep "its unit is active.*journalctl -u seatd" <<< "$OUTPUT" || fail "setup.sh doesn't name seatd"

# --- hud-window-check, as arch, with a HUD that only sleeps ---

UNITS=/home/arch/.config/systemd/user
WORK=/home/arch/check
runuser -u arch -- mkdir -p "$UNITS" "$WORK/bin" /home/arch/.local/lib/exact-app
cat > /home/arch/.local/lib/exact-app/exact-app <<'FAKE'
#!/bin/sh
exec /usr/bin/sleep infinity
FAKE
printf '[Service]\nType=exec\nExecStart=/home/arch/.local/lib/exact-app/exact-app\n' > "$UNITS/exact-app.service"
# Both HUD units' windows, by the PIDs systemd gives; $WORK/seen keeps each PID
# exact-app had.
cat > "$WORK/bin/hyprctl" <<'FAKE'
#!/bin/bash
[ "$1" = clients ] || { echo ok; exit; }
pid="$(systemctl --user show -p MainPID --value exact-app)"
echo "$pid" >> "$HOME/check/seen"
vello="$(systemctl --user show -p MainPID --value hud-window-check-vello)"
jq -n --argjson pids "[$pid, $vello]" '[$pids[] | select(. != 0) | {pid: ., address: "0x\(.)", floating: false, size: [1, 1]}]'
FAKE
printf '#!/bin/sh\nexec /usr/bin/sleep 0.05\n' > "$WORK/bin/sleep"
printf '#!/bin/sh\nexit 7\n' | tee "$WORK/bin/curl" "$WORK/bin/wtype" > "$WORK/bin/grim"
chmod +x "$WORK"/bin/* /home/arch/.local/lib/exact-app/exact-app
# A live Hyprland, as live-hyprland finds it.
RUNTIME="/run/user/$(id -u arch)"
printf '#!/bin/bash\nwhile true; do /usr/bin/sleep 60; done\n' > "$WORK/Hyprland"
chmod +x "$WORK/Hyprland"
chown -R arch:arch /home/arch
as_arch() {
  runuser -u arch -- env HOME=/home/arch XDG_RUNTIME_DIR="$RUNTIME" \
    DBUS_SESSION_BUS_ADDRESS="unix:path=$RUNTIME/bus" PATH="$WORK/bin:$PATH" "$@"
}
for _ in $(seq 30); do
  [ ! -S "$RUNTIME/bus" ] || break
  sleep 1
done
[ -S "$RUNTIME/bus" ] || fail "arch's user manager didn't start in 30 s"
as_arch systemctl --user daemon-reload
as_arch "$WORK/Hyprland" &
sleep 1
as_arch mkdir -p "$RUNTIME/hypr/live_1"
printf '%s\nwayland-1\n' "$(pgrep -u arch -x Hyprland)" > "$RUNTIME/hypr/live_1/hyprland.lock"

hud_pid() { as_arch systemctl --user show -p MainPID --value exact-app; }
# window_check [COMMAND...]: one run; its output is in $OUTPUT, its status in
# $STATUS. The Writer is down and no window floats, so some lines always FAIL.
window_check() {
  rm -f "$WORK/seen"
  STATUS=0
  OUTPUT="$(as_arch "$@" "$CHECKOUT/omarchy/bin/hud-window-check" 2>&1)" || STATUS=$?
}
both_measured() {
  local painter
  for painter in tiny-skia vello; do
    grep -q "^- RECORD $painter time to window" <<< "$OUTPUT" || fail "$painter wasn't measured: $OUTPUT"
  done
  ! grep -q ' stopped: \|runs again' <<< "$OUTPUT" || fail "$OUTPUT"
}

step "hud-window-check measures a HUD of its own and starts the Console's again"
as_arch systemctl --user start exact-app
before="$(hud_pid)"
window_check
both_measured
# The first look at the windows, for floating ones, comes after the stop.
! grep -qx "$before" "$WORK/seen" || fail "the HUD that ran before (PID $before) was there during the check"
as_arch systemctl --user is-active --quiet exact-app || fail "the Console's HUD doesn't run again"

step "hud-window-check cancelled by a hang-up starts the Console's HUD again"
window_check timeout -s HUP 1
[ -s "$WORK/seen" ] || fail "the run was cancelled before it began"
! grep -q 'RECORD vello CPU' <<< "$OUTPUT" || fail "the run ended before it was cancelled"
as_arch systemctl --user is-active --quiet exact-app || fail "the Console's HUD doesn't run again"

step "hud-window-check leaves a stopped HUD stopped"
as_arch systemctl --user stop exact-app
window_check
both_measured
[ "$(hud_pid)" = 0 ] || fail "a HUD runs that didn't before"

step "hud-window-check doesn't measure a HUD that systemd won't stop"
printf '[Unit]\nRefuseManualStop=yes\n' > "$WORK/refuse.conf"
install -D -o arch -g arch "$WORK/refuse.conf" "$UNITS/exact-app.service.d/refuse.conf"
as_arch systemctl --user daemon-reload
as_arch systemctl --user start exact-app
window_check
grep '^- FAIL exact-app stopped: ' <<< "$OUTPUT" || fail "no FAIL line: $OUTPUT"
! grep -q 'tiny-skia' <<< "$OUTPUT" || fail "tiny-skia was measured: $OUTPUT"
[ "$STATUS" -eq 1 ] || fail "it exited $STATUS"

echo
echo "systemd check passed."
