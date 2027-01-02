#!/usr/bin/env bats
# hud-window-check runs the M3 window and keyboard checks for the HUD under
# Hyprland, for both painters, and prints one PASS/FAIL line per check (#92,
# decided in #82 Q3-Q6 and #83 Q6). Every system command it calls is a fake
# here. The fakes keep state in $FAKES: hyprctl's dispatches change what
# `hyprctl clients -j` reports, starting a HUD unit maps its window, and a fake
# HUD turns Tab and Space into Surface State changes on a fake Writer.

bats_require_minimum_version 1.5.0
load hyprland-helpers

setup() {
  WORK="$(mktemp -d)"
  FAKES="$WORK/fakes"
  CALLS="$WORK/calls"
  RUNTIME="$WORK/run/user/1000"
  mkdir -p "$WORK/bin" "$FAKES" "$WORK/home" "$RUNTIME"
  : > "$CALLS"
  echo '[]' > "$FAKES/clients.json"
  # The Writer starts away from the default, so a restore is visible.
  echo '{"district":"大安區","layer":"AirBox","theme_version":0}' > "$FAKES/state.json"
  echo 0 > "$FAKES/focus"

  # The live Hyprland, and a newer folder left by one that crashed.
  live_hyprland live_1700000000_1
  crashed_hyprland crashed_1700000500_2 wayland-2
  touch -d '2 hours ago' "$RUNTIME/hypr/live_1700000000_1"

  write_fakes
}

teardown() {
  stop_hyprland
  rm -rf "$WORK"
}

write_fakes() {
  # fake-log: every fake records its call, with the Hyprland session it saw.
  cat > "$WORK/bin/fake-log" <<'FAKE'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$FAKE_CALLS"
FAKE

  # hyprctl: `clients -j` prints the fake's window list; `dispatch LUA` applies
  # the window dispatchers the script uses to it and prints "ok".
  cat > "$WORK/bin/hyprctl" <<'FAKE'
#!/usr/bin/env bash
fake-log "hyprctl $* [sig=${HYPRLAND_INSTANCE_SIGNATURE:-} rt=${XDG_RUNTIME_DIR:-} way=${WAYLAND_DISPLAY:-}]"
clients="$FAKES/clients.json"
if [ "$1" = clients ]; then
  # clients-take: seconds each answer takes.
  [ ! -e "$FAKES/clients-take" ] || fake-pass "$(cat "$FAKES/clients-take")"
  # clients-fail: hyprctl can't reach Hyprland once a HUD unit has started.
  if [ -e "$FAKES/clients-fail" ] && grep -q 'start exact-app' "$FAKE_CALLS"; then
    echo "Couldn't connect to the socket"; exit 1
  fi
  cat "$clients"
  exit 0
fi
[ "$1" = dispatch ] || exit 1
lua="$2"
addr="$(sed -n 's/.*window = "address:\([^"]*\)".*/\1/p' <<< "$lua")"
case "$lua" in
  *hl.dsp.window.float*)
    # float-rejected: Hyprland rejects the call; float-sticks: a window
    # floats but never tiles again.
    if [ -e "$FAKES/float-rejected" ]; then echo 'error: invalid dispatcher arguments'; exit 0; fi
    toggle='.floating | not'
    [ ! -e "$FAKES/float-sticks" ] || toggle='true'
    jq --arg a "$addr" "map(if .address == \$a then .floating = ($toggle) else . end)" \
      "$clients" > "$clients.new" && mv "$clients.new" "$clients" ;;
  *hl.dsp.window.resize*)
    if [ ! -e "$FAKES/ignore-resize" ]; then
      x="$(sed -n 's/.*x = \([0-9]*\).*/\1/p' <<< "$lua")"
      y="$(sed -n 's/.*y = \([0-9]*\).*/\1/p' <<< "$lua")"
      jq --arg a "$addr" --argjson x "$x" --argjson y "$y" \
        'map(if .address == $a and .floating then .size = [$x, $y] else . end)' \
        "$clients" > "$clients.new" && mv "$clients.new" "$clients"
    fi ;;
  *hl.dsp.focus*)
    if [ -e "$FAKES/focus-rejected" ]; then echo 'error: window not found'; exit 0; fi ;;
  *hl.dsp.send_shortcut*)
    key="$(sed -n 's/.*key = "\([^"]*\)".*/\1/p' <<< "$lua")"
    [ -e "$FAKES/shortcut-ignored" ] || [ -e "$FAKES/shortcut-ignored.$key" ] || fake-hud-key "$key"
    # term-at-key: the run is cancelled (SIGTERM) during the keyboard check.
    [ ! -e "$FAKES/term-at-key" ] || fake-cancel ;;
esac
echo ok
FAKE

  # fake-hud-key KEY: the HUD's keyboard. Tab moves focus along the rail's
  # 17 controls (YouBike, Parking, AirBox, All Taipei, 12 District chips,
  # Refresh) and wraps; Space presses the focused control, which sets the
  # Writer's Surface State.
  cat > "$WORK/bin/fake-hud-key" <<'FAKE'
#!/usr/bin/env bash
focus="$(cat "$FAKES/focus")"
case "${1,,}" in
  tab) echo $(( focus % 17 + 1 )) > "$FAKES/focus" ;;
  space)
    case "$focus" in
      1) change='.layer = "YouBike"' ;;
      2) change='.layer = "Parking"' ;;
      3) change='.layer = "AirBox"' ;;
      4) change='.district = null' ;;
      5) change='.district = "中正區"' ;;
      *) exit 0 ;;
    esac
    # late-post: the HUD's POST /filter lands only after two more /kpi reads.
    if [ -e "$FAKES/late-post" ]; then
      jq "$change" "$FAKES/state.json" > "$FAKES/pending.json"
      echo 0 > "$FAKES/pending-reads"
    else
      jq "$change" "$FAKES/state.json" > "$FAKES/state.new" && mv "$FAKES/state.new" "$FAKES/state.json"
    fi ;;
