#!/usr/bin/env bash
# The gate report: M4's checks (#137, decided in #126 Q1-Q3), then M3's (#93,
# decided in #82 Q1-Q4, Q6 and Q8) and M2's (#48, decided in #39) as regression
# lines. Run it on the VM as `arch`, over IAP SSH, in the foreground while you
# watch noVNC, and paste what it prints into the "M4 bring-up" issue:
#
#   ~/uncharted-xo/omarchy/gate-report.sh
#
# It runs every check, never stopping at a failure, and prints one Markdown
# block: a PASS/FAIL line per check, the owner's lines, then each check's raw
# output. The same block goes to ~/gate.md, and to ~/m4-stage/ with the
# screenshots and timings capture-evidence.sh (#138) picks up. It exits 1 if
# any gate check failed; bring-up checks are recorded only.
#
# Nothing here writes the Writer's data/: the Python checks work on scratch
# copies, and the Surface State and theme change only through the Writer's API
# and omarchy-theme-set. The run puts the Surface State and the Console's HUD
# back and leaves the theme on tokyo-night, also when it is cancelled. While one
# run is going, a second one refuses to start and changes nothing (#169).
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
# Where the scripted checks and exact-app's smoke test start from.
BASELINE='{"district":null,"layer":"YouBike"}'
# The live theme switch goes from dark to light, so it shows (#126 Q2).
ALT_THEME=catppuccin-latte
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

# What capture-evidence.sh (#138) picks up: the screenshots, the end-to-end
# test's summary, the scripted window and this report.
STAGE="$HOME/m4-stage"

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

# What the theme switch and an open Workbench page rely on (#122 Q5, Q7).
check_theme_hook() {
  local hook="$HOME/.config/omarchy/hooks/theme-set" result=FAIL
  [ ! -x "$hook" ] || result=PASS
  record "$result" "theme-set hook executable" "${hook/#"$HOME"/\~}" "$(ls -l "$hook" 2>&1)"
}

check_hash_seed() {
  local name="workbench.service sets PYTHONHASHSEED=0" out
  if out="$(systemctl --user show -p Environment --value workbench 2>&1)" && [[ " $out " == *" PYTHONHASHSEED=0 "* ]]; then
    record PASS "$name" "" "$out"
  else
    record FAIL "$name" "$out" "$out"
  fi
}

