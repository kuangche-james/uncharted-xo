# shellcheck shell=bash
# Shared bats helpers for the setup.sh tests (#46).
#
# Each test runs omarchy/setup.sh as a black box against a throwaway root
# ($OMARCHY_ROOT). The system commands it drives (pacman, systemctl, loginctl,
# runuser, chown, id, uname, modprobe, usermod, reboot, df, sleep) are fakes on PATH that
# only append their command line to $CALLS, and to stderr as
# `fake: <command line>` so the log shows it in order. FAKE_FAIL=<command> makes that fake exit 1. The fake
# systemctl remembers the units it started or restarted, and `is-active`
# answers from that, as on a VM where the last run left them running;
# FAKE_ACTIVATING=<unit> makes it answer `activating` for that unit; a system
# daemon-reload copies the system units as they are then to $CALLS.loaded; a
# Hyprland restart stops exact-app.service, as its BindsTo does. The fake
# usermod remembers the groups it added arch to, and `id -nG` lists them. The
# fake df answers FAKE_FREE_MB (default 22000) MiB free. $ROOT/proc/uptime is
# the clock setup.sh times its steps with, and only three fakes move it on:
# pacman by 90.5 s, exact-build.sh's runuser by 600 s, and sleep, which is
# instant, by its argument. Once enabled, seatd runs as PID 700 and listens on
# its socket, by /proc/700/net/unix. FAKE_SEATD=dead makes it die after the first
# look at it, FAKE_SEATD=no-socket never listen, FAKE_SEATD=slow listen 3 s after
# its start.

TEST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OMARCHY_DIR="$(dirname "$TEST_DIR")"
REPO_DIR="$(dirname "$OMARCHY_DIR")"

# The running kernel the fake uname reports; setup() gives it a modules folder.
KERNEL=6.18.1-arch1-1

setup() {
  # Set by a git hook, these would point git at the caller's repository.
  unset "${!GIT_@}"
  WORK="$(mktemp -d)"
  ROOT="$WORK/root"
  FAKE_BIN="$WORK/bin"
  CALLS="$WORK/calls"
  mkdir -p "$ROOT/dev" "$ROOT/proc" "$ROOT/usr/lib/modules/$KERNEL" "$FAKE_BIN"
  : > "$ROOT/dev/console"
  echo "1000.00 3900.00" > "$ROOT/proc/uptime"
  : > "$CALLS"

  local cmd
  for cmd in pacman systemctl loginctl runuser chown id uname modprobe usermod reboot df sleep; do
    cat > "$FAKE_BIN/$cmd" <<FAKE
#!/usr/bin/env bash
printf '%s\n' "$cmd \$*" >> "\$FAKE_CALLS"
printf 'fake: %s\n' "$cmd \$*" >&2
case "$cmd \$*" in
  pacman*) advance=9050 ;;
  runuser*exact-build.sh*) advance=60000 ;;
  sleep*) advance="\$(awk -v s="\$1" 'BEGIN {printf "%d", s * 100}')" ;;
  *) advance= ;;
esac
if [ -n "\$advance" ]; then
  read -r up _ < "\$OMARCHY_ROOT/proc/uptime"
  up=\$(( \${up/./} + advance ))
  echo "\${up%??}.\${up: -2} 3900.00" > "\$OMARCHY_ROOT/proc/uptime"