esac
FAKE

  # wtype -k KEY: types into the focused HUD unless $FAKES/wtype-ignored.
  cat > "$WORK/bin/wtype" <<'FAKE'
#!/usr/bin/env bash
fake-log "wtype $*"
[ -e "$FAKES/wtype-ignored" ] || fake-hud-key "$2"
FAKE

  # fake-map-window PID UNIT: the HUD's window appears, tiled, unless
  # $FAKES/no-window.UNIT says it never maps.
  cat > "$WORK/bin/fake-map-window" <<'FAKE'
#!/usr/bin/env bash
[ -e "$FAKES/no-window.$2" ] && exit 0
jq --argjson pid "$1" '. + [{address: ("0x" + ($pid | tostring)), pid: $pid,
  class: "tw.uncharted.taipeipulse", floating: false, size: [1904, 1064], at: [8, 8]}]' \
  "$FAKES/clients.json" > "$FAKES/clients.new" && mv "$FAKES/clients.new" "$FAKES/clients.json"
FAKE

  # systemctl --user: a unit runs while $FAKES/running.UNIT holds its PID. The
  # HUD this run starts is PID 4242; start leaves one that already runs alone.
  # stop removes a unit's window; is-active also reads $FAKES/dead.UNIT, a unit
  # that failed; show prints MainPID.
  cat > "$WORK/bin/systemctl" <<'FAKE'
#!/usr/bin/env bash
fake-log "systemctl $*"
shift
verb="$1"; shift
pid_of() { cat "$FAKES/running.$1" 2> /dev/null || case "$1" in exact-app) echo 4242 ;; *) echo 4343 ;; esac; }
case "$verb" in
  start)
    # start-fails: the unit fails to start, so it is dead and maps nothing.
    if [ -e "$FAKES/start-fails" ]; then
      touch "$FAKES/dead.exact-app"; echo "Job for exact-app.service failed" >&2; exit 1
    fi
    [ ! -e "$FAKES/running.exact-app" ] || exit 0
    echo 4242 > "$FAKES/running.exact-app"
    fake-map-window 4242 exact-app ;;
  stop)
    # stop-fails: systemd refuses to stop the unit named in it, from the start
    # of the HUD named in stop-fails-after on, if there is one.
    if [ "$*" = "$(cat "$FAKES/stop-fails" 2> /dev/null)" ] &&
      { [ ! -e "$FAKES/stop-fails-after" ] || grep -q "$(cat "$FAKES/stop-fails-after")" "$FAKE_CALLS"; }; then
      echo "Failed to stop $*" >&2; exit 1
    fi
    # As systemd 262 and 263 do: exact-app has a unit file, but a transient unit
    # is loaded only while it runs or has failed, and one unit that isn't loaded
    # keeps the whole call from stopping any.
    for unit in "$@"; do
      [ "$unit" = exact-app ] || [ -e "$FAKES/running.$unit" ] || [ -e "$FAKES/dead.$unit" ] || {
        if [ $# -gt 1 ]; then echo "Failed to enqueue jobs: Unit $unit.service not loaded." >&2
        else echo "Failed to stop $unit.service: Unit $unit.service not loaded." >&2; fi
        exit 5
      }
    done
    for unit in "$@"; do
      jq --argjson pid "$(pid_of "$unit")" 'map(select(.pid != $pid))' "$FAKES/clients.json" \
        > "$FAKES/clients.new" && mv "$FAKES/clients.new" "$FAKES/clients.json"
      rm -f "$FAKES/running.$unit"
    done
    # term-at-stop: the run is cancelled while this unit is stopped.
    [ "$*" != "$(cat "$FAKES/term-at-stop" 2> /dev/null)" ] || { rm "$FAKES/term-at-stop"; fake-cancel; } ;;
  is-active)
    if [ -e "$FAKES/no-manager" ]; then echo "Failed to connect to user scope bus" >&2; exit 1; fi
    if [ -e "$FAKES/dead.${*: -1}" ]; then echo failed; exit 3; fi
    if [ ! -e "$FAKES/running.${*: -1}" ]; then echo inactive; exit 3; fi
    echo active ;;
  show) pid_of "${@: -1}" ;;