# The Console's launcher and its two tiles (#131).
check_console_units() {
  local out
  out="$(systemctl --user is-active console exact-app workbench-window 2>&1)"
  gate "$(units_verdict "$out" console exact-app workbench-window)" \
    "console, exact-app and workbench-window active" "$(paste -sd ' ' <<< "$out")" "$out"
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

# ask_hyprland ARG...: sets HYPRCTL_OUT to what `hyprctl ARG...` prints for the
# live Hyprland. With none, or when hyprctl fails, it fails and HYPRCTL_ERROR
# says why. An SSH shell names no instance, and `-i 0` or an inherited
# signature may be one that crashed.
ask_hyprland() {
  local session status
  if ! session="$("$OMARCHY_DIR/bin/live-hyprland")"; then
    HYPRCTL_ERROR="no live Hyprland instance in $XDG_RUNTIME_DIR/hypr"
    HYPRCTL_OUT="$HYPRCTL_ERROR"
    return 1
  fi
  HYPRCTL_OUT="$(HYPRLAND_INSTANCE_SIGNATURE="${session% *}" timeout 10 hyprctl "$@" 2>&1)"
  status=$?
  HYPRCTL_ERROR="hyprctl exited $status"
  return "$status"
}

# live_hyprctl NAME ARG...: ask_hyprland, failing the gate NAME when it fails.
live_hyprctl() {
  local name="$1"
  shift
  ask_hyprland "$@" && return
  gate FAIL "$name" "$HYPRCTL_ERROR" "$HYPRCTL_OUT"
  return 1
}

# split_verdict: `PASS|FAIL DETAIL` for the windows in HYPRCTL_OUT (`hyprctl
# -j clients`): the HUD left of the Workbench's Chromium on one workspace,
# neither floating, not overlapping, and as wide as each other to 4 px.
split_verdict() {
  # input: with no JSON at all, jq fails instead of printing nothing.
  jq -rn '
    def place: "\(.size[0])x\(.size[1]) at \(.at[0]),\(.at[1]) on workspace \(.workspace.id)"
      + if .floating then ", floating" else "" end;
    input
    | map(select(.class == "tw.uncharted.taipeipulse")) as $huds
    | map(select(.class == "chrome-127.0.0.1__-Default")) as $workbenches
    | if ($huds | length) != 1 or ($workbenches | length) != 1 then
        "FAIL \($huds | length) HUD and \($workbenches | length) Workbench windows"
      else
        $huds[0] as $hud | $workbenches[0] as $workbench
        | (if $hud.workspace.id == $workbench.workspace.id
              and ($hud.floating or $workbench.floating | not)
              and $hud.at[0] + $hud.size[0] <= $workbench.at[0]
              and ($hud.size[0] - $workbench.size[0] | fabs) <= 4
          then "PASS" else "FAIL" end)
          + " HUD \($hud | place); Workbench \($workbench | place)"
      end' <<< "$HYPRCTL_OUT" 2>/dev/null || echo "FAIL unreadable hyprctl -j clients"
}

# check_split NAME SECONDS: the gate NAME, which waits up to SECONDS for the
# split, as a tile that has just started has no window yet. It fails without it.
check_split() {
  local verdict deadline
  deadline=$(( $(date +%s) + $2 ))
  while true; do
    if ask_hyprland -j clients; then verdict="$(split_verdict)"; else verdict="FAIL $HYPRCTL_ERROR"; fi
    [[ $verdict != PASS* ]] && [ "$(date +%s)" -lt "$deadline" ] || break
    sleep 1
  done
  gate "${verdict%% *}" "$1" "${verdict#* }" "$HYPRCTL_OUT"
  [[ $verdict == PASS* ]]
}

# The live filter and theme switch, with a screenshot of the Console at each
# stop, then the end-to-end test (#126 Q2). Each step is a gate of its own, and
# fails if the Console's HUD stopped during it (#168): a Commit Verdict covers
# the Workbench only, and restore_console would hide a crash.
# scripted-window.json says when they ran, for the evidence's session labels
# (#136).
check_scripted() {
  local started_at
  started_at="$(utc_now)"
  DETAIL=""
  # What hud_up compares with, or why it can't.
  HUD_PID="$(systemctl --user show -p MainPID --value exact-app 2>&1)"
  # Once saved, the Surface State is this run's to put back, also when it is
  # cancelled (clean_up).
  if ORIGINAL_STATE="$(surface_state)"; then
    show_baseline
    gate_step $? "Console on tokyo-night, YouBike / All Taipei"
    select_state '{"district":"中正區","layer":"YouBike"}' && settle && screenshot console-filtered-district.png
    gate_step $? "live filter to 中正區 / YouBike"
    select_state "$BASELINE" && settle
    gate_step $? "filter back to All Taipei"
    switch_theme "$ALT_THEME" && settle && screenshot console-theme-switched.png
    gate_step $? "live theme switch to $ALT_THEME"
    switch_theme tokyo-night && settle
    gate_step $? "theme back to tokyo-night"
  else
    gate FAIL "live filter and theme switch" "Writer unreachable on $WRITER" "GET $WRITER/kpi failed"
  fi
  check_e2e
  jq -n --arg started_at "$started_at" --arg ended_at "$(utc_now)" --arg alt_theme "$ALT_THEME" \
    '{started_at: $started_at, ended_at: $ended_at, alt_theme: $alt_theme}' > "$STAGE/scripted-window.json"
  [ -z "$ORIGINAL_STATE" ] || restore_state "Surface State restored after the M4 checks"
  # The end-to-end test drives a HUD of its own, so its lines say nothing of the
  # Console's, which also has to take its last commit and this restore.
  settle
  DETAIL="still PID $HUD_PID, with its window"
  gate_step 0 "Console's HUD up through the end-to-end test"
}

# The end-to-end driver test (#134): it saves its own three files in STAGE.
check_e2e() {
  local out status
  out="$(cd "$REPO_DIR/analytics" && "$OMARCHY_GATE_PYTHON" -m analytics.e2e \
    --exact-dir "$OMARCHY_EXACT_DIR" --out-dir "$STAGE" 2>&1)"
  status=$?
  copy_gate_lines "End-to-end driver test" "python -m analytics.e2e" "$out" "$status"
}

# Everything this run stages before its report, so a file an earlier run left
# never passes for this one's.
STAGED=(
  screenshots/console-baseline-tokyo-night.png
  screenshots/console-filtered-district.png
  screenshots/console-theme-switched.png
  e2e-district.png
  e2e-layer-Parking.png
  e2e-summary.json
  scripted-window.json
)

empty_stage() {
  local out
  out="$({ mkdir -p "$STAGE/screenshots" && cd "$STAGE" && rm -f gate.md "${STAGED[@]}"; } 2>&1)" ||
    gate FAIL "last run's files cleared from ~/m4-stage" "$(tail -n 1 <<< "$out")" "$out"
}

check_stage() {
  # shellcheck disable=SC2088 # a name to print, not a path
  local name="~/m4-stage has the 5 screenshots, e2e-summary.json and scripted-window.json"
  local file missing=""
  for file in "${STAGED[@]}"; do
    [ -s "$STAGE/$file" ] || missing+=" $file"
  done
  if [ -z "$missing" ]; then
    gate PASS "$name" "" "$(ls -lR "$STAGE")"
  else
    gate FAIL "$name" "missing or empty:$missing" "$(ls -lR "$STAGE" 2>&1)"
  fi
}

# hud-window-check starts the Console's HUD again only if it ran before, so make
# sure it's up, beside the Workbench, for the owner and for capture-evidence.sh.
restore_console() {
  local name="Console restored after the M3 regression" out
  if ! out="$(systemctl --user restart exact-app 2>&1)"; then
    gate FAIL "$name" "exact-app did not restart: ${out%%$'\n'*}" "$out"
    return
  fi
  # A HUD that dies before its window maps is still clean_up's to start.
  check_split "$name" 60 && HUD_STOPPED=""
}

# In milliseconds: cut down to whole seconds, ended_at could fall before the
# end-to-end test's last Surface Commit and leave it outside the window.
# Cut from %N, as not every date gets %3N right (Rust coreutils 0.10 doesn't).
utc_now() {
  local now
  now="$(date -u +%Y-%m-%dT%H:%M:%S.%N)" && echo "${now:0:23}Z"
}

# gate_step STATUS NAME: the gate NAME for the step that just ended with STATUS.
# The step leaves the line's detail in DETAIL: its screenshot, or why it failed.
# A step that ends without the Console's HUD fails, whatever its STATUS.
gate_step() {
  local result=FAIL
  if hud_up; then
    [ "$1" -ne 0 ] || result=PASS
  elif [ "$1" -eq 0 ]; then
    DETAIL="$HUD_ERROR"
  elif [ "$DETAIL" != "$HUD_ERROR" ]; then
    DETAIL+="; $HUD_ERROR"
  fi
  gate "$result" "$2" "$DETAIL" "${DETAIL:-confirmed}"
  DETAIL=""
}

# show_baseline: tokyo-night and YouBike / All Taipei on both Surfaces, then
# the screenshot. A Console already there is not touched.
show_baseline() {
  local changed="" theme_status state
  # Both answers before any change: a failed request is no other value.
  theme_is tokyo-night
  theme_status=$?
  if [ "$theme_status" -gt 1 ]; then
    DETAIL="GET /theme failed"
    return 1
  fi
  if ! state="$(surface_state)"; then
    DETAIL="Writer unreachable on $WRITER"
    return 1
  fi
  if [ "$theme_status" -eq 1 ]; then
    switch_theme tokyo-night || return
    changed=yes
  fi
  if [ "$state" != "$BASELINE" ]; then
    select_state "$BASELINE" || return
    changed=yes
  fi
  [ -z "$changed" ] || settle
  screenshot console-baseline-tokyo-night.png
}

# select_state STATE: sets the Surface State and waits until both Surfaces have it.
select_state() {
  if ! set_surface_state "$1"; then
    DETAIL="POST /filter $1 failed"
    return 1
  fi
  await_confirmed "{district, layer} == $1"
}

# theme_is NAME: the Writer serves theme NAME, not its fallback. Exits 1 when it
# serves another, and higher when it gives no readable answer.
theme_is() {
  local theme
  theme="$(curl -fsS --max-time 5 "$WRITER/theme")" || return 2
  jq -e --arg name "$1" '.name == $name and (.is_fallback | not)' <<< "$theme" > /dev/null
}

# switch_theme NAME: a real theme switch, waiting for the theme-set hook, until
# both Surfaces have the theme.
switch_theme() {
  local before out status
  if ! before="$(writer_state | jq -e .theme_version)"; then
    DETAIL="Writer unreachable on $WRITER"
    return 1
  fi
  # Until tokyo-night is back, it is this run's to put back (clean_up).
  THEME_CHANGED=yes
  out="$(set_theme "$1" 2>&1)"
  status=$?
  if [ "$status" -ne 0 ]; then
    DETAIL="omarchy-theme-set $1 exited $status: $(tail -n 1 <<< "$out")"
    return 1
  fi
  await_confirmed ".theme_version > $before" || return
  if ! theme_is "$1"; then
    DETAIL="GET /theme does not answer $1"
    return 1
  fi
  [ "$1" != tokyo-night ] || THEME_CHANGED=""
}

# set_theme NAME: Omarchy's own switch, which returns once the theme-set hook ran.
set_theme() { OMARCHY_THEME_WAIT=1 timeout 60 omarchy-theme-set "$1" < /dev/null; }

# await_confirmed JQ: waits until the Surface Commit the Writer serves, whose
# state must match JQ, has a confirmed Commit Verdict (ADR-0006). A superseded
# one is no failure: the commit that replaced it is judged instead. `wait`
# gives each commit 30 s.
await_confirmed() {
  local state id out status deadline
  deadline=$(( $(date +%s) + 60 ))
  while [ "$(date +%s)" -lt "$deadline" ]; do
    if ! state="$(writer_state)"; then
      DETAIL="Writer unreachable on $WRITER"
      return 1
    fi
    if ! jq -e "$1" <<< "$state" > /dev/null; then
      DETAIL="the Writer holds $state"
      return 1
    fi
    id="$(jq -r .state_id <<< "$state")"
    out="$(cd "$REPO_DIR/analytics" && "$OMARCHY_GATE_PYTHON" -m analytics.surface_log wait --state-id "$id" 2>&1)"
    status=$?
    out="${out##*$'\n'}"
    [ "$status $out" != "0 confirmed" ] || return 0
    if [ "$status $out" != "0 superseded" ]; then
      DETAIL="Commit Verdict for $id is $out"
      return 1
    fi
  done
  DETAIL="commits kept superseding each other for 60 s, last $id"
  return 1
}

# settle: a Commit Verdict covers the Workbench's kernel only. exact-app polls
# /kpi every 5 s, so only then can a new state crash it, and both Surfaces
# still have to paint.
settle() { sleep 6; }

# hud_up: the Console's HUD still runs, as the process in HUD_PID, and has its
# window. If not, or if that can't be told, it fails and HUD_ERROR says why.
hud_up() {
  local out state pid
  if ! out="$(systemctl --user show -p MainPID -p ActiveState exact-app 2>&1)"; then
    HUD_ERROR="can't tell if the Console's HUD runs: ${out%%$'\n'*}"
    return 1
  fi
  state="$(sed -n 's/^ActiveState=//p' <<< "$out")"
  if [ "$state" != active ]; then
    HUD_ERROR="the Console's HUD stopped: exact-app is ${state:-in no known state}"
    return 1
  fi
  if ! [[ $HUD_PID =~ ^[0-9]+$ ]]; then
    HUD_ERROR="can't tell if the Console's HUD stopped: its PID at the start was not read: ${HUD_PID%%$'\n'*}"
    return 1
  fi
  pid="$(sed -n 's/^MainPID=//p' <<< "$out")"
  if [ "$pid" != "$HUD_PID" ]; then
    HUD_ERROR="the Console's HUD was restarted: exact-app's PID was $HUD_PID, now ${pid:-unknown}"
    return 1
  fi
  if ! ask_hyprland -j clients; then
    HUD_ERROR="can't tell if the Console's HUD has its window: $HYPRCTL_ERROR"
    return 1
  fi
  jq -en --argjson pid "$pid" 'input | any(.[]; .pid == $pid)' <<< "$HYPRCTL_OUT" > /dev/null 2>&1
  case $? in
    0) return 0 ;;
    1) HUD_ERROR="the Console's HUD has no window" ;;
    *) HUD_ERROR="can't tell if the Console's HUD has its window: unreadable hyprctl -j clients" ;;
  esac
  return 1
}

