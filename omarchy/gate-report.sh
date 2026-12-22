#!/usr/bin/env bash
# The gate report: M3's checks (#93, decided in #82 Q1-Q4, Q6 and Q8), then
# M2's (#48, decided in #39) as regression lines. Run it on the VM as `arch`,
# over IAP SSH, in the foreground while you watch noVNC, and paste what it
# prints into the "M3 bring-up" issue:
#
#   ~/uncharted-xo/omarchy/gate-report.sh
#
# It runs every check, never stopping at a failure, and prints one Markdown
# block: a PASS/FAIL line per check, the owner's line, then each check's raw
# output. The same block goes to ~/gate.md. It exits 1 if any gate check
# failed; bring-up checks are recorded only. Nothing here writes the Writer's
# data/: the Python checks work on scratch copies. The smoke test and the
# keyboard check change the Surface State through the Writer's API, which
# saves it, and both put it back.
set -uo pipefail

OMARCHY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$OMARCHY_DIR")"
# shellcheck source=/dev/null # cleanup_on_exit
source "$REPO_DIR/tools/shell/cleanup.sh" || exit 1
LVP_ICD=/usr/share/vulkan/icd.d/lvp_icd.json
OMARCHY_GATE_PYTHON="${OMARCHY_GATE_PYTHON:-$REPO_DIR/analytics/.venv/bin/python}"
OMARCHY_PULSE_ENV="${OMARCHY_PULSE_ENV:-/etc/uncharted-xo/pulse.env}"

# The Writer's data folder, as every process finds it (#28 Q3). A non-login
# SSH command skips /etc/profile.d, so read the shared env file here too.
if [ -z "${TAIPEI_PULSE_DATA_DIR:-}" ] && [ -r "$OMARCHY_PULSE_ENV" ]; then
  set -a
  # shellcheck source=/dev/null
  . "$OMARCHY_PULSE_ENV"
  set +a
fi

OMARCHY_HUD_WINDOW_CHECK="${OMARCHY_HUD_WINDOW_CHECK:-$OMARCHY_DIR/bin/hud-window-check}"
WRITER=http://127.0.0.1:8787
# exact-app's dev build, which omarchy/exact-build.sh leaves in place.
OMARCHY_HUD_DEV_BINARY="${OMARCHY_HUD_DEV_BINARY:-$REPO_DIR/exact-app/target/host-dev/exact-app-linux}"
# Exact's checkout at exact-app/exact.pin, as omarchy/exact-build.sh makes it.
OMARCHY_EXACT_DIR="${OMARCHY_EXACT_DIR:-$HOME/exact}"
# rustup and the tools `exact setup` installs live in ~/.cargo/bin, which
# profile.sh adds for login shells only; an SSH command reads no profile.
case ":$PATH:" in
  *":$HOME/.cargo/bin:"*) ;;
  *) PATH="$HOME/.cargo/bin:$PATH" ;;
esac

# As hud-window-check: pam_systemd sets it over SSH, other shells may not.
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"

THEME_NAME_FILE="$HOME/.local/state/omarchy/current/theme.name"
OMARCHY_SETUP_LOG="${OMARCHY_SETUP_LOG:-/var/log/omarchy-setup.log}"

GATE_LINES=""
GATE_FAILED=0
RECORD_LINES=""
RAW=""

# gate PASS|FAIL NAME DETAIL RAW: one gate check's line and raw output. An
# empty DETAIL leaves the line at its name.
gate() {
  GATE_LINES+="- $1 $2${3:+: $3}"$'\n'
  [ "$1" = PASS ] || GATE_FAILED=1
  raw "$2" "$4"
}

# record PASS|FAIL NAME DETAIL RAW: one bring-up check, recorded only.
record() {
  RECORD_LINES+="- $1 $2${3:+: $3}"$'\n'
  raw "$2" "$4"
}