esac
exit 0
FAKE

  # systemd-run --user --unit=hud-window-check-vello ...: maps PID 4343.
  cat > "$WORK/bin/systemd-run" <<'FAKE'
#!/usr/bin/env bash
fake-log "systemd-run $*"
if [ -e "$FAKES/run-fails" ]; then touch "$FAKES/dead.hud-window-check-vello"; exit 1; fi
echo 4343 > "$FAKES/running.hud-window-check-vello"
fake-map-window 4343 hud-window-check-vello
FAKE

  # journalctl --user -u UNIT ...: prints $FAKES/journal.UNIT.
  cat > "$WORK/bin/journalctl" <<'FAKE'
#!/usr/bin/env bash
fake-log "journalctl $*"
unit=
while [ $# -gt 0 ]; do [ "$1" = -u ] && unit="$2"; shift; done
[ ! -e "$FAKES/journal-fails" ] || exit 1
cat "$FAKES/journal.$unit" 2>/dev/null || true
FAKE

  # curl: the Writer. GET /kpi prints {"state": ...}; POST /filter with
  # -d BODY merges the body's district and layer into the state.
  cat > "$WORK/bin/curl" <<'FAKE'
#!/usr/bin/env bash
fake-log "curl $*"
body=; url=
while [ $# -gt 0 ]; do
  case "$1" in -d|--data|--data-raw) body="$2"; shift ;; http*) url="$1" ;; esac
  shift
done
case "$url" in
  */kpi)
    if [ -e "$FAKES/pending.json" ]; then
      reads=$(( $(cat "$FAKES/pending-reads") + 1 ))
      echo "$reads" > "$FAKES/pending-reads"
      [ "$reads" -lt 3 ] || mv "$FAKES/pending.json" "$FAKES/state.json"
    fi
    jq '{state: .}' "$FAKES/state.json" ;;
  */filter)
    # filter-fails: refused; filter-lost-reply: committed, then the reply is lost.
    [ ! -e "$FAKES/filter-fails" ] || exit 22
    jq --argjson b "$body" '. + ($b | {district, layer})' "$FAKES/state.json" > "$FAKES/state.new" \
      && mv "$FAKES/state.new" "$FAKES/state.json"
    [ ! -e "$FAKES/filter-lost-reply" ] || exit 28
    jq '{state: .}' "$FAKES/state.json" ;;
  *) exit 7 ;;
esac
FAKE

  # fake-cancel: sends SIGTERM (or the signal named in $FAKES/cancel-signal)
  # to the hud-window-check run that called this fake, found by walking up the parent PIDs (a fake can run inside a
  # command substitution, so $PPID may be a subshell of the run).
  cat > "$WORK/bin/fake-cancel" <<'FAKE'
#!/usr/bin/env bash
# A subshell keeps its parent's command line, so the run is the last match
# before the first ancestor that isn't one.
pid=$PPID run=''
while [ "$pid" -gt 1 ]; do
  if tr '\0' ' ' < "/proc/$pid/cmdline" | grep -q 'bin/hud-window-check'; then
    run=$pid
  elif [ -n "$run" ]; then
    break
  fi
  pid="$(awk '{print $4}' "/proc/$pid/stat")"
done
[ -n "$run" ] && kill -"$(cat "$FAKES/cancel-signal" 2> /dev/null || echo TERM)" "$run"
FAKE

  # grim PATH: writes the shot.
  cat > "$WORK/bin/grim" <<'FAKE'
#!/usr/bin/env bash
fake-log "grim $*"
# term-at-shot: the run is cancelled (SIGTERM) while this shot is taken.
[ ! -e "$FAKES/term-at-shot" ] || fake-cancel
[ ! -e "$FAKES/grim-fails" ] || exit 1
echo png > "${@: -1}"
FAKE

  # ps -o pcpu=,rss= -p PID: the HUD's CPU and RSS.
  cat > "$WORK/bin/ps" <<'FAKE'
