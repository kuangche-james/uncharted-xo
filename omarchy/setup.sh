#!/usr/bin/env bash
# Turns arch-base-xo into Omarchy-Lite (#46; decided in #38).
#
# Run as root: `sudo bash omarchy/setup.sh`. cloud-init runs it once at first
# boot; the owner can re-run it at any time, and a second run changes nothing but
# last-run.json. It logs to /var/log/omarchy-setup.log and ends with one console
# line, `OMARCHY-LITE READY <commit>` or `OMARCHY-LITE FAILED <step>`.
#
# OMARCHY_ROOT (default empty, i.e. /) prefixes every path it writes; the
# offline tests point it at a throwaway folder.
#
# OMARCHY_CONTAINER=1 is container mode, for CI's Arch container: it writes
# every file and adds arch's groups, but skips everything that needs a booted
# systemd or kernel (enabling and restarting units, linger, modprobe, sshd
# reload, reboot).
set -euo pipefail

ROOT="${OMARCHY_ROOT:-}"
CONTAINER="${OMARCHY_CONTAINER:-}"
OMARCHY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$OMARCHY_DIR")"
LOG="$ROOT/var/log/omarchy-setup.log"
CONSOLE="$ROOT/dev/console"

# The checkout belongs to arch and this runs as root, so git needs to be told
# the folder is safe.
COMMIT="$(git -c safe.directory="$REPO_DIR" -C "$REPO_DIR" rev-parse HEAD)"

mkdir -p "$(dirname "$LOG")"
exec > >(tee -a "$LOG") 2>&1
TEE_PID=$!
# On exit, let tee finish writing the log before the script returns.
trap 'exec >&- 2>&-; wait "$TEE_PID"' EXIT

# say LINE: the final status line, on the console (the serial port on GCE) and
# in the log.
say() {
  echo "$1"
  { echo "$1" > "$CONSOLE"; } 2>/dev/null || true
}

# setup.sh's own state: pending-<group> marks a changed file whose service has
# not been reloaded or restarted yet, so a run that fails in between leaves
# the restart to the next run; first-boot-done marks a run that finished;
# last-run.json is the last run's record (record_run).
STATE="$ROOT/var/lib/omarchy-setup"
FIRST_BOOT=
free_mb=

# uptime_cs: hundredths of a second since boot. First boot may set the wall
# clock while a step runs.
uptime_cs() {
  local up
  read -r up _ < "$ROOT/proc/uptime"
  echo "$((10#${up/./}))"
}

# step NAME: the run is now in step NAME, so a failure anywhere names it.
# STEPS holds "NAME CS" for each step so far, CS being the uptime at its start.
STEPS=()
step() {
  local now
  STEP="$1"
  now="$(uptime_cs)"
  STEPS+=("$1 $now")
}

# seconds CS: hundredths of a second as seconds.
seconds() { printf '%d.%02d' $(($1 / 100)) $(($1 % 100)); }

# record_run RESULT: last-run.json, the rebuild record that M4's evidence keeps
# (#124 Q5). By hand, as a first boot that fails early has no jq. Synced, as a
# Spot VM can lose power at any time; if that fails, no record is left.
record_run() {
  local end ended_at entry i next steps=''
  end="$(uptime_cs)" || return
  ended_at="$(utc_now)" || return
  for i in "${!STEPS[@]}"; do
    entry="${STEPS[i]}"
    next="${STEPS[i + 1]:-end $end}"
    steps+="${steps:+, }\"${entry% *}\": $(seconds $((${next#* } - ${entry#* })))"
  done
  {
    printf '{"commit": "%s", "mode": "%s",\n' "$COMMIT" "$([ -n "$FIRST_BOOT" ] && echo first_boot || echo rerun)"
    printf ' "started_at": "%s", "ended_at": "%s", "total_s": %s,\n' \
      "$STARTED_AT" "$ended_at" "$(seconds $((end - ${STEPS[0]#* })))"
    printf ' "steps": {%s},\n "free_mib": %s, "result": "%s"}\n' "$steps" "${free_mb:-null}" "$1"
  } > "$STATE/last-run.json.new" || return
  if ! { chmod 644 "$STATE/last-run.json.new" && sync "$STATE/last-run.json.new" &&
    mv -T "$STATE/last-run.json.new" "$STATE/last-run.json" && sync "$STATE"; }; then
    rm -f "$STATE/last-run.json"
    sync "$STATE"
    return 1
  fi
}

utc_now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