fi
# FAKE_FAIL=id fails only id -u, the call after the user units are written.
[ "$cmd" = id ] && [ "\$1" = -nG ] && { echo arch \$(cat "\$FAKE_CALLS.groups" 2>/dev/null); exit 0; }
[ "\${FAKE_FAIL:-}" = "$cmd" ] && exit 1
# FAKE_FAIL=exact-build fails only the runuser call that runs exact-build.sh.
[ "$cmd" = runuser ] && [ "\${FAKE_FAIL:-}" = exact-build ] && [[ "\$*" == *exact-build.sh* ]] && exit 1
# FAKE_HUD_STARTS_DURING_BUILD=1: exact-app.service becomes active while
# exact-build.sh runs, as when Hyprland's start in this run brought up the
# Console on the old copy.
[ "$cmd" = runuser ] && [ -n "\${FAKE_HUD_STARTS_DURING_BUILD:-}" ] && [[ "\$*" == *exact-build.sh* ]] && echo exact-app.service >> "\$FAKE_CALLS.active"
# FAKE_FAIL=exact-app-restart fails only the restart of exact-app.service.
[ "$cmd" = systemctl ] && [ "\${FAKE_FAIL:-}" = exact-app-restart ] && [[ " \$* " == *" restart exact-app.service "* ]] && exit 1
# FAKE_FAIL=console-start fails only the start of console.service.
[ "$cmd" = systemctl ] && [ "\${FAKE_FAIL:-}" = console-start ] && [[ " \$* " == *" start console.service "* ]] && exit 1
if [ "$cmd" = systemctl ]; then
  case " \$* " in
    " daemon-reload ")
      rm -rf "\$FAKE_CALLS.loaded"
      cp -r "\$OMARCHY_ROOT/etc/systemd/system" "\$FAKE_CALLS.loaded" ;;
    *" is-active "*)
      unit="\${*: -1}"
      if [ "\$unit" = "\${FAKE_ACTIVATING:-}" ]; then state=activating
      elif grep -qx -- "\$unit" "\$FAKE_CALLS.active" 2>/dev/null; then state=active
      else state=inactive; fi
      [[ " \$* " == *" --quiet "* ]] || echo "\$state"
      [ "\$state" = active ]; exit ;;
    *" start "* | *" restart "*)
      # exact-app.service has BindsTo=hyprland-headless.service: a Hyprland
      # restart stops it.
      if [[ " \$* " == *" restart "*"hyprland-headless.service "* ]] && [ -e "\$FAKE_CALLS.active" ]; then
        sed -i '/^exact-app\.service\$/d' "\$FAKE_CALLS.active"
      fi
      for arg in "\$@"; do
        [[ \$arg == *.service ]] && echo "\$arg" >> "\$FAKE_CALLS.active"
      done ;;
  esac
fi
sockets="\$OMARCHY_ROOT/proc/700/net/unix"
listen() {
  mkdir -p "\${sockets%/*}"
  echo "0000000000000000: 00000002 00000000 00010000 0001 01 14567 /run/seatd.sock" > "\$sockets"
}
case "$cmd \$*" in
  "systemctl enable --now seatd.service")
    cp "\$OMARCHY_ROOT/proc/uptime" "\$FAKE_CALLS.seatd"
    [ -n "\${FAKE_SEATD:-}" ] || listen ;;
  systemctl*" show "*seatd.service)
    read -r up _ < "\$OMARCHY_ROOT/proc/uptime"
    read -r start _ < "\$FAKE_CALLS.seatd"
    if [ "\${FAKE_SEATD:-}" = slow ] && [ \$(( \${up/./} - \${start/./} )) -ge 300 ]; then listen; fi
    if [ "\${FAKE_SEATD:-}" = dead ] && [ -e "\$FAKE_CALLS.looked" ]; then
      printf 'MainPID=0\nActiveState=failed\n'
    else
      printf 'MainPID=700\nActiveState=active\n'
    fi
    : > "\$FAKE_CALLS.looked" ;;
esac
[ "$cmd" = uname ] && [ "\${1:-}" = -r ] && echo "\$FAKE_KERNEL"
[ "$cmd" = usermod ] && tr , "\\n" <<< "\$2" >> "\$FAKE_CALLS.groups"
[ "$cmd" = id ] && echo 1000
[ "$cmd" = df ] && printf 'Avail\n%s\n' "\${FAKE_FREE_MB:-22000}"
exit 0
FAKE
    chmod +x "$FAKE_BIN/$cmd"
  done

  # git is real, except that with FAKE_HEAD_MOVES_TO set, `rev-parse HEAD`
  # answers that after its first call: the checkout moved during the run.
  cat > "$FAKE_BIN/git" <<'FAKE'
