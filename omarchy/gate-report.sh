#!/usr/bin/env bash
# The M2 gate report (#48, decided in #39). Run it on the VM as `arch`, over
# IAP SSH, and paste what it prints into the "M2 bring-up" issue:
#
#   ~/uncharted-xo/omarchy/gate-report.sh
#
# It runs every check, never stopping at a failure, and prints one Markdown
# block: a PASS/FAIL line per check, then each check's raw output. It exits 1
# if any gate check failed; bring-up checks are recorded only. Nothing here
# writes the Writer's data/: the Python checks work on scratch copies.
set -uo pipefail

OMARCHY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$OMARCHY_DIR")"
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

THEME_NAME_FILE="$HOME/.local/state/omarchy/current/theme.name"
OMARCHY_SETUP_LOG="${OMARCHY_SETUP_LOG:-/var/log/omarchy-setup.log}"

GATE_LINES=""
GATE_FAILED=0
RECORD_LINES=""
RAW=""

# gate PASS|FAIL NAME DETAIL RAW: one gate check's line and raw output.
gate() {
  GATE_LINES+="- $1 $2: $3"$'\n'
  [ "$1" = PASS ] || GATE_FAILED=1
  raw "$2" "$4"
}

# record PASS|FAIL NAME DETAIL RAW: one bring-up check, recorded only.
record() {
  RECORD_LINES+="- $1 $2: $3"$'\n'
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

check_headless_monitor() {
  local out monitor seen instance=()
  # An SSH shell has no HYPRLAND_INSTANCE_SIGNATURE, and hyprctl won't guess:
  # ask the first (on the VM, the only) instance in $XDG_RUNTIME_DIR/hypr.
  [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ] || instance=(-i 0)
  out="$(hyprctl "${instance[@]}" monitors 2>&1)"
  # vkms's one connector (#65).
  monitor="$(grep -m 1 '^Monitor Virtual-1 ' <<< "$out")"
  if [ -n "$monitor" ]; then
    gate PASS "Virtual-1 in hyprctl monitors" "$monitor" "$out"
  else
    # Name what is there, to tell a wrong name from a missing output.
    seen="$(sed -n 's/^Monitor \([^ ]*\) .*/\1/p' <<< "$out" | paste -sd ' ')"
    gate FAIL "Virtual-1 in hyprctl monitors" "no Virtual-1 monitor; saw ${seen:-none}" "$out"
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

# The live capture and the readout timings, from `python -m analytics.gate`:
# its PASS/FAIL lines join the gate list as printed.
check_python() {
  local out status lines
  out="$(cd "$REPO_DIR/analytics" && "$OMARCHY_GATE_PYTHON" -m analytics.gate 2>&1)"
  status=$?
  lines="$(grep -E '^- (PASS|FAIL) ' <<< "$out")"
  if [ -n "$lines" ]; then
    GATE_LINES+="$lines"$'\n'
  else
    # A helper that ran no check must not let the gate pass without them.
    GATE_LINES+="- FAIL Python gate checks: python -m analytics.gate printed no checks"$'\n'
    GATE_FAILED=1
  fi
  if [ "$status" -ne 0 ]; then
    GATE_FAILED=1
    grep -q '^- FAIL ' <<< "$out" ||
      GATE_LINES+="- FAIL Python gate checks: python -m analytics.gate exited $status"$'\n'
  fi
  raw "python -m analytics.gate" "$out"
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

echo "## M2 gate report"
echo
echo "Commit \`$(git -C "$REPO_DIR" rev-parse HEAD 2>/dev/null || echo unknown)\`, run at $(date -u +%Y-%m-%dT%H:%M:%SZ)."
echo
if [ "$GATE_FAILED" -eq 0 ]; then echo "**Gate: PASS**"; else echo "**Gate: FAIL**"; fi
echo
echo "### Gate checks"
echo
printf '%s' "$GATE_LINES"
echo
echo "### Bring-up checks (record only)"
echo
printf '%s' "$RECORD_LINES"
echo
echo "### Raw output"
echo
printf '%s' "$RAW"
exit "$GATE_FAILED"