STEP=start
set -E
trap 'say "OMARCHY-LITE FAILED $STEP"; exit 1' ERR
STARTED_AT="$(utc_now)"
step start

# One run at a time: an owner rerun must not overlap first boot or another
# rerun, or their restart bookkeeping could cross.
step lock
mkdir -p "$ROOT/run"
exec 9>> "$ROOT/run/omarchy-setup.lock"
# A refusal goes to the caller and the log only: the console line is first
# boot's, and up.sh's poll would read a rerun's FAILED as first boot's result.
flock -n 9 || { echo "Another setup.sh run is still going; this one changed nothing."; exit 1; }

ARCH_HOME=/home/arch
# arch reads last-run.json in it, whatever umask the owner has.
install -d -m 755 "$STATE"
[ -e "$STATE/first-boot-done" ] || FIRST_BOOT=1
# A run that never ends leaves no record, rather than the run's before it.
rm -f "$STATE/last-run.json"
sync "$STATE" "$(dirname "$STATE")"
trap 'record_run "FAILED $STEP" || true; say "OMARCHY-LITE FAILED $STEP"; exit 1' ERR

# put SRC DEST MODE [GROUP]: installs SRC at $ROOT/DEST with MODE unless it is
# already there unchanged, so a rerun leaves files (and their times) alone; a
# wrong mode alone is fixed in place. When it writes, it marks GROUP pending.
put() {
  local dest="$ROOT$2"
  if cmp -s "$1" "$dest"; then
    [ "$(stat -c %a "$dest")" = "$3" ] || chmod "$3" "$dest"
    return 0
  fi
  [ -n "${4:-}" ] && touch "$STATE/pending-$4"
  install -D -m "$3" "$1" "$dest"
}

# pending GROUP: true if a file of GROUP changed since its service last
# reloaded or restarted. settled GROUP clears that.
pending() { [ -e "$STATE/pending-$1" ]; }
settled() { rm -f "$STATE/pending-$1"; }


# link TARGET DEST: makes $ROOT/DEST a symlink to TARGET, unless it is one.
link() {
  local dest="$ROOT$2"
  [ "$(readlink "$dest" 2>/dev/null)" = "$1" ] && return 0
  mkdir -p "$(dirname "$dest")"
  ln -sfn "$1" "$dest"
}

# live CMD...: runs CMD, except in container mode.
live() {
  [ -n "$CONTAINER" ] || "$@"
}

# user_systemctl ARGS...: systemctl for arch's user manager, except in
# container mode.
user_systemctl() {
  live systemctl --user -M arch@ "$@"
}

# running UNIT: true if arch's user manager has UNIT active. Never in
# container mode, where nothing runs.
running() {
  [ -z "$CONTAINER" ] && systemctl --user -M arch@ is-active --quiet "$1"
}

# kernel_modules_present: true if the running kernel still has its modules (a
# `pacman -Syu` that installed a new kernel removes them until a reboot), and
# always in container mode, which has no kernel of its own to check.
kernel_modules_present() {
  [ -n "$CONTAINER" ] || [ -d "$ROOT/usr/lib/modules/$(uname -r)" ]
}

# arch_in GROUP: true if arch is in GROUP.
arch_in() {
  grep -qx "$1" <<< "$(id -nG arch | tr ' ' '\n')"
}

# wait_for_seatd: returns once seatd runs and listens on its socket. Its unit is
# Type=simple, so its start succeeds even if seatd dies right after (#180), and a
# dead seatd leaves its socket's file behind. So look at the sockets of the
# process: the unit has a network namespace of its own, which `ss` can't see.
# 00010000 is the flag of a listening one.
wait_for_seatd() {
  local now deadline='' unit state
  while true; do # shell-lint: allowed, uptime_cs below reads the time since boot
    unit="$(systemctl show -p ActiveState -p MainPID seatd.service || true)"
    state="$(sed -n 's/^ActiveState=//p' <<< "$unit")"
    if [ "$state" = active ] && grep -qs ' 00010000 .* /run/seatd\.sock$' \
      "$ROOT/proc/$(sed -n 's/^MainPID=//p' <<< "$unit")/net/unix"; then
      return 0
    fi
    now="$(uptime_cs)"
    [ -n "$deadline" ] || deadline=$((now + 1000))
    [ "$now" -lt "$deadline" ] || break
    sleep 0.2
  done
  echo "seatd isn't running and listening on /run/seatd.sock after 10 s (its unit is ${state:-in no known state}), so the desktop can't start; journalctl -u seatd says why."
  return 1
}