# units_verdict OUT UNIT...: PASS when `systemctl is-active UNIT...` printed
# `active` for every unit. Its exit status won't do: it is 0 when any one is.
units_verdict() {
  local out="$1"
  shift
  if [ "$(grep -cx active <<< "$out")" -eq "$#" ]; then echo PASS; else echo FAIL; fi
}

# raw NAME TEXT: a check's raw output, folded under its name.
raw() {
  RAW+="<details><summary>$1</summary>"$'\n\n''```'$'\n'"$2"$'\n''```'$'\n'"</details>"$'\n'
}

check_lavapipe() {
  local out device
  out="$(VK_ICD_FILENAMES="$LVP_ICD" vulkaninfo --summary 2>&1)"
  device="$(sed -n 's/^[[:space:]]*deviceName[[:space:]]*= //p' <<< "$out" | head -n 1)"
  if [[ $device == llvmpipe* ]]; then
    gate PASS "Lavapipe in vulkaninfo" "$device" "$out"
  else
    gate FAIL "Lavapipe in vulkaninfo" "deviceName is '${device:-missing}', not llvmpipe" "$out"
  fi
}

# live_hyprctl NAME ARG...: sets HYPRCTL_OUT to what `hyprctl ARG...` prints
# for the live Hyprland. With none, or when hyprctl fails, the gate NAME fails
# and so does this. An SSH shell names no instance, and `-i 0` or an inherited
# signature may be one that crashed.
live_hyprctl() {
  local name="$1" session status
  shift
  if ! session="$("$OMARCHY_DIR/bin/live-hyprland")"; then
    HYPRCTL_OUT="no live Hyprland instance in $XDG_RUNTIME_DIR/hypr"
    gate FAIL "$name" "$HYPRCTL_OUT" "$HYPRCTL_OUT"
    return 1
  fi
  HYPRCTL_OUT="$(HYPRLAND_INSTANCE_SIGNATURE="${session% *}" hyprctl "$@" 2>&1)"
  status=$?
  [ "$status" -eq 0 ] || gate FAIL "$name" "hyprctl exited $status" "$HYPRCTL_OUT"
  return "$status"
}

check_headless_monitor() {
  local monitor seen
  live_hyprctl "Virtual-1 in hyprctl monitors" monitors || return
  # vkms's one connector (#65).
  monitor="$(grep -m 1 '^Monitor Virtual-1 ' <<< "$HYPRCTL_OUT")"
  if [ -n "$monitor" ]; then
    gate PASS "Virtual-1 in hyprctl monitors" "$monitor" "$HYPRCTL_OUT"
  else
    # Name what is there, to tell a wrong name from a missing output.
    seen="$(sed -n 's/^Monitor \([^ ]*\) .*/\1/p' <<< "$HYPRCTL_OUT" | paste -sd ' ')"
    gate FAIL "Virtual-1 in hyprctl monitors" "no Virtual-1 monitor; saw ${seen:-none}" "$HYPRCTL_OUT"
  fi
}

# A blurry HUD's known cause on this stack is a scaled monitor (#82 Q6): every
# monitor must be at scale 1.0. Adding 0 makes jq print 1.00 as 1.
check_monitor_scale() {
  local monitors
  live_hyprctl "monitor scale 1.0" -j monitors || return
  monitors="$(jq -r '[.[] | "\(.name) at \(.scale + 0)"] | join(", ")' <<< "$HYPRCTL_OUT" 2>/dev/null)"
  if [ -z "$monitors" ]; then
    gate FAIL "monitor scale 1.0" "no monitors in hyprctl -j monitors" "$HYPRCTL_OUT"
  elif jq -e 'all(.[]; .scale == 1)' <<< "$HYPRCTL_OUT" > /dev/null 2>&1; then
    gate PASS "monitor scale 1.0" "$monitors" "$HYPRCTL_OUT"
  else
    gate FAIL "monitor scale 1.0" "$monitors" "$HYPRCTL_OUT"
  fi
}