#!/usr/bin/env bash
if [ -n "${FAKE_HEAD_MOVES_TO:-}" ] && [ "${*: -2}" = "rev-parse HEAD" ]; then
  if [ -e "$FAKE_CALLS.git" ]; then echo "$FAKE_HEAD_MOVES_TO"; exit 0; fi
  : > "$FAKE_CALLS.git"
fi
exec /usr/bin/git "$@"
FAKE
  chmod +x "$FAKE_BIN/git"
}

teardown() {
  rm -rf "$WORK"
}

# setup_env: the environment setup.sh runs in, as `env` arguments.
setup_env() {
  printf '%s\n' \
    PATH="$FAKE_BIN:/usr/bin:/bin" \
    OMARCHY_ROOT="$ROOT" \
    FAKE_CALLS="$CALLS" \
    FAKE_KERNEL="$KERNEL" \
    FAKE_FAIL="${FAKE_FAIL:-}" \
    FAKE_HEAD_MOVES_TO="${FAKE_HEAD_MOVES_TO:-}" \
    FAKE_SEATD="${FAKE_SEATD:-}" \
    FAKE_ACTIVATING="${FAKE_ACTIVATING:-}" \
    FAKE_FREE_MB="${FAKE_FREE_MB:-22000}" \
    FAKE_HUD_STARTS_DURING_BUILD="${FAKE_HUD_STARTS_DURING_BUILD:-}" \
    ${OMARCHY_CONTAINER:+OMARCHY_CONTAINER="$OMARCHY_CONTAINER"}
}

# run_setup: runs setup.sh with no terminal (as cloud-init does), stderr apart.
run_setup() {
  local -a envs
  mapfile -t envs < <(setup_env)
  run --separate-stderr env -i "${envs[@]}" bash "$OMARCHY_DIR/setup.sh" < /dev/null
}

# commit: the commit setup.sh should report.
commit() {
  git -C "$REPO_DIR" rev-parse HEAD
}

# called PATTERN: true if a fake recorded a call matching the ERE PATTERN
# (anchored to the whole line).
called() {
  grep -qxE "$1" "$CALLS"
}

# run_setup_on_terminal: runs setup.sh with a terminal on stdin, as the owner
# does over SSH. Output (stdout and stderr together) is in $output.
run_setup_on_terminal() {
  local -a envs
  mapfile -t envs < <(setup_env)
  run script -qec "$(printf '%q ' env -i "${envs[@]}" bash "$OMARCHY_DIR/setup.sh")" /dev/null
}

# snapshot: every path under $ROOT with its type, size, mode, mtime, link
# target and content hash, except the log and console, which each run appends,
# last-run.json, which each run replaces (with it, its folder's mtime), and the
# clock.
snapshot() {
  (cd "$ROOT" && find . -path ./var/log/omarchy-setup.log -prune -o -path ./dev/console -prune \
    -o -path ./proc -prune -o -name last-run.json -prune \
    -o -path ./var/lib/omarchy-setup -printf '%p %y %m\n' -o -printf '%p %y %s %m %T@ %l\n' | sort
   find . -type f ! -path ./var/log/omarchy-setup.log ! -path ./dev/console ! -path './proc/*' \
     ! -name last-run.json -print0 | sort -z | xargs -0 -r md5sum)
}

# last_run JQ: JQ of the record the last run left. Adding 0 drops the trailing
# zeros that some versions of jq keep.
last_run() {
  jq -c "walk(if type == \"number\" then . + 0 else . end) | $1" "$ROOT/var/lib/omarchy-setup/last-run.json"
}

# rerun: clears the call record, then runs setup.sh again.
rerun() {
  : > "$CALLS"
  run_setup
}

# log_line PATTERN: the number of the first log line matching ERE PATTERN.
log_line() {
  grep -nE "$1" "$ROOT/var/log/omarchy-setup.log" | head -n1 | cut -d: -f1
}