#!/usr/bin/env bash
echo ' 12.5 81234'
FAKE

  # sleep: instant, so the 0.2 s burst and the waits cost nothing. It moves
  # the clock that date reads (ns in $FAKES/clock) instead. fake-pass SECONDS
  # moves it too, for a fake that takes time to answer.
  echo 1700000000000000000 > "$FAKES/clock"
  cat > "$WORK/bin/fake-pass" <<'FAKE'
#!/usr/bin/env bash
awk -v s="$1" -v now="$(cat "$FAKES/clock")" 'BEGIN {
  ms = substr(now, 1, 13) + s * 1000; printf "%.0f%s\n", ms, substr(now, 14) }' > "$FAKES/clock.new"
mv "$FAKES/clock.new" "$FAKES/clock"
FAKE
  printf '#!/usr/bin/env bash\nfake-log "sleep $*"\nfake-pass "$1"\n' > "$WORK/bin/sleep"
  # date +%s or +%s%N; anything else is the real one.
  cat > "$WORK/bin/date" <<'FAKE'
#!/usr/bin/env bash
case "$*" in
  +%s%N) cat "$FAKES/clock" ;;
  +%s) echo $(( $(cat "$FAKES/clock") / 1000000000 )) ;;
  *) exec /usr/bin/date "$@" ;;
esac
FAKE
  chmod +x "$WORK/bin/"*
}

# check: runs the script as arch would over SSH, with no Hyprland session
# variables set.
check() {
  run --separate-stderr env -i HOME="$WORK/home" PATH="$WORK/bin:/usr/bin:/bin" \
    FAKES="$FAKES" FAKE_CALLS="$CALLS" XDG_RUNTIME_DIR="$RUNTIME" \
    "$BATS_TEST_DIRNAME/../bin/hud-window-check"
}

@test "finds the live Hyprland instance and Wayland display itself" {
  check
  grep -q "hyprctl clients -j \[sig=live_1700000000_1 rt=$RUNTIME way=wayland-1\]" "$CALLS"
  [ "$(grep -c 'sig=crashed' "$CALLS")" -eq 0 ]
}

# calls_before PATTERN LATER: the first call matching PATTERN comes before the
# first matching LATER.
calls_before() {
  local first later
  first="$(grep -n -m1 -- "$1" "$CALLS" | cut -d: -f1)"
  later="$(grep -n -m1 -- "$2" "$CALLS" | cut -d: -f1)"
  [ -n "$first" ] && [ -n "$later" ] && [ "$first" -lt "$later" ]
}

# console_hud: the Console's HUD runs, as PID 4100, before the check does.
console_hud() {
  echo 4100 > "$FAKES/running.exact-app"
  PATH="$WORK/bin:$PATH" FAKES="$FAKES" fake-map-window 4100 exact-app
}

# hud_runs: exact-app.service runs, and so does its window.
hud_runs() {
  [ -s "$FAKES/running.exact-app" ] && [ "$(jq -c 'map(.pid)' "$FAKES/clients.json")" = "[$(cat "$FAKES/running.exact-app")]" ]
}

@test "with the Console's HUD running, it measures a tiny-skia HUD it started itself" {
  console_hud
  check
  [ "$status" -eq 0 ]
  grep -qE -- '^- RECORD tiny-skia time to window: [0-9]+ ms$' <<< "$output"
  grep -q 'hl.dsp.window.resize.*address:0x4242' "$CALLS"
  [ "$(grep -c 'address:0x4100' "$CALLS")" -eq 0 ]
}

@test "starts clean: stops both HUD units and re-tiles a floating leftover first" {
  echo '[{"address":"0x777","pid":777,"class":"chromium","floating":true,"size":[900,700],"at":[10,10]}]' \
    > "$FAKES/clients.json"
  check
  calls_before 'systemctl --user stop exact-app$' 'systemctl --user start exact-app'
  calls_before 'systemctl --user stop hud-window-check-vello$' 'systemd-run'
  calls_before 'systemctl --user reset-failed hud-window-check-vello' 'systemd-run'
  calls_before 'hl.dsp.window.float({ action = "toggle", window = "address:0x777" })' 'systemctl --user start'
  [ "$(jq '.[] | select(.pid == 777) | .floating' "$FAKES/clients.json")" = false ]
}

# A helper, not a bare `! grep`: bash's errexit ignores a negated command, so
# a bare one only fails a test as its last line.
no_line() {
  ! grep -q -- "$1" <<< "$output"
}