# list FILE: the entries of a one-per-line list, without comments or blanks.
list() {
  grep -vE '^[[:space:]]*(#|$)' "$1"
}

step packages
mapfile -t packages < <(list "$OMARCHY_DIR/packages")
pacman -Syu --needed --noconfirm "${packages[@]}"

step analytics
runuser -u arch -- uv --directory "$REPO_DIR/analytics" sync --locked

# The vendored theme engine (#35, #45; rules in omarchy/README.md): the two
# scripts and the stand-ins in /usr/local/bin, the themes in arch's config.
# OMARCHY_PATH stays unset.
step theme_engine
put "$OMARCHY_DIR/vendor/bin/omarchy-theme-set" /usr/local/bin/omarchy-theme-set 755
put "$OMARCHY_DIR/vendor/bin/omarchy-hook" /usr/local/bin/omarchy-hook 755
while IFS= read -r name; do
  link /usr/bin/true "/usr/local/bin/$name"
done < <(list "$OMARCHY_DIR/stand-ins")
for theme in "$OMARCHY_DIR"/vendor/themes/*/; do
  name="$(basename "$theme")"
  put "$theme/colors.toml" "$ARCH_HOME/.config/omarchy/themes/$name/colors.toml" 644
done
# Every theme switch tells the Writer (#133).
put "$OMARCHY_DIR/hooks/theme-set" "$ARCH_HOME/.config/omarchy/hooks/theme-set" 755
chown -R arch:arch "$ROOT$ARCH_HOME/.config"

# The starting theme (#38 Q5), so the Writer starts with a real colors.toml.
# A theme chosen later is never overwritten. The hook fails here at first
# boot, with no Writer yet to tell; omarchy-hook carries on past that.
step first_theme
if [ ! -e "$ROOT$ARCH_HOME/.local/state/omarchy/current/theme.name" ]; then
  runuser -u arch -- env OMARCHY_THEME_WAIT=1 /usr/local/bin/omarchy-theme-set tokyo-night
fi

# Process sketch items (#28): the shared env file, sshd's ClientAlive and the
# idle poweroff timer, all system-wide.
step system
put "$OMARCHY_DIR/config/pulse.env" /etc/uncharted-xo/pulse.env 644
put "$OMARCHY_DIR/config/profile.sh" /etc/profile.d/uncharted-xo.sh 644
put "$OMARCHY_DIR/config/sshd-client-alive.conf" /etc/ssh/sshd_config.d/50-client-alive.conf 644 sshd
put "$OMARCHY_DIR/bin/omarchy-idle-check" /usr/local/bin/omarchy-idle-check 755
# The Console's launcher and its tiles' wait (#131), run by arch's units.
put "$OMARCHY_DIR/bin/console-launch" /usr/local/bin/console-launch 755
put "$OMARCHY_DIR/bin/console-wait" /usr/local/bin/console-wait 755
put "$OMARCHY_DIR/system/omarchy-idle.service" /etc/systemd/system/omarchy-idle.service 644
put "$OMARCHY_DIR/system/omarchy-idle.timer" /etc/systemd/system/omarchy-idle.timer 644
live systemctl daemon-reload
live systemctl enable --now omarchy-idle.timer
if pending sshd; then
  live systemctl reload sshd.service
  settled sshd
fi

# Hyprland's display (#65). The VM has no GPU, so vkms makes a virtual DRM
# device. arch's user unit has no logind session, so seatd hands it the seat;
# arch needs the seat group for seatd's socket, and the video group because
# Hyprland's renderer opens /dev/dri/card0 itself (vkms has no render node).
step display
put "$OMARCHY_DIR/system/vkms.conf" /etc/modules-load.d/vkms.conf 644
# With the running kernel's modules gone (a new kernel), vkms loads at the
# reboot the kernel step asks for.
if kernel_modules_present; then
  live modprobe vkms
fi
# A running seatd keeps its socket; the drop-in matters at its next start.
put "$OMARCHY_DIR/system/seatd-run.conf" /etc/systemd/system/seatd.service.d/run.conf 644
live systemctl daemon-reload
live systemctl enable --now seatd.service
live wait_for_seatd
if ! arch_in seat || ! arch_in video; then
  # A running user manager keeps its old groups until it restarts.
  touch "$STATE/pending-usergroups"
  usermod -aG seat,video arch
fi

# arch's user services run without a login.
step linger
live loginctl enable-linger arch

# arch's four always-on services (#38 Q3, Q4), our Hyprland config and the
# on-demand exact-app.service.
step user_services
# Whether exact-app runs now, before a Hyprland or user manager restart below
# stops it (BindsTo): the exact step restarts it if so.
exact_app_was_running=
if running exact-app.service; then
  exact_app_was_running=1
fi
USER_UNITS=(writer.service hyprland-headless.service wayvnc.service workbench.service)
put "$OMARCHY_DIR/user/writer.service" "$ARCH_HOME/.config/systemd/user/writer.service" 644
put "$OMARCHY_DIR/user/workbench.service" "$ARCH_HOME/.config/systemd/user/workbench.service" 644
put "$OMARCHY_DIR/user/hyprland-headless.service" "$ARCH_HOME/.config/systemd/user/hyprland-headless.service" 644 hyprland
put "$OMARCHY_DIR/config/hypr/hyprland.lua" "$ARCH_HOME/.config/hypr/hyprland.lua" 644 hyprland
put "$OMARCHY_DIR/user/wayvnc.service" "$ARCH_HOME/.config/systemd/user/wayvnc.service" 644 wayvnc
# exact-app's unit is installed but not enabled (#81 Q7); the exact step
# below restarts it.
put "$OMARCHY_DIR/user/exact-app.service" "$ARCH_HOME/.config/systemd/user/exact-app.service" 644
# The Console (#131): console.service, enabled, starts both tiles whenever
# Hyprland starts. The Workbench's Chromium window is installed but never
# enabled, and never restarted here, so an open Workbench page survives.
put "$OMARCHY_DIR/user/console.service" "$ARCH_HOME/.config/systemd/user/console.service" 644
put "$OMARCHY_DIR/user/workbench-window.service" "$ARCH_HOME/.config/systemd/user/workbench-window.service" 644
chown -R arch:arch "$ROOT$ARCH_HOME/.config"
# Linger starts arch's user manager in the background; wait for it. A manager
# already up (or still starting) from before arch joined its groups restarts
# instead, which also restarts Hyprland and wayvnc with the files written above.
arch_uid="$(id -u arch)"
manager_state=inactive
[ -n "$CONTAINER" ] || manager_state="$(systemctl is-active "user@$arch_uid.service" || true)"
if pending usergroups && [ "$manager_state" != inactive ] && [ "$manager_state" != failed ]; then
  echo "WARNING: arch joined the seat and video groups. Restarting arch's user services so they get them: the VNC session will drop."
  systemctl restart "user@$arch_uid.service"
  settled hyprland
  settled wayvnc
else
  live systemctl start "user@$arch_uid.service"
fi
settled usergroups
user_systemctl daemon-reload
user_systemctl enable "${USER_UNITS[@]}"
user_systemctl enable console.service

# Reruns (#38 Q6): the Writer and the Workbench always restart, to pick up new
# code. Hyprland and wayvnc restart only when their own files changed, since
# that drops the owner's VNC session; otherwise they are only started (a no-op
# when running). A changed service that is not running (first boot, or it
# stopped) is only started, with no warning; each group is decided on its own.
step restarts
user_systemctl restart writer.service workbench.service
if pending hyprland && running hyprland-headless.service; then
  echo "WARNING: Hyprland's unit or config changed. Restarting Hyprland and wayvnc: the VNC session will drop."
  user_systemctl restart hyprland-headless.service wayvnc.service
elif pending wayvnc && running wayvnc.service; then
  echo "WARNING: wayvnc's unit changed. Restarting wayvnc: the VNC session will drop."
  user_systemctl restart wayvnc.service
else
  user_systemctl start hyprland-headless.service wayvnc.service
fi
settled hyprland
settled wayvnc

# Exact and exact-app (#90; decided in #81): omarchy/exact-build.sh, as arch,
# once the desktop is up, so a long or failed build doesn't hold it back.
# runuser reads no profile, so ~/.cargo/bin goes on PATH here (#81 Q3).
# Container mode builds nothing: CI's container checks the packages only.
step exact
# One of the two steps (with console) whose failure waits for the end of the
# run: the M2 desktop doesn't need the HUD, so the checkout check and first
# boot's kernel reboot still happen, and the run then ends `FAILED exact`.
exact_failed=
if [ -z "$CONTAINER" ]; then
  # The lines after the build run even when it fails: the free space is what
  # most likely ran out, and the last good copy still runs.
  build_ok=1
  runuser -u arch -- env PATH="$ARCH_HOME/.cargo/bin:$PATH" bash "$OMARCHY_DIR/exact-build.sh" || build_ok=
  # exact-app runs only on demand (#81 Q7): if it was running when this run
  # began, or the Console started it during this run (on the old copy, when
  # Hyprland started), it restarts, on the new copy if the build made one; if
  # not, it is left as it is. A failed restart fails the step, not the run.
  if [ -n "$exact_app_was_running" ] || running exact-app.service; then
    user_systemctl restart exact-app.service || {
      echo "exact-app.service didn't restart; journalctl --user -u exact-app says why."
      exact_failed=1
    }
  fi
  # The 30 GB disk is not grown (#81 Q5): say what is left, and fail below
  # 5 GiB so the next build doesn't fill it. Tenths of a GiB, rounded down.
  # A df that fails or prints no number fails the step, not the run.
  free_mb="$(df --output=avail -B1M "$ROOT$ARCH_HOME" | tail -n1 | tr -d ' ')" || free_mb=
  case "$free_mb" in
    '' | *[!0-9]*)
      echo "Couldn't measure the free space in $ARCH_HOME."
      free_mb=
      exact_failed=1
      ;;
    *)
      printf 'Free space in %s after the exact step: %d.%d GiB\n' "$ARCH_HOME" \
        $((free_mb * 10 / 1024 / 10)) $((free_mb * 10 / 1024 % 10))
      if [ "$free_mb" -lt 5120 ]; then
        echo "Less than 5 GiB free in $ARCH_HOME: free some space (old builds, ~/hudspike) before the next run."
        exact_failed=1
      fi
      ;;
  esac
  if [ -z "$build_ok" ]; then
    echo "exact-build.sh failed; its output is above."
    exact_failed=1
  fi
fi

# The Console (#131, decided in #122 Q9). Hyprland's start above already
# started console.service (it is wanted by Hyprland), but at first boot that
# was before the build, so the HUD tile failed to start and so did the
# Console. Starting it is a no-op when it is up (even if a tile stopped
# after a good start), and reruns console-launch when it failed. Last, so
# the HUD tile gets this run's build. Like a failed
# exact step, a failed Console doesn't stop the run: the desktop works without
# it, so the checks below still happen, and the run then ends FAILED console.
# With the running kernel's modules gone, vkms isn't loaded and Hyprland
# can't start, so the Console waits for the reboot below, which starts it
# (it is wanted by Hyprland).
step console
console_failed=
if kernel_modules_present; then
  user_systemctl start console.service || {
    echo "console.service didn't start; journalctl --user -u console.service -u exact-app.service -u workbench-window.service says why."
    console_failed=1
  }
fi

# Every file above came from $COMMIT only if the checkout didn't move during
# the run (an owner `git checkout` while first boot was still going).
step checkout_moved
now="$(git -c safe.directory="$REPO_DIR" -C "$REPO_DIR" rev-parse HEAD)"
[ "$now" = "$COMMIT" ] || { echo "The checkout moved from $COMMIT to $now during this run. Rerun setup.sh."; false; }

# cloud-init's `pacman -Syu` may have installed a new kernel, which leaves the
# running kernel without its modules until a reboot. At first boot (no
# terminal, and no run has finished before) reboot into it; the units are
# enabled, so they start on their own. Otherwise, only say so.
step kernel
kernel_ok=
if kernel_modules_present; then
  kernel_ok=1
fi
[ -e "$STATE/first-boot-done" ] || touch "$STATE/first-boot-done"
# A failed exact or console step (above) ends the run FAILED, after
# everything else; exact first, since a HUD with no build fails the Console.
result="READY $COMMIT"
if [ -n "$exact_failed" ]; then
  result="FAILED exact"
elif [ -n "$console_failed" ]; then
  result="FAILED console"
fi
record_run "${result%" $COMMIT"}" || {
  echo "Couldn't write $STATE/last-run.json."
  [[ $result == FAILED* ]] || result="FAILED record"
}
if [ -n "$kernel_ok" ]; then
  say "OMARCHY-LITE $result"
elif [ -t 0 ] || [ -z "$FIRST_BOOT" ]; then
  echo "WARNING: the running kernel's modules are gone (a new kernel was installed). Reboot soon: sudo reboot"
  say "OMARCHY-LITE $result"
else
  say "OMARCHY-LITE $result (rebooting into new kernel)"
  reboot
fi
[[ $result != FAILED* ]] || exit 1