# screenshot NAME: the Console as noVNC shows it, staged as NAME only if the
# HUD is up both before and after it.
screenshot() {
  local file="$STAGE/screenshots/$1" session out
  if ! session="$("$OMARCHY_DIR/bin/live-hyprland")"; then
    DETAIL="no live Hyprland instance in $XDG_RUNTIME_DIR/hypr"
    return 1
  fi
  if ! hud_up; then
    DETAIL="$HUD_ERROR"
    return 1
  fi
  if ! out="$(WAYLAND_DISPLAY="${session##* }" timeout 30 grim "$file" 2>&1)"; then
    rm -f "$file"
    DETAIL="grim failed: ${out%%$'\n'*}"
    return 1
  fi
  if ! hud_up; then
    rm -f "$file"
    DETAIL="$HUD_ERROR"
    return 1
  fi
  DETAIL="${file/#"$HOME"/\~}"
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
  # is cancelled (clean_up). One the M4 checks failed to put back still counts:
  # what the Writer holds now is not the owner's.
  ORIGINAL_STATE="${ORIGINAL_STATE:-$original}"
  if set_surface_state "$BASELINE"; then
    EXACT="$OMARCHY_EXACT_DIR" gate_exit "$name" "$REPO_DIR/exact-app" bun exact.mjs test linux
  else
    gate FAIL "$name" "POST /filter to start from YouBike and All Taipei failed" ""
  fi
  restore_state "Surface State restored after the smoke test"
}

# restore_state NAME: puts ORIGINAL_STATE back, as the gate NAME. A failed POST
# may still have been applied, so only /kpi says whether it is back. Until it
# is, ORIGINAL_STATE stays set for the next restore, clean_up's at the latest.
restore_state() {
  set_surface_state "$ORIGINAL_STATE"
  if [ "$(surface_state)" = "$ORIGINAL_STATE" ]; then
    gate PASS "$1" "" "$ORIGINAL_STATE"
    ORIGINAL_STATE=""
  else
    gate FAIL "$1" "$ORIGINAL_STATE not put back" "$ORIGINAL_STATE"
  fi
}

# The Writer's whole Surface State.
writer_state() {
  curl -fsS --max-time 5 "$WRITER/kpi" | jq -ce .state
}

# The Surface State on the Writer, as {district, layer}.
surface_state() {
  writer_state | jq -ce '{district, layer}'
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
  # It stops the Console's HUD: this run's to bring back (restore_console).
  HUD_STOPPED=yes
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

# clean_up: a cancelled run puts back tokyo-night, the Surface State it had
# saved and the Console's HUD, and says what it could not. Ctrl-C and a hang-up
# reach the running check too, as it is in the same group.
# shellcheck disable=SC2329 # run by cleanup_on_exit
clean_up() {
  if [ -n "$THEME_CHANGED" ] && ! { set_theme tokyo-night > /dev/null && theme_is tokyo-night; }; then
    echo "gate-report: could not put the theme back to tokyo-night" >&2
  fi
  if [ -n "$ORIGINAL_STATE" ]; then
    set_surface_state "$ORIGINAL_STATE"
    [ "$(surface_state)" = "$ORIGINAL_STATE" ] ||
      echo "gate-report: could not put the Surface State back to $ORIGINAL_STATE" >&2
  fi
  if [ -n "$HUD_STOPPED" ] && ! systemctl --user start exact-app; then
    echo "gate-report: could not start the Console's HUD (exact-app)" >&2
  fi
}
THEME_CHANGED="" ORIGINAL_STATE="" HUD_STOPPED=""

# One run at a time (#169): a second one would save the first's test selection
# as the owner's, and clear its staged files. Locked before cleanup_on_exit, so
# a refused run puts nothing "back".
exec 9> "$XDG_RUNTIME_DIR/gate-report.lock" || exit 1
if ! flock -w 2 9; then
  echo "gate-report: another gate-report.sh is still running, so this one changed nothing. Try again once it has ended, which can take a few minutes after its SSH session dropped." >&2
  exit 1
fi
# This run's children would inherit the lock, and one that outlives a SIGKILL
# would keep it. So only this watcher holds it, and lets go within a second of
# the run's end (hence -w 2 above). The loop, not the tail, decides when: a tail
# that can't start must not free the lock. A signal to the whole process group
# must not end it before the cleanup is done, so it starts with them ignored.
trap "" INT TERM HUP # shell-lint: allowed, for the watcher to inherit; cleanup_on_exit sets this run's own
while kill -0 $$; do tail --pid=$$ -s 0.5 -f /dev/null; done < /dev/null > /dev/null 2>&1 &
exec 9>&-
cleanup_on_exit clean_up

# M4 first (#137, decided in #126), then M3's and M2's checks as regression
# lines.
check_console_units
check_split "50/50 split, HUD left of the Workbench" 0
empty_stage
check_scripted
check_stage
check_theme_hook
check_hash_seed
M4_GATE_LINES="$GATE_LINES" M4_RECORD_LINES="$RECORD_LINES"
GATE_LINES="" RECORD_LINES=""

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
M2_GATE_LINES="$GATE_LINES"
GATE_LINES=""

restore_console
M4_GATE_LINES+="$GATE_LINES"

# report: the Markdown block the owner pastes into the bring-up issue.
report() {
  echo "## M4 gate report"
  echo
  echo "Commit \`$(git -C "$REPO_DIR" rev-parse HEAD 2>/dev/null || echo unknown)\`, run at $(date -u +%Y-%m-%dT%H:%M:%SZ)."
  echo
  if [ "$GATE_FAILED" -eq 0 ]; then echo "**Gate: PASS**"; else echo "**Gate: FAIL**"; fi
  echo
  echo "### Gate checks"
  echo
  echo "#### M4"
  echo
  printf '%s' "$M4_GATE_LINES"
  echo
  echo "#### M3 regression"
  echo
  printf '%s' "$M3_GATE_LINES"
  echo
  echo "#### M2 regression"
  echo
  printf '%s' "$M2_GATE_LINES"
  echo
  echo "### Bring-up checks (record only)"
  echo
  echo "#### M4"
  echo
  printf '%s' "$M4_RECORD_LINES"
  echo
  echo "#### M3 regression"
  echo
  printf '%s' "$M3_RECORD_LINES"
  echo
  echo "#### M2 regression"
  echo
  printf '%s' "$RECORD_LINES"
  echo
  echo "### Owner checks"
  echo
  echo "Tick them in the bring-up issue."
  echo
  echo "- OWNER 50/50 split, and both painters in the M3 regression, crisp in noVNC"
  echo "- OWNER live theme switch (tokyo-night → $ALT_THEME → tokyo-night) visibly restyled the HUD and the Workbench charts (marimo's outer page stays light)"
  echo "- OWNER owner-operated walkthrough responsive: HUD clicks update the Workbench, and its map brush filters the bar chart and table"
  echo
  echo "### Raw output"
  echo
  printf '%s' "$RAW"
}

# Printed and kept in ~/gate.md, which the next run replaces, and in the
# staging folder. A report that can't be saved fails the run, whatever the
# gate said.
if ! report | tee "$HOME/gate.md"; then
  echo "gate-report: could not save the report to $HOME/gate.md" >&2
  exit 1
fi
if ! cp -T "$HOME/gate.md" "$STAGE/gate.md"; then
  echo "gate-report: could not save the report to $STAGE/gate.md" >&2
  exit 1
fi
exit "$GATE_FAILED"