@test "a healthy run passes every window check for both painters" {
  check
  [ "$status" -eq 0 ]
  local painter shot
  for painter in tiny-skia vello; do
    grep -qx -- "- PASS $painter float took effect" <<< "$output"
    grep -qx -- "- PASS $painter window followed the last resize: 500x400" <<< "$output"
    grep -qx -- "- PASS $painter re-tile took effect" <<< "$output"
    grep -qx -- "- PASS $painter unit active after the burst" <<< "$output"
    grep -qx -- "- PASS $painter window mapped to its PID" <<< "$output"
    grep -qx -- "- PASS $painter journal has no panic" <<< "$output"
    grep -qE -- "^- RECORD $painter time to window: [0-9]+ ms$" <<< "$output"
    grep -qx -- "- RECORD $painter CPU and RSS: 12.5% CPU, 81234 kB RSS" <<< "$output"
    for shot in tiled floating after-burst retiled; do
      [ -s "$WORK/home/gate-shots/$painter-$shot.png" ]
    done
  done
  no_line '^- FAIL'
  # 20 resizes per painter, each 0.2 s after the last.
  [ "$(grep -c 'hl.dsp.window.resize.*address:0x4242' "$CALLS")" -eq 20 ]
  [ "$(grep -c 'hl.dsp.window.resize.*address:0x4343' "$CALLS")" -eq 20 ]
  [ "$(grep -cx 'sleep 0.2' "$CALLS")" -eq 40 ]
  # Both HUD units are stopped, so nothing is left running. The last stop
  # leaves exact-app alone: a HUD there by then is the Console's, not this run's.
  [ "$(jq length "$FAKES/clients.json")" -eq 0 ]
  [ "$(grep 'systemctl --user stop' "$CALLS" | tail -n 1)" = 'systemctl --user stop hud-window-check-vello' ]
}

@test "vello runs the production binary in a transient unit with the gpu painter" {
  check
  local run
  run="$(grep '^systemd-run ' "$CALLS")"
  [[ $run == *" --user "* && $run == *" --unit=hud-window-check-vello "* ]]
  [[ $run == *" --setenv=EXACT_PAINTER=gpu "* && $run == *" --setenv=NODEVICE_SELECT=1 "* ]]
  [[ $run == *" --setenv=WAYLAND_DISPLAY=wayland-1 "* ]]
  # exact-app/ of the checkout the script runs from, where the host reads its assets.
  [[ $run == *" --working-directory=$(cd "$BATS_TEST_DIRNAME/../.." && pwd)/exact-app "* ]]
  [[ $run == *" $WORK/home/.local/lib/exact-app/exact-app" ]]
  calls_before 'systemctl --user stop exact-app$' '^systemd-run '
}