# Every listener on port 5900 must be 127.0.0.1: wayvnc on any other address
# would be reachable without the IAP tunnel.
check_vnc_bind() {
  local out binds status
  out="$(ss -Hltn 'sport = :5900' 2>&1)"
  status=$?
  if [ "$status" -ne 0 ]; then
    gate FAIL "wayvnc listens on 127.0.0.1:5900 only" "ss exited $status" "$out"
    return
  fi
  binds="$(awk '{ print $4 }' <<< "$out" | sort -u | paste -sd ' ')"
  if [ "$binds" = 127.0.0.1:5900 ]; then
    gate PASS "wayvnc listens on 127.0.0.1:5900 only" "$binds" "$out"
  else
    gate FAIL "wayvnc listens on 127.0.0.1:5900 only" "listening on '${binds:-nothing}'" "$out"
  fi
}

check_display_units() {
  local out
  out="$(systemctl --user is-active hyprland-headless wayvnc 2>&1)"
  gate "$(units_verdict "$out" hyprland-headless wayvnc)" "hyprland-headless and wayvnc active" "$(paste -sd ' ' <<< "$out")" "$out"
}

# gate_exit NAME DIR COMMAND...: a gate that passes when COMMAND, run in DIR,
# exits 0. The detail is its last line of output, which states the result.
gate_exit() {
  local name="$1" dir="$2" out status last
  shift 2
  out="$(cd "$dir" && "$@" 2>&1)"
  status=$?
  last="$(grep . <<< "$out" | tail -n 1)"
  if [ "$status" -eq 0 ]; then
    gate PASS "$name" "$last" "$out"
  else
    gate FAIL "$name" "exited $status; $last" "$out"
  fi
}

# Exact's Linux readiness table (#82 Q1): rustup, Rust, Bun, node_modules.
check_exact_setup() {
  gate_exit "exact setup --check --platform linux" "$OMARCHY_EXACT_DIR" \
    bun scripts/exact.mjs setup --check --platform linux
}

# exact-app's smoke test against the running Writer (#82 Q1): the three zones,
# a District tap that changes the Surface State, and a screenshot. It drives
# the dev build headless, through Exact's agent. app.test.contract starts from
# YouBike and All Taipei and leaves the Writer there, so the owner's saved
# Surface State is set to that first and put back after, pass or fail.
check_smoke_test() {
  local name="bun exact.mjs test linux (smoke test)" original
  if ! original="$(surface_state)"; then
    gate FAIL "$name" "Writer unreachable on $WRITER" "GET $WRITER/kpi failed"
    return
  fi
  # From here the saved state is this check's to put back, also when the run
  # is cancelled (clean_up).
  SMOKE_ORIGINAL="$original"
  if set_surface_state '{"district":null,"layer":"YouBike"}'; then
    EXACT="$OMARCHY_EXACT_DIR" gate_exit "$name" "$REPO_DIR/exact-app" bun exact.mjs test linux
  else
    gate FAIL "$name" "POST /filter to start from YouBike and All Taipei failed" ""
  fi
  # A failed POST may still have been applied, so put it back anyway.
  set_surface_state "$original"
  SMOKE_ORIGINAL=""
  if [ "$(surface_state)" = "$original" ]; then
    gate PASS "Surface State restored after the smoke test" "" "$original"
  else
    gate FAIL "Surface State restored after the smoke test" "$original not put back" "$original"
  fi
}

# The Surface State on the Writer, as {district, layer}.
surface_state() {
  curl -fsS --max-time 5 "$WRITER/kpi" | jq -ce '.state | {district, layer}'
}

set_surface_state() {
  curl -fsS --max-time 5 -X POST -H 'Content-Type: application/json' -d "$1" "$WRITER/filter" > /dev/null
}

# check_painter PAINTER NAME: one headless EXACT_SMOKE run of the dev build
# (#82 Q4). It passes when the host painted with PAINTER, so a gpu run that fell
# back to the CPU fails, and booted with `error none`. Exact prints both lines
# (host/painted/src/app.rs at the pin). WAYLAND_DISPLAY is unset and
# NODEVICE_SELECT=1 keeps Mesa's device-select layer out of a vello run (F1).
check_painter() {
  local painter="$1" name="headless $2 painter (EXACT_PAINTER=$1)" out status painter_line boot
  out="$(cd "$REPO_DIR/exact-app" && env -u WAYLAND_DISPLAY EXACT_PAINTER="$painter" EXACT_SMOKE=1 \
    NODEVICE_SELECT=1 timeout 300 "$OMARCHY_HUD_DEV_BINARY" 2>&1)"
  status=$?
  painter_line="$(grep -m 1 '^painter: ' <<< "$out")"
  boot="$(grep -m 1 '^boot ' <<< "$out")"
  if [ -z "$painter_line" ]; then
    gate FAIL "$name" "exited $status, no painter line" "$out"
  elif [ "$status" -eq 0 ] && [[ $painter_line =~ ^painter:\ $painter($|\ ) && $boot == *"; error none" ]]; then
    gate PASS "$name" "$painter_line; $boot" "$out"
  elif [ "$status" -ne 0 ]; then
    gate FAIL "$name" "exited $status; $painter_line; $boot" "$out"
  else
    gate FAIL "$name" "$painter_line; $boot" "$out"
  fi
}

# The 30 GB disk is not grown (#81 Q5): setup.sh's exact step fails with
# under 5 GiB free in the home folder, so say how much the next build has.
# Measured as setup.sh does, in MiB, shown in tenths of a GiB rounded down:
# df -BG rounds up, so 4.1 GiB would read as 5G.
check_free_space() {
  local out free_mb free=unknown result=FAIL
  out="$(df -B1M --output=avail "$HOME" 2>&1)"
  free_mb="$(awk 'END { print $NF }' <<< "$out")"
  if [[ $free_mb =~ ^[0-9]+$ ]]; then
    free="$((free_mb * 10 / 1024 / 10)).$((free_mb * 10 / 1024 % 10)) GiB"
    [ "$free_mb" -lt 5120 ] || result=PASS
  fi
  record "$result" "free space in ~ for the next Exact build" "$free (5 GiB needed)" "$out"
}

# Exact checked out at the commit exact-app builds against (exact-app/exact.pin).
check_exact_pin() {
  local pin head at result=FAIL
  pin="$(sed -n 's/^EXACT_SHA=//p' "$REPO_DIR/exact-app/exact.pin")"
  head="$(git -C "$OMARCHY_EXACT_DIR" rev-parse HEAD 2>/dev/null)" || head=""
  at="${head:0:12}"
  [ -z "$pin" ] || [ "$head" != "$pin" ] || result=PASS
  record "$result" "Exact checkout at exact.pin" \
    "pin ${pin:0:12}, ${OMARCHY_EXACT_DIR/#"$HOME"/\~} at ${at:-no commit}" "pin $pin"$'\n'"HEAD ${head:-none}"
}

# The live capture and the readout timings, from `python -m analytics.gate`:
# its PASS/FAIL lines join the gate list as printed.
check_python() {
  local out status
  out="$(cd "$REPO_DIR/analytics" && "$OMARCHY_GATE_PYTHON" -m analytics.gate 2>&1)"
  status=$?
  copy_gate_lines "Python gate checks" "python -m analytics.gate" "$out" "$status"
}

# copy_gate_lines NAME COMMAND OUT STATUS: a helper's `- PASS|FAIL` lines join
# the gate list as printed, and its `- RECORD` lines the record list. A helper
# that ran no check, or exited non-zero with no FAIL line, fails the gate under
# NAME: it must not let the gate pass without its checks.
copy_gate_lines() {
  local name="$1" command="$2" out="$3" status="$4" lines records
  lines="$(grep -E '^- (PASS|FAIL) ' <<< "$out")"
  records="$(grep -E '^- RECORD ' <<< "$out")"
  if [ -n "$lines" ]; then
    GATE_LINES+="$lines"$'\n'
    grep -q '^- FAIL ' <<< "$lines" && GATE_FAILED=1
  else
    GATE_LINES+="- FAIL $name: $command printed no checks"$'\n'
    GATE_FAILED=1
  fi
  [ -z "$records" ] || RECORD_LINES+="$records"$'\n'
  if [ "$status" -ne 0 ]; then
    GATE_FAILED=1
    grep -q '^- FAIL ' <<< "$out" ||
      GATE_LINES+="- FAIL $name: $command exited $status"$'\n'
  fi
  raw "$command" "$out"
}