@test "a window that never maps fails that painter and the other still runs" {
  touch "$FAKES/no-window.exact-app"
  check
  [ "$status" -eq 1 ]
  grep -qx -- "- FAIL tiny-skia window mapped to its PID: no window within 60 s (last seen: no window of PID 4242)" <<< "$output"
  grep -qx -- "- FAIL Keyboard picks the Parking Layer: no tiny-skia window" <<< "$output"
  # The unit and journal lines still print: a crash at start is the likely
  # reason a window never maps.
  grep -qx -- "- PASS tiny-skia unit active after the burst" <<< "$output"
  grep -qx -- "- PASS tiny-skia journal has no panic" <<< "$output"
  no_line '^- PASS tiny-skia float'
  [ "$(grep -c 'address:"' "$CALLS")" -eq 0 ]
  grep -qx -- "- PASS vello re-tile took effect" <<< "$output"
  grep -qx -- "- PASS vello journal has no panic" <<< "$output"
  grep -q 'systemctl --user stop exact-app$' "$CALLS"
}

@test "a hyprctl that keeps failing is named in the window's FAIL line" {
  touch "$FAKES/clients-fail"
  check
  [ "$status" -eq 1 ]
  grep -qxF -- "- FAIL tiny-skia window mapped to its PID: no window within 60 s (last seen: hyprctl failed: Couldn't connect to the socket)" <<< "$output"
}

@test "a slow hyprctl can't stretch the 60 s wait for a window" {
  touch "$FAKES/no-window.exact-app"
  echo 5 > "$FAKES/clients-take"
  check
  grep -q -- '- FAIL tiny-skia window mapped to its PID: no window within 60 s' <<< "$output"
  # The 5.5 s tries between the unit's start and its lines after the wait.
  local tries
  tries="$(sed -n '/user start exact-app/,/is-active/p' "$CALLS" | grep -c 'hyprctl clients')"
  [ "$tries" -ge 10 ] && [ "$tries" -le 12 ]
}

@test "a panic in the unit's journal fails that painter's line" {
  printf 'thread main panicked at wgpu/src/surface.rs:12:5\n' > "$FAKES/journal.hud-window-check-vello"
  check
  [ "$status" -eq 1 ]
  grep -qx -- "- FAIL vello journal has no panic: thread main panicked at wgpu/src/surface.rs:12:5" <<< "$output"
  grep -qx -- "- PASS tiny-skia journal has no panic" <<< "$output"
  grep -q "journalctl --user -u hud-window-check-vello --since @" "$CALLS"
}

@test "a unit that died in the burst fails its active line" {
  touch "$FAKES/dead.exact-app"
  check
  [ "$status" -eq 1 ]
  grep -qx -- "- FAIL tiny-skia unit active after the burst" <<< "$output"
  grep -qx -- "- PASS vello unit active after the burst" <<< "$output"
}

@test "a window that ignored the last resize fails its resize line" {
  touch "$FAKES/ignore-resize"
  check
  [ "$status" -eq 1 ]
  grep -qx -- "- FAIL tiny-skia window followed the last resize" <<< "$output"
  grep -qx -- "- FAIL vello window followed the last resize" <<< "$output"
  grep -qx -- "- PASS vello re-tile took effect" <<< "$output"
}

# state_is DISTRICT LAYER: the Writer's Surface State.
state_is() {
  [ "$(jq -c '[.district, .layer]' "$FAKES/state.json")" = "$(jq -nc --arg d "$1" --arg l "$2" '[$d, $l]')" ]
}

@test "the keyboard picks the Parking Layer through send_shortcut, then restores the state" {
  check
  [ "$status" -eq 0 ]
  grep -qx -- "- PASS Keyboard picks the Parking Layer: via send_shortcut" <<< "$output"
  grep -qx -- "- PASS Surface State restored after the keyboard check" <<< "$output"
  grep -q 'hl.dsp.send_shortcut({ mods = "", key = "Tab", window = "address:0x4242" })' "$CALLS"
  grep -q 'hl.dsp.send_shortcut({ mods = "", key = "space", window = "address:0x4242" })' "$CALLS"
  [ "$(grep -c '^wtype' "$CALLS")" -eq 0 ]
  grep -q 'curl .*-X POST .*/filter' "$CALLS"
  state_is 大安區 AirBox
}

@test "when send_shortcut changes nothing, wtype with the HUD focused gets the keyboard line" {
  touch "$FAKES/shortcut-ignored"
  check
  [ "$status" -eq 0 ]
  grep -qx -- "- PASS Keyboard picks the Parking Layer: via wtype (send_shortcut changed nothing)" <<< "$output"
  calls_before 'hl.dsp.focus({ window = "address:0x4242" })' '^wtype -k Tab'
  state_is 大安區 AirBox
}

@test "the keyboard line fails only when both paths change nothing, and the state is still restored" {
  touch "$FAKES/shortcut-ignored" "$FAKES/wtype-ignored"
  check
  [ "$status" -eq 1 ]
  grep -qx -- "- FAIL Keyboard picks the Parking Layer: neither send_shortcut nor wtype changed the Layer" <<< "$output"
  state_is 大安區 AirBox
}

@test "with no live Hyprland it fails at once and starts nothing" {
  rm -rf "$RUNTIME/hypr/live_1700000000_1"
  check
  [ "$status" -eq 1 ]
  [ "$output" = "- FAIL Hyprland session found: no live instance in $RUNTIME/hypr" ]
  [ "$(grep -c 'start\|systemd-run' "$CALLS")" -eq 0 ]
}

@test "a journal that can't be read fails the panic line rather than passing it" {
  touch "$FAKES/journal-fails"
  check
  [ "$status" -eq 1 ]
  grep -qx -- "- FAIL tiny-skia journal has no panic: journalctl failed" <<< "$output"
  grep -qx -- "- FAIL vello journal has no panic: journalctl failed" <<< "$output"
}

@test "a failed grim shot skips no check" {
  touch "$FAKES/grim-fails"
  check
  [ "$status" -eq 0 ]
  grep -qx -- "- PASS Keyboard picks the Parking Layer: via send_shortcut" <<< "$output"
  grep -qx -- "- PASS tiny-skia journal has no panic" <<< "$output"
  grep -qx -- "- PASS vello journal has no panic" <<< "$output"
}

@test "wtype still reaches Parking after send_shortcut's Tabs moved focus but its Space did nothing" {
  touch "$FAKES/shortcut-ignored.space"
  check
  [ "$status" -eq 0 ]
  grep -qx -- "- PASS Keyboard picks the Parking Layer: via wtype (send_shortcut changed nothing)" <<< "$output"
  state_is 大安區 AirBox
}

@test "an instance whose PID now belongs to another program is not Hyprland" {
  rm -rf "$RUNTIME/hypr/live_1700000000_1"
  mkdir -p "$RUNTIME/hypr/reused_1700000900_3"
  printf '%s\nwayland-3\n' "$$" > "$RUNTIME/hypr/reused_1700000900_3/hyprland.lock"
  check
  [ "$status" -eq 1 ]
  [ "$output" = "- FAIL Hyprland session found: no live instance in $RUNTIME/hypr" ]
}

@test "a float Hyprland rejects fails the float line and says why on stderr" {
  touch "$FAKES/float-rejected"
  check
  [ "$status" -eq 1 ]
  grep -qx -- "- FAIL tiny-skia float took effect" <<< "$output"
  grep -qx -- "- FAIL vello float took effect" <<< "$output"
  grep -q 'hyprctl dispatch failed: hl.dsp.window.float.*invalid dispatcher arguments' <<< "$stderr"
}

@test "a window that stays floating fails the re-tile line" {
  touch "$FAKES/float-sticks"
  check
  [ "$status" -eq 1 ]
  grep -qx -- "- PASS tiny-skia float took effect" <<< "$output"
  grep -qx -- "- FAIL tiny-skia re-tile took effect" <<< "$output"
  grep -qx -- "- FAIL vello re-tile took effect" <<< "$output"
}

@test "a Layer change that reaches the Writer late still counts for send_shortcut" {
  touch "$FAKES/late-post"
  check
  grep -qx -- "- PASS Keyboard picks the Parking Layer: via send_shortcut" <<< "$output"
  state_is 大安區 AirBox
}

@test "a window address that isn't hex never reaches a Lua dispatch" {
  echo '[{"address":"0x1\" }) hl.dsp.exec_cmd(\"touch /tmp/x\") --","pid":778,"class":"x","floating":true,"size":[9,9],"at":[0,0]}]' \
    > "$FAKES/clients.json"
  check
  [ "$(grep -c 'exec_cmd' "$CALLS")" -eq 0 ]
}

@test "a Writer that refuses the YouBike start fails the keyboard line instead of reading Parking as a pass" {
  echo '{"district":"大安區","layer":"Parking","theme_version":0}' > "$FAKES/state.json"
  touch "$FAKES/filter-fails"
  check
  [ "$status" -eq 1 ]
  grep -qx -- "- FAIL Keyboard picks the Parking Layer: POST /filter to start from YouBike failed" <<< "$output"
  no_line '^- PASS Keyboard'
}

@test "a unit that fails to start fails its window and active lines" {
  touch "$FAKES/start-fails" "$FAKES/run-fails"
  check
  [ "$status" -eq 1 ]
  local painter
  for painter in tiny-skia vello; do
    grep -q -- "^- FAIL $painter window mapped to its PID: no window within 60 s (last seen: no window of PID 4[23]4[23])$" <<< "$output"
    grep -qx -- "- FAIL $painter unit active after the burst" <<< "$output"
  done
  no_line '^- PASS .*float'
}

@test "inherited session variables from a crashed Hyprland are ignored" {
  run --separate-stderr env -i HOME="$WORK/home" PATH="$WORK/bin:/usr/bin:/bin" \
    FAKES="$FAKES" FAKE_CALLS="$CALLS" XDG_RUNTIME_DIR="$RUNTIME" \
    HYPRLAND_INSTANCE_SIGNATURE=crashed_1700000500_2 WAYLAND_DISPLAY=wayland-2 \
    "$BATS_TEST_DIRNAME/../bin/hud-window-check"
  grep -q "hyprctl clients -j \[sig=live_1700000000_1 rt=$RUNTIME way=wayland-1\]" "$CALLS"
  [ "$(grep -c 'sig=crashed' "$CALLS")" -eq 0 ]
}

@test "a YouBike start whose reply is lost still gets the Surface State put back" {
  touch "$FAKES/filter-lost-reply"
  check
  [ "$status" -eq 1 ]
  grep -qx -- "- FAIL Keyboard picks the Parking Layer: POST /filter to start from YouBike failed" <<< "$output"
  state_is 大安區 AirBox
}

@test "wtype is never used when Hyprland won't focus the HUD" {
  touch "$FAKES/shortcut-ignored" "$FAKES/focus-rejected"
  check
  [ "$status" -eq 1 ]
  grep -qx -- "- FAIL Keyboard picks the Parking Layer: send_shortcut changed nothing and the HUD could not be focused for wtype" <<< "$output"
  [ "$(grep -c '^wtype' "$CALLS")" -eq 0 ]
  state_is 大安區 AirBox
}

@test "a tiny-skia HUD that can't be stopped fails, is not measured, and vello still runs" {
  console_hud
  echo exact-app > "$FAKES/stop-fails"
  check
  [ "$status" -eq 1 ]
  grep -qx -- "- FAIL exact-app stopped: Failed to stop exact-app" <<< "$output"
  no_line 'tiny-skia'
  no_line 'Keyboard'
  grep -q -- "^- RECORD vello time to window" <<< "$output"
}

@test "a vello HUD left over from an earlier run is stopped first, and not measured if it can't be" {
  echo 4300 > "$FAKES/running.hud-window-check-vello"
  check
  [ "$status" -eq 0 ]
  echo 4300 > "$FAKES/running.hud-window-check-vello"
  echo hud-window-check-vello > "$FAKES/stop-fails"
  : > "$CALLS"
  check
  [ "$status" -eq 1 ]
  grep -qx -- "- FAIL hud-window-check-vello stopped: Failed to stop hud-window-check-vello" <<< "$output"
  no_line '^- [A-Z]* vello'
  [ "$(grep -c '^systemd-run' "$CALLS")" -eq 0 ]
  grep -q -- "^- RECORD tiny-skia time to window" <<< "$output"
}

@test "a HUD unit that can't be stopped at the end fails the run" {
  echo hud-window-check-vello > "$FAKES/stop-fails"
  echo '^systemd-run' > "$FAKES/stop-fails-after"
  check
  [ "$status" -eq 1 ]
  grep -qx -- "- FAIL hud-window-check-vello stopped: Failed to stop hud-window-check-vello" <<< "$output"
}

@test "a cancelled run stops the HUD unit it started" {
  touch "$FAKES/term-at-shot"
  check
  [ "$status" -eq 143 ]
  grep -q 'systemctl --user stop exact-app$' <(tail -n 3 "$CALLS")
  [ "$(jq length "$FAKES/clients.json")" -eq 0 ]
}

@test "a run cancelled during the keyboard check still puts the Surface State back" {
  touch "$FAKES/term-at-key"
  check
  [ "$status" -eq 143 ]
  state_is 大安區 AirBox
  [ "$(jq length "$FAKES/clients.json")" -eq 0 ]
}

@test "a run whose SSH session drops during the keyboard check cleans up like a cancelled one" {
  touch "$FAKES/term-at-key"
  echo HUP > "$FAKES/cancel-signal"
  check
  [ "$status" -eq 129 ]
  state_is 大安區 AirBox
  [ "$(jq length "$FAKES/clients.json")" -eq 0 ]
}

@test "the Console's HUD runs again after the check, also after a failed one" {
  console_hud
  check
  [ "$status" -eq 0 ]
  hud_runs
  touch "$FAKES/ignore-resize"
  check
  [ "$status" -eq 1 ]
  hud_runs
}

@test "the Console's HUD runs again after a cancelled check, wherever it was" {
  local cancel signal status_of
  for cancel in term-at-stop term-at-shot term-at-key; do
    for signal in "INT 130" "TERM 143" "HUP 129"; do
      read -r signal status_of <<< "$signal"
      rm -f "$FAKES"/term-at-* "$FAKES"/running.*
      echo '[]' > "$FAKES/clients.json"
      console_hud
      echo exact-app > "$FAKES/$cancel"
      echo "$signal" > "$FAKES/cancel-signal"
      check
      [ "$status" -eq "$status_of" ] || { echo "$cancel $signal: $status"; return 1; }
      hud_runs || { echo "$cancel $signal: no HUD"; return 1; }
    done
  done
}

@test "a HUD that wasn't running before stays stopped after a finished or cancelled check" {
  check
  [ ! -e "$FAKES/running.exact-app" ]
  touch "$FAKES/term-at-shot"
  check
  [ "$status" -eq 143 ]
  [ ! -e "$FAKES/running.exact-app" ]
}

@test "a Console's HUD that doesn't start again fails the run" {
  console_hud
  touch "$FAKES/start-fails"
  check
  [ "$status" -eq 1 ]
  grep -qx -- "- FAIL the Console's HUD runs again: Job for exact-app.service failed" <<< "$output"
}

@test "when systemd can't say whether the HUD runs, it fails and changes nothing" {
  console_hud
  touch "$FAKES/no-manager"
  check
  [ "$status" -eq 1 ]
  grep -qx -- "- FAIL exact-app's state read: Failed to connect to user scope bus" <<< "$output"
  [ "$(grep -c 'stop\|start\|dispatch\|systemd-run' "$CALLS")" -eq 0 ]
}