# The window and keyboard checks (#92): both painters in a Hyprland window,
# and the keyboard against the Writer's Surface State. Time to window, CPU and
# RSS come back as RECORD lines.
check_hud_window() {
  local out status
  out="$("$OMARCHY_HUD_WINDOW_CHECK" 2>&1)"
  status=$?
  copy_gate_lines "HUD window checks" "hud-window-check" "$out" "$status"
}

# The Writer logs one `Pulse Snapshot <ISO time>: {origins}` line per capture,
# a contract with this script (analytics-design.md § 7).
check_writer_journal() {
  local name="Writer's latest Pulse Snapshot under 2 minutes old with YouBike live"
  local out line captured captured_s origins age
  out="$(journalctl --user -u writer.service -o cat --no-pager -n 1000 2>&1)"
  line="$(grep -E 'Pulse Snapshot [0-9]' <<< "$out" | tail -n 1)"
  if [ -z "$line" ]; then
    gate FAIL "$name" "no Pulse Snapshot line in the Writer's journal" "$(tail -n 20 <<< "$out")"
    return
  fi
  captured="$(sed -E 's/.*Pulse Snapshot ([^ ]+): .*/\1/' <<< "$line")"
  origins="${line#*"Pulse Snapshot $captured: "}"
  if ! captured_s="$(date -d "$captured" +%s 2>/dev/null)"; then
    gate FAIL "$name" "unreadable capture time '$captured'" "$line"
    return
  fi
  age=$(( $(date +%s) - captured_s ))
  if [ "$age" -lt 120 ] && [[ $origins == *"'YouBike': 'live'"* ]]; then
    gate PASS "$name" "$age s old, origins $origins" "$line"
  else
    gate FAIL "$name" "$age s old, origins $origins" "$line"
  fi
}

check_user_units() {
  local out
  out="$(systemctl --user is-active writer hyprland-headless wayvnc workbench 2>&1)"
  record "$(units_verdict "$out" writer hyprland-headless wayvnc workbench)" "writer, hyprland-headless, wayvnc and workbench active" \
    "$(paste -sd ' ' <<< "$out")" "$out"
}

check_theme_name() {
  local name
  name="$(cat "$THEME_NAME_FILE" 2>&1)"
  local result=FAIL
  [ "$name" != tokyo-night ] || result=PASS
  record "$result" "theme.name is tokyo-night" "$name" "$name"
}

check_theme_api() {
  local name="GET /theme is not the fallback" out
  if ! out="$(curl -fsS --max-time 5 http://127.0.0.1:8787/theme 2>&1)"; then
    record FAIL "$name" "no answer from 127.0.0.1:8787" "$out"
  elif grep -q '"is_fallback": false' <<< "$out"; then
    record PASS "$name" '"is_fallback": false' "$out"
  else
    record FAIL "$name" "the Tokyo Night fallback" "$out"
  fi
}

# GCE's 30 GB disk is 30 GiB; the root filesystem is a little smaller. Free
# space is recorded for the M3 disk check (grow before `exact setup` if low).
check_disk() {
  local out size free
  out="$(df -BG --output=size,avail / 2>&1)"
  read -r size free < <(tail -n 1 <<< "$out")
  local result=FAIL
  if [[ ${size%G} =~ ^[0-9]+$ ]] && (( ${size%G} >= 27 && ${size%G} <= 31 )); then
    result=PASS
  fi
  record "$result" "root disk about 30 GB" "size $size, free $free" "$out"
}

check_cjk_font() {
  local out status count first
  out="$(fc-list :lang=zh-tw 2>&1)"
  status=$?
  count="$(grep -c . <<< "$out")"
  if [ "$status" -ne 0 ]; then
    record FAIL "a Traditional Chinese font" "fc-list exited $status" "$out"
  elif [ "$count" -ge 1 ]; then
    first="$(head -n 1 <<< "$out" | sed 's/^[^:]*: //; s/[:,].*//')"
    record PASS "a Traditional Chinese font" "$count font$([ "$count" -eq 1 ] || echo s), first $first" "$out"
  else
    record FAIL "a Traditional Chinese font" "no font for zh-tw" "$out"
  fi
}

check_setup_log() {
  local line
  line="$(grep -E '^OMARCHY-LITE (READY|FAILED)' "$OMARCHY_SETUP_LOG" 2>/dev/null | tail -n 1)"
  if [ -z "$line" ]; then
    record FAIL "last setup line is READY" "no OMARCHY-LITE line in the setup log" \
      "$(tail -n 5 "$OMARCHY_SETUP_LOG" 2>&1)"
  else
    local result=FAIL
    [[ $line != "OMARCHY-LITE READY "* ]] || result=PASS
    record "$result" "last setup line is READY" "$line" "$line"
  fi
}

# clean_up: a run cancelled during the smoke test puts the saved Surface
# State back. Ctrl-C and a hang-up reach the test too, as it is in the same
# group.
# shellcheck disable=SC2329 # run by cleanup_on_exit
clean_up() {
  [ -z "$SMOKE_ORIGINAL" ] || set_surface_state "$SMOKE_ORIGINAL"
}
SMOKE_ORIGINAL=""
cleanup_on_exit clean_up

# M3 first (#93, decided in #82), then M2's checks as regression lines.
check_monitor_scale
check_exact_setup
check_smoke_test
check_painter cpu tiny-skia
check_painter gpu vello
check_hud_window
check_exact_pin
check_free_space
M3_GATE_LINES="$GATE_LINES" M3_RECORD_LINES="$RECORD_LINES"
GATE_LINES="" RECORD_LINES=""

check_lavapipe
check_headless_monitor
check_vnc_bind
check_display_units
check_python
check_writer_journal
check_user_units
check_theme_name
check_theme_api
check_disk
check_cjk_font
check_setup_log

# report: the Markdown block the owner pastes into the bring-up issue.
report() {
  echo "## M3 gate report"
  echo
  echo "Commit \`$(git -C "$REPO_DIR" rev-parse HEAD 2>/dev/null || echo unknown)\`, run at $(date -u +%Y-%m-%dT%H:%M:%SZ)."
  echo
  if [ "$GATE_FAILED" -eq 0 ]; then echo "**Gate: PASS**"; else echo "**Gate: FAIL**"; fi
  echo
  echo "### Gate checks"
  echo
  echo "#### M3"
  echo
  printf '%s' "$M3_GATE_LINES"
  echo
  echo "#### M2 regression"
  echo
  printf '%s' "$GATE_LINES"
  echo
  echo "### Bring-up checks (record only)"
  echo
  echo "#### M3"
  echo
  printf '%s' "$M3_RECORD_LINES"
  echo
  echo "#### M2 regression"
  echo
  printf '%s' "$RECORD_LINES"
  echo
  echo "### Owner checks"
  echo
  echo "- OWNER crisp in noVNC (tick in the bring-up issue)"
  echo
  echo "### Raw output"
  echo
  printf '%s' "$RAW"
}

# Printed and kept in ~/gate.md, which the next run replaces. A report that
# can't be saved fails the run, whatever the gate said.
if ! report | tee "$HOME/gate.md"; then
  echo "gate-report: could not save the report to $HOME/gate.md" >&2
  exit 1
fi
exit "$GATE_FAILED"
