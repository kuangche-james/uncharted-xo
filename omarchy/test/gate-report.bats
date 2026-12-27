#!/usr/bin/env bats
# gate-report.sh runs every M4, M3 and M2 gate and bring-up check on the VM as
# `arch` and prints a pasteable Markdown report (#48, #93, #137). Every system
# command it reads is a fake here, and so is the Python gate helper.

bats_require_minimum_version 1.5.0
load hyprland-helpers

setup() {
  # Set by a git hook, these would point git at the caller's repository.
  unset "${!GIT_@}"
  WORK="$(mktemp -d)"
  FAKES="$WORK/fakes"
  mkdir -p "$WORK/bin" "$FAKES/active" "$WORK/home/.local/state/omarchy/current"

  RUNTIME="$WORK/run/user/1000"
  LIVE=live_1700000500_2
  CRASHED=crashed_1700000000_1 # sorted before the live one
  live_hyprland "$LIVE"

  # A fake that prints $FAKES/<name>.out and exits with $FAKES/<name>.status.
  local name
  for name in vulkaninfo ss journalctl fc-list; do
    cat > "$WORK/bin/$name" <<FAKE
#!/usr/bin/env bash
echo "$name" >> "$WORK/calls"
[ -e "$FAKES/$name.out" ] && cat "$FAKES/$name.out"
exit "\$(cat "$FAKES/$name.status" 2>/dev/null || echo 0)"
FAKE
  done
  # Fakes that change something, or whose order matters, log one line per call
  # to $WORK/calls.
  : > "$WORK/calls"
  # signal-run NAME: with $FAKES/signal-in-NAME, sends the run the signal named
  # there (TERM, HUP, INT), from inside the fake NAME. A subshell keeps its
  # parent's command line, so the run is the last ancestor running
  # gate-report.sh before the first one that isn't.
  cat > "$WORK/bin/signal-run" <<FAKE
#!/usr/bin/env bash
[ -e "$FAKES/signal-in-\$1" ] || exit 0
pid=\$PPID run=''
while [ "\$pid" -gt 1 ]; do
  if tr '\\0' ' ' < "/proc/\$pid/cmdline" | grep -q 'gate-report.sh'; then
    run=\$pid
  elif [ -n "\$run" ]; then
    break
  fi
  pid="\$(awk '{ print \$4 }' "/proc/\$pid/stat")"
done
kill -"\$(cat "$FAKES/signal-in-\$1")" "\$run"
FAKE
  # hud-is EVENT: whether EVENT has befallen the Console's HUD, PID 4242: once
  # $WORK/calls has a line that matches the pattern in $FAKES/hud-EVENT-at.
  # EVENT is stopped (hud-window-check stops it too, by $FAKES/hud-stopped),
  # windowless (it still runs) or restarted (it runs again, as PID 4343). With
  # hud-EVENT-while, only the last line counts, so the event passes.
  cat > "$WORK/bin/hud-is" <<FAKE
#!/usr/bin/env bash
[ "\$1" != stopped ] || [ ! -e "$FAKES/hud-stopped" ] || exit 0
[ ! -e "$FAKES/hud-\$1-while" ] || { tail -n 1 "$WORK/calls" | grep -q -- "\$(cat "$FAKES/hud-\$1-while")"; exit; }
[ -e "$FAKES/hud-\$1-at" ] && grep -q -- "\$(cat "$FAKES/hud-\$1-at")" "$WORK/calls"
FAKE
  # hold-e2e: with $FAKES/hold-e2e, which only its first caller finds, stops
  # there until the test removes $FAKES/held-e2e, for 60 s at most. A signal
  # doesn't end it, as with a check that is slow to stop.
  cat > "$WORK/bin/hold-e2e" <<FAKE
#!/usr/bin/env bash
trap '' HUP INT TERM
mv "$FAKES/hold-e2e" "$FAKES/held-e2e" 2> /dev/null || exit 0
while [ -e "$FAKES/held-e2e" ] && [ "\$SECONDS" -lt 60 ]; do /usr/bin/sleep 0.05; done
rm -f "$FAKES/held-e2e"
FAKE
  # Fake Python helpers. analytics.gate prints $FAKES/gate-python.out and exits
  # with $FAKES/gate-python.status; analytics.e2e does the same with e2e.out
  # and e2e.status, and writes its three files to --out-dir. `analytics.surface_log wait` prints the
  # first verdict left in $FAKES/verdicts (default confirmed) for the Writer's
  # current Surface Commit, with the real one's exit statuses; a superseded one
  # means a newer commit has landed, with the state in $FAKES/tapped if any.
  cat > "$WORK/bin/gate-python" <<FAKE
#!/usr/bin/env bash
case "\$2" in
  analytics.gate)
    cat "$FAKES/gate-python.out"
    exit "\$(cat "$FAKES/gate-python.status" 2>/dev/null || echo 0)" ;;
  analytics.e2e)
    echo "e2e in \$PWD: \${*:3}" >> "$WORK/calls"
    signal-run e2e
    hold-e2e
    while [ "\$1" != --out-dir ]; do shift; done
    for file in e2e-district.png e2e-layer-Parking.png e2e-summary.json; do
      echo fake > "\$2/\$file"
    done
    cat "$FAKES/e2e.out"
    exit "\$(cat "$FAKES/e2e.status" 2>/dev/null || echo 0)" ;;
  analytics.surface_log)
    [ "\$3 \$4" = "wait --state-id" ] || exit 2
    [ "\$5" = "\$(writer-state | jq -r .state_id)" ] || { echo "no Surface Commit \$5" >&2; exit 4; }
    verdict="\$(head -n 1 "$FAKES/verdicts" 2>/dev/null)"
    [ -z "\$verdict" ] || sed -i 1d "$FAKES/verdicts"
    echo "verdict \${verdict:=confirmed}" >> "$WORK/calls"
    if [ "\$verdict" = superseded ]; then
      echo >> "$FAKES/commits"
      [ ! -e "$FAKES/tapped" ] || cat "$FAKES/tapped" > "$FAKES/state.json"
    fi
    echo "\$verdict"
    [[ \$verdict =~ ^(confirmed|superseded)$ ]] ;;
esac
FAKE
  # Fake hud-window-check: prints $FAKES/hud-window-check.out, exits with its
  # .status, and like the real one leaves the Console's HUD stopped.
  cat > "$WORK/bin/hud-window-check" <<FAKE
#!/usr/bin/env bash
echo hud-window-check >> "$WORK/calls"
touch "$FAKES/hud-stopped"
signal-run hud
cat "$FAKES/hud-window-check.out"
exit "\$(cat "$FAKES/hud-window-check.status" 2>/dev/null || echo 0)"
FAKE
  # Fake systemctl: `systemctl --user is-active UNIT...` prints each unit's
  # state from $FAKES/active/UNIT (default active) and, like the real one,
  # exits 0 when at least one of them is active. `show` knows the Workbench's
  # environment and the HUD's state and PID. restart and start bring the HUD
  # back, or fail while $FAKES/hud-broken exists. `show` fails while
  # $FAKES/no-user-bus exists; its first call removes one that says `once`.
  cat > "$WORK/bin/systemctl" <<FAKE
#!/usr/bin/env bash
verb="\$2"
shift 2
case "\$verb" in
  restart | start)
    echo "systemctl \$verb \$*" >> "$WORK/calls"
    [ ! -e "$FAKES/hud-broken" ] || { printf '%s\n' 'Job for exact-app.service failed.' 'See journalctl.'; exit 1; }
    rm -f "$FAKES/hud-stopped" "$FAKES/hud-"*-at ;;
  show)
    if [ -e "$FAKES/no-user-bus" ]; then
      ! grep -q once "$FAKES/no-user-bus" || rm "$FAKES/no-user-bus"
      echo 'Failed to connect to bus' >&2
      exit 1
    fi
    case "\$*" in
      "-p Environment --value workbench") cat "$FAKES/workbench-env" ;;
      "-p MainPID --value exact-app") echo 4242 ;;
      "-p MainPID -p ActiveState exact-app")
        if hud-is stopped; then printf '%s\n' MainPID=0 ActiveState=failed
        elif hud-is restarted; then printf '%s\n' MainPID=4343 ActiveState=active
        else printf '%s\n' MainPID=4242 ActiveState=active; fi ;;
      *) exit 2 ;;
    esac ;;
  is-active)
    status=3
    for unit in "\$@"; do
      state="\$(cat "$FAKES/active/\$unit" 2>/dev/null || echo active)"
      echo "\$state"
      [ "\$state" != active ] || status=0
    done
    exit "\$status" ;;
esac
FAKE
  # Fake hyprctl: only the live instance, named in HYPRLAND_INSTANCE_SIGNATURE,
  # answers: `-j clients` with $FAKES/clients.json, less the HUD's window once
  # it has stopped or lost it, `-j monitors` with $FAKES/hyprctl-j.out, and
  # anything else with $FAKES/hyprctl.out.
  cat > "$WORK/bin/hyprctl" <<FAKE
#!/usr/bin/env bash
if [ "\${HYPRLAND_INSTANCE_SIGNATURE:-}" != "$LIVE" ]; then
  echo "Couldn't connect to \$XDG_RUNTIME_DIR/hypr/\${HYPRLAND_INSTANCE_SIGNATURE:-}/.socket.sock. (4)"
  exit 4
fi
case " \$* " in
  *" clients "*)
    if hud-is stopped || hud-is windowless; then
      jq 'map(select(.class != "tw.uncharted.taipeipulse"))' "$FAKES/clients.json"
    elif hud-is restarted; then
      sed 's/"pid": 4242/"pid": 4343/' "$FAKES/clients.json"
    else
      cat "$FAKES/clients.json"
    fi ;;
  *" -j "*) cat "$FAKES/hyprctl-j.out" ;;
  *) cat "$FAKES/hyprctl.out" ;;
esac
FAKE
  # Fake bun: logs "<folder>: <args> (EXACT=…)" to $WORK/bun-calls, then prints
  # $FAKES/bun-<first word after the script>.out and exits with its .status:
  # bun-setup for `scripts/exact.mjs setup --check …`, bun-test for
  # `exact.mjs test linux`.
  cat > "$WORK/bin/bun" <<FAKE
#!/usr/bin/env bash
echo "\$PWD: \$* (EXACT=\${EXACT:-})" >> "$WORK/bun-calls"
echo "bun \$2" >> "$WORK/calls"
if [ "\$2" = test ]; then
  cat "$FAKES/state.json" > "$WORK/state-at-test"
  [ ! -e "$FAKES/test-leaves-state" ] || cp "$FAKES/test-leaves-state" "$FAKES/state.json"
  signal-run test
fi
[ -e "$FAKES/bun-\$2.out" ] && cat "$FAKES/bun-\$2.out"
exit "\$(cat "$FAKES/bun-\$2.status" 2>/dev/null || echo 0)"
FAKE
  # Fake dev build: a headless EXACT_SMOKE run prints
  # $FAKES/painter-<EXACT_PAINTER>.out, and logs its folder and display env.
  cat > "$WORK/bin/exact-app-linux" <<FAKE
#!/usr/bin/env bash
echo "\$EXACT_PAINTER in \$PWD: SMOKE=\${EXACT_SMOKE:-} WAYLAND_DISPLAY=\${WAYLAND_DISPLAY:-} NODEVICE_SELECT=\${NODEVICE_SELECT:-}" \
  >> "$WORK/painter-calls"
cat "$FAKES/painter-\$EXACT_PAINTER.out"
exit "\$(cat "$FAKES/painter-\$EXACT_PAINTER.status" 2>/dev/null || echo 0)"
FAKE
  # The fake Writer's Surface State: $FAKES/state.json, plus a state_id and
  # theme_version that count the lines in $FAKES/commits and
  # $FAKES/theme-reloads.
  cat > "$WORK/bin/writer-state" <<FAKE
#!/usr/bin/env bash
jq -c --arg id "s_\$(wc -l < "$FAKES/commits")" --argjson theme "\$(wc -l < "$FAKES/theme-reloads")" \
  '. + {state_id: \$id, theme_version: \$theme}' "$FAKES/state.json"
FAKE
  # Fake curl: GET /kpi answers {"state": …} and POST /filter replaces
  # $FAKES/state.json, failing with 7 while $FAKES/writer-down exists; the
  # first POST of the state in $FAKES/refuse-once fails with 22. With N in
  # $FAKES/fail-kpi or fail-theme, that path's Nth request fails with 7. Any
  # other URL (GET /theme) prints $FAKES/curl.out and exits with
  # $FAKES/curl.status.
  cat > "$WORK/bin/curl" <<FAKE
#!/usr/bin/env bash
url="\${*: -1}"
fail="$FAKES/fail-\${url##*/}"
if [ -s "\$fail" ]; then
  left="\$(( \$(cat "\$fail") - 1 ))"
  if [ "\$left" -eq 0 ]; then rm "\$fail"; exit 7; fi
  echo "\$left" > "\$fail"
fi
case "\$url" in
  */kpi | */filter)
    [ ! -e "$FAKES/writer-down" ] || exit 7
    if [ "\${url##*/}" = filter ]; then
      while [ "\$#" -gt 0 ] && [ "\$1" != -d ]; do shift; done
      if [ -e "$FAKES/refuse-once" ] && [ "\$2" = "\$(cat "$FAKES/refuse-once")" ]; then
        rm "$FAKES/refuse-once"
        exit 22
      fi
      echo "filter \$2" >> "$WORK/calls"
      if flock -n "\$XDG_RUNTIME_DIR/gate-report.lock" true; then echo free; else echo held; fi > "$FAKES/lock-at-last-filter"
      echo "\$2" > "$FAKES/state.json"
      echo >> "$FAKES/commits"
    else
      echo "{\"state\": \$(writer-state), \"citywide_bikes\": 936}"
    fi ;;
  *)
    [ -e "$FAKES/curl.out" ] && cat "$FAKES/curl.out"
    exit "\$(cat "$FAKES/curl.status" 2>/dev/null || echo 0)" ;;
esac
FAKE
  # Fake theme engine: switches the theme name, and its hook has the Writer
  # reload it, unless $FAKES/hook-broken exists. Fails, changing nothing, with
  # $FAKES/theme-set.status.
  cat > "$WORK/bin/omarchy-theme-set" <<FAKE
#!/usr/bin/env bash
echo "theme \$1 (wait=\${OMARCHY_THEME_WAIT:-})" >> "$WORK/calls"
[ ! -e "$FAKES/theme-set.status" ] || { echo 'theme engine broke'; exit "\$(cat "$FAKES/theme-set.status")"; }
echo "\$1" > "$WORK/home/.local/state/omarchy/current/theme.name"
if [ ! -e "$FAKES/hook-broken" ]; then
  echo "{\"name\": \"\$1\", \"is_fallback\": false}" > "$FAKES/curl.out"
  echo >> "$FAKES/theme-reloads"
  echo >> "$FAKES/commits"
fi
signal-run theme
FAKE
  # Fake grim: a picture of what the Console shows, to its last argument.
  cat > "$WORK/bin/grim" <<FAKE
#!/usr/bin/env bash
echo "grim \${*: -1}: \$(jq -r '"\(.layer) \(.district)"' "$FAKES/state.json") \$(jq -r .name "$FAKES/curl.out") on \${WAYLAND_DISPLAY:-}" >> "$WORK/calls"
[ ! -e "$FAKES/grim.status" ] || { echo half > "\${*: -1}"; printf '%s\n' 'compositor refused' 'usage: grim'; exit "\$(cat "$FAKES/grim.status")"; }
echo PNG > "\${*: -1}"
FAKE
  # Fake sleep: returns at once, but `date +%s` moves on by as much, so a wait
  # reaches its deadline. It refuses %3N, which the Rust date on CI's runner
  # gets wrong: .018 s prints as 183.
  echo 0 > "$FAKES/slept"
  cat > "$WORK/bin/sleep" <<FAKE
#!/usr/bin/env bash
echo "sleep \$1" >> "$WORK/calls"
echo "\$(( \$(cat "$FAKES/slept") + \$1 ))" > "$FAKES/slept"
FAKE
  cat > "$WORK/bin/date" <<FAKE
#!/usr/bin/env bash
if [[ "\$*" == *%3N* ]]; then
  exit 1
elif [ "\$*" = +%s ]; then
  echo "\$(( \$(/usr/bin/date +%s) + \$(cat "$FAKES/slept") ))"
else
  exec /usr/bin/date "\$@"
fi
FAKE
  # Fake df: the home folder's free MiB (`-B1M`) from $FAKES/df-home.out, and
  # anything else from $FAKES/df.out.
  cat > "$WORK/bin/df" <<FAKE
#!/usr/bin/env bash
case " \$* " in
  *" -B1M "*) cat "$FAKES/df-home.out" ;;
  *) cat "$FAKES/df.out" ;;
esac
FAKE
  # Fake git: `git -C <the Exact checkout> rev-parse HEAD` prints
  # $FAKES/exact-head; any other call goes to the real git.
  cat > "$WORK/bin/git" <<FAKE
#!/usr/bin/env bash
if [ "\$*" = "-C $WORK/home/exact rev-parse HEAD" ]; then
  cat "$FAKES/exact-head" 2>/dev/null || { echo 'fatal: not a git repository' >&2; exit 128; }
  exit 0
fi
exec /usr/bin/git "\$@"
FAKE
  chmod +x "$WORK/bin/"*
  mkdir -p "$WORK/home/exact"

  healthy_vm
}

teardown() {
  rm -f "$FAKES/held-e2e"
  [ -z "${FIRST_RUN:-}" ] || wait "$FIRST_RUN" || true
  stop_hyprland
  rm -rf "$WORK"
}

# healthy_vm: every fake answers as a VM that passes every check.
healthy_vm() {
  cat > "$FAKES/vulkaninfo.out" <<'OUT'
Devices:
========
GPU0:
	apiVersion         = 1.4.318
	deviceType         = PHYSICAL_DEVICE_TYPE_CPU
	deviceName         = llvmpipe (LLVM 21.1.6, 256 bits)
	driverID           = DRIVER_ID_MESA_LLVMPIPE
	driverName         = llvmpipe
OUT
  cat > "$FAKES/hyprctl.out" <<'OUT'
Monitor Virtual-1 (ID 0):
	1920x1080@60.00000 at 0x0
OUT
  echo '[{"id": 0, "name": "Virtual-1", "width": 1920, "height": 1080, "scale": 1.00}]' \
    > "$FAKES/hyprctl-j.out"
  # As the VM's Hyprland placed them in the #120 check.
  windows '.'
  echo 'LISTEN 0      5          127.0.0.1:5900       0.0.0.0:*' > "$FAKES/ss.out"
  writer_logged "$(date -u -d '30 seconds ago' --iso-8601=ns | tr , .)" \
    "{'YouBike': 'live', 'Parking': 'live', 'AirBox': 'live'}"
  printf '%s\n' \
    "- PASS live YouBike capture (scratch folder): origins {'YouBike': 'live'}" \
    "- PASS hud_readout under 100 ms (synthetic 24h history): best of 5: 41.0 ms over 1440 Pulse Snapshots" \
    > "$FAKES/gate-python.out"
  echo tokyo-night > "$WORK/home/.local/state/omarchy/current/theme.name"
  echo '{"name": "tokyo-night", "is_fallback": false}' > "$FAKES/curl.out"
  printf '%s\n' 'Size  Avail' ' 30G    21G' > "$FAKES/df.out"
  printf '%s\n' 'Avail' '21504' > "$FAKES/df-home.out"
  echo '{"district":"中正區","layer":"Parking"}' > "$FAKES/state.json"
  printf '%s\n' '- PASS end-to-end tap district-中正區: HUD and surface_state.json show it' \
    '- RECORD end-to-end acknowledging sessions: s_abc' > "$FAKES/e2e.out"
  echo 'TAIPEI_PULSE_DATA_DIR=/home/arch/uncharted-xo/data PYTHONHASHSEED=0' > "$FAKES/workbench-env"
  mkdir -p "$WORK/home/.config/omarchy/hooks"
  install -m 755 /dev/null "$WORK/home/.config/omarchy/hooks/theme-set"
  : > "$FAKES/commits"
  : > "$FAKES/theme-reloads"
  echo '/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc: Noto Sans CJK TC:style=Regular' \
    > "$FAKES/fc-list.out"
  printf '%s\n' 'installing packages' 'OMARCHY-LITE READY 5aa6bf4' > "$WORK/setup.log"
  printf '%s\n' 'rustup  ok' 'Rust    ok' 'Bun     ok' 'Linux: ready' > "$FAKES/bun-setup.out"
  printf '%s\n' 'smoke: zones present … ok' '12 passed, 0 failed' > "$FAKES/bun-test.out"
  echo e525fdb8735f6fc44e4e97eb7c538ee1a2301853 > "$FAKES/exact-head"
  printf '%s\n' \
    '- RECORD tiny-skia time to window: 812 ms' \
    '- PASS tiny-skia float took effect' \
    '- PASS Keyboard picks the Parking Layer: via send_shortcut' \
    '- RECORD tiny-skia CPU and RSS: 4.1% CPU, 70312 kB RSS' \
    '- PASS vello unit active after the burst' \
    'grim failed: vello-tiled.png' \
    > "$FAKES/hud-window-check.out"
  printf '%s\n' 'boot 32.0 ms; 212 nodes; root 960x1080; error none' 'painter: cpu' \
    > "$FAKES/painter-cpu.out"
  printf '%s\n' 'boot 356.0 ms; 212 nodes; root 960x1080; error none' \
    'painter: gpu — llvmpipe (LLVM 23.1.5, 256 bits) (Vulkan); device 33.0 ms, shaders 151.0 ms (compiled)' \
    > "$FAKES/painter-gpu.out"
}

# windows JQ: the Console's two windows, the Workbench mapped first, changed by
# JQ: .[0] is the Workbench, .[1] the HUD.
windows() {
  jq "$1" > "$FAKES/clients.json" <<'JSON'
[{"address": "0x5581", "mapped": true, "at": [967, 12], "size": [941, 1056],
  "workspace": {"id": 1, "name": "1"}, "floating": false, "class": "chrome-127.0.0.1__-Default", "pid": 4100},
 {"address": "0x5582", "mapped": true, "at": [12, 12], "size": [941, 1056],
  "workspace": {"id": 1, "name": "1"}, "floating": false, "class": "tw.uncharted.taipeipulse", "pid": 4242}]
JSON
}

# writer_logged TIME ORIGINS: the Writer's journal ends with that capture line.
writer_logged() {
  printf '%s\n' \
    "2026-12-12 01:00:00,000 INFO HTTP API on 127.0.0.1:8787" \
    "2026-12-12 01:00:01,000 INFO Pulse Snapshot $1: $2" \
    > "$FAKES/journalctl.out"
}

gate_report() { run --separate-stderr gate_run; }

gate_run() {
  env -i PATH="$WORK/bin:/usr/bin:/bin" HOME="$WORK/home" \
    XDG_RUNTIME_DIR="$RUNTIME" \
    OMARCHY_GATE_PYTHON="$WORK/bin/gate-python" OMARCHY_SETUP_LOG="$WORK/setup.log" \
    OMARCHY_PULSE_ENV="${OMARCHY_PULSE_ENV:-$WORK/no-pulse.env}" OMARCHY_EXACT_DIR="$WORK/home/exact" \
    OMARCHY_HUD_DEV_BINARY="$WORK/bin/exact-app-linux" \
    OMARCHY_HUD_WINDOW_CHECK="$WORK/bin/hud-window-check" ${DISPLAY_ENV:+"$DISPLAY_ENV"} \
    "$BATS_TEST_DIRNAME/../gate-report.sh"
}

@test "on a healthy VM, the Lavapipe gate passes and the report exits 0" {
  gate_report

  [ "$status" -eq 0 ]
  grep -Fqx -- '- PASS Lavapipe in vulkaninfo: llvmpipe (LLVM 21.1.6, 256 bits)' <<< "$output"
}

@test "without Lavapipe, the gate fails and the report exits 1 with the raw output" {
  printf '%s\n' 'ERROR: [Loader Message] Code 0 : loader_icd_scan: Can not find ICD' \
    > "$FAKES/vulkaninfo.out"
  echo 1 > "$FAKES/vulkaninfo.status"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- "- FAIL Lavapipe in vulkaninfo: deviceName is 'missing', not llvmpipe" <<< "$output"
  grep -q 'loader_icd_scan: Can not find ICD' <<< "$output"
}

@test "on a healthy VM, Virtual-1, the wayvnc bind and both display units pass" {
  gate_report

  grep -Fqx -- '- PASS Virtual-1 in hyprctl monitors: Monitor Virtual-1 (ID 0):' <<< "$output"
  grep -Fqx -- '- PASS wayvnc listens on 127.0.0.1:5900 only: 127.0.0.1:5900' <<< "$output"
  grep -Fqx -- '- PASS hyprland-headless and wayvnc active: active active' <<< "$output"
}

@test "with no Virtual-1 monitor, that gate fails and the checks after it still run" {
  : > "$FAKES/hyprctl.out"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '- FAIL Virtual-1 in hyprctl monitors: no Virtual-1 monitor; saw none' <<< "$output"
  grep -q -- '- PASS wayvnc listens on 127.0.0.1:5900 only' <<< "$output"
}

@test "wayvnc on any address but loopback fails the gate" {
  printf '%s\n' \
    'LISTEN 0      5          127.0.0.1:5900       0.0.0.0:*' \
    'LISTEN 0      5            0.0.0.0:5900       0.0.0.0:*' > "$FAKES/ss.out"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- "- FAIL wayvnc listens on 127.0.0.1:5900 only: listening on '0.0.0.0:5900 127.0.0.1:5900'" <<< "$output"
}

@test "with nothing on port 5900, the wayvnc gate fails" {
  : > "$FAKES/ss.out"

  gate_report

  grep -Fqx -- "- FAIL wayvnc listens on 127.0.0.1:5900 only: listening on 'nothing'" <<< "$output"
}

@test "an inactive wayvnc unit fails the gate" {
  echo failed > "$FAKES/active/wayvnc"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '- FAIL hyprland-headless and wayvnc active: active failed' <<< "$output"
}

@test "the Python checks' lines go in the gate list as the helper prints them" {
  gate_report

  [ "$status" -eq 0 ]
  grep -Fqx -- "- PASS live YouBike capture (scratch folder): origins {'YouBike': 'live'}" <<< "$output"
  grep -Fqx -- '- PASS hud_readout under 100 ms (synthetic 24h history): best of 5: 41.0 ms over 1440 Pulse Snapshots' <<< "$output"
}

@test "a failing Python check fails the gate" {
  echo "- FAIL live YouBike capture (scratch folder): origins {'YouBike': 'fixture'}" \
    > "$FAKES/gate-python.out"
  echo 1 > "$FAKES/gate-python.status"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- "- FAIL live YouBike capture (scratch folder): origins {'YouBike': 'fixture'}" <<< "$output"
}

@test "the Python checks read the data folder named in the shared env file" {
  echo 'TAIPEI_PULSE_DATA_DIR=/home/arch/uncharted-xo/data' > "$WORK/pulse.env"
  cat > "$WORK/bin/gate-python" <<FAKE
#!/usr/bin/env bash
echo "\$*" > "$WORK/gate-args"
echo "\$TAIPEI_PULSE_DATA_DIR" > "$WORK/gate-data-dir"
FAKE

  OMARCHY_PULSE_ENV="$WORK/pulse.env" gate_report

  [ "$(cat "$WORK/gate-args")" = '-m analytics.gate' ]
  [ "$(cat "$WORK/gate-data-dir")" = /home/arch/uncharted-xo/data ]
}

@test "a Python helper that crashes before any check still fails the gate" {
  echo "ModuleNotFoundError: No module named 'analytics'" > "$FAKES/gate-python.out"
  echo 1 > "$FAKES/gate-python.status"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '- FAIL Python gate checks: python -m analytics.gate exited 1' <<< "$output"
  grep -Fqx "ModuleNotFoundError: No module named 'analytics'" <<< "$output"
  # No blank line splits the gate list.
  [ "$(sed -n '/^### Gate checks/,/^### Bring-up/p' <<< "$output" |
    sed -n '/^#### M2 regression/,$p' | grep -c '^$')" -eq 2 ]
}

WRITER_CHECK="Writer's latest Pulse Snapshot under 2 minutes old with YouBike live"

@test "a fresh live capture in the Writer's journal passes" {
  gate_report

  # Its 30 s, and the M4 steps' six 6 s waits.
  grep -Eq -- "^- PASS $WRITER_CHECK: (6[6-9]|7[0-7]) s old, origins \{'YouBike': 'live'" <<< "$output"
}

@test "a Writer capture over 2 minutes old fails the gate" {
  writer_logged "$(date -u -d '3 minutes ago' --iso-8601=seconds)" "{'YouBike': 'live'}"

  gate_report

  [ "$status" -eq 1 ]
  grep -Eq -- "^- FAIL $WRITER_CHECK: (21[6-9]|22[0-7]) s old" <<< "$output"
}

@test "a Writer capture with YouBike from a fallback fails the gate" {
  writer_logged "$(date -u --iso-8601=seconds)" "{'YouBike': 'last_good', 'Parking': 'live'}"

  gate_report

  [ "$status" -eq 1 ]
  grep -Eq -- "^- FAIL $WRITER_CHECK: [0-9]+ s old, origins \{'YouBike': 'last_good'" <<< "$output"
}

@test "a Writer journal with no capture line fails the gate" {
  echo "2026-12-12 01:00:00,000 ERROR Pulse Snapshot skipped: every Layer failed" \
    > "$FAKES/journalctl.out"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- "- FAIL $WRITER_CHECK: no Pulse Snapshot line in the Writer's journal" <<< "$output"
}

@test "on a healthy VM, every bring-up check passes" {
  gate_report

  [ "$status" -eq 0 ]
  grep -Fqx -- '- PASS writer, hyprland-headless, wayvnc and workbench active: active active active active' <<< "$output"
  grep -Fqx -- '- PASS theme.name is tokyo-night: tokyo-night' <<< "$output"
  grep -Fqx -- '- PASS GET /theme is not the fallback: "is_fallback": false' <<< "$output"
  grep -Fqx -- '- PASS root disk about 30 GB: size 30G, free 21G' <<< "$output"
  grep -Fqx -- '- PASS a Traditional Chinese font: 1 font, first Noto Sans CJK TC' <<< "$output"
  grep -Fqx -- '- PASS last setup line is READY: OMARCHY-LITE READY 5aa6bf4' <<< "$output"
}

@test "bring-up failures are recorded but do not fail the gate" {
  echo 'inactive' > "$FAKES/active/workbench"
  printf '%s\n' 'Size  Avail' ' 10G     2G' > "$FAKES/df.out"
  : > "$FAKES/fc-list.out"
  printf '%s\n' 'OMARCHY-LITE READY 1111111' 'OMARCHY-LITE FAILED packages' > "$WORK/setup.log"

  gate_report

  [ "$status" -eq 0 ]
  grep -Fqx -- '- FAIL writer, hyprland-headless, wayvnc and workbench active: active active active inactive' <<< "$output"
  grep -Fqx -- '- FAIL root disk about 30 GB: size 10G, free 2G' <<< "$output"
  grep -Fqx -- '- FAIL a Traditional Chinese font: no font for zh-tw' <<< "$output"
  grep -Fqx -- '- FAIL last setup line is READY: OMARCHY-LITE FAILED packages' <<< "$output"
}

# A working theme engine leaves tokyo-night behind (M4's theme step), so only
# a broken one leaves these two something to record.
@test "a theme left wrong, or served from the fallback, is recorded" {
  echo 1 > "$FAKES/theme-set.status"
  echo 'catppuccin' > "$WORK/home/.local/state/omarchy/current/theme.name"
  echo '{"name": "tokyo-night", "is_fallback": true}' > "$FAKES/curl.out"

  gate_report

  grep -Fqx -- '- FAIL theme.name is tokyo-night: catppuccin' <<< "$output"
  grep -Fqx -- '- FAIL GET /theme is not the fallback: the Tokyo Night fallback' <<< "$output"
}

@test "an unreachable GET /theme and a missing setup log are recorded as failures" {
  echo 7 > "$FAKES/curl.status"
  rm "$WORK/setup.log"

  gate_report

  grep -Fqx -- '- FAIL GET /theme is not the fallback: no answer from 127.0.0.1:8787' <<< "$output"
  grep -Fqx -- '- FAIL last setup line is READY: no OMARCHY-LITE line in the setup log' <<< "$output"
}

@test "the report opens with the commit it ran at and the gate result" {
  gate_report

  [ "${lines[0]}" = '## M4 gate report' ]
  grep -Eq -- "^Commit \`[0-9a-f]{40}\`, run at [0-9-]+T[0-9:]+Z\.$" <<< "$output"
  grep -Fqx -- '**Gate: PASS**' <<< "$output"
}

@test "a failed gate check shows in the result line" {
  : > "$FAKES/hyprctl.out"

  gate_report

  grep -Fqx -- '**Gate: FAIL**' <<< "$output"
}

@test "when ss itself fails, the wayvnc gate fails without guessing a bind" {
  echo 'Cannot open netlink socket: Permission denied' > "$FAKES/ss.out"
  echo 1 > "$FAKES/ss.status"

  gate_report

  grep -Fqx -- "- FAIL wayvnc listens on 127.0.0.1:5900 only: ss exited 1" <<< "$output"
}

@test "an unreadable capture time fails the journal gate and the report still prints" {
  writer_logged "2026-13-45T99:00:00+00:00" "{'YouBike': 'live'}"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- "- FAIL $WRITER_CHECK: unreadable capture time '2026-13-45T99:00:00+00:00'" <<< "$output"
  grep -Fq -- '- PASS last setup line is READY' <<< "$output"
}

@test "a Python helper that prints no check lines fails the gate" {
  : > "$FAKES/gate-python.out"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '- FAIL Python gate checks: python -m analytics.gate printed no checks' <<< "$output"
}

@test "with no Virtual-1 monitor, the failure names the monitors there are" {
  printf '%s\n' 'Monitor HEADLESS-1 (ID 0):' '	1920x1080@60.00000 at 0x0' > "$FAKES/hyprctl.out"

  gate_report

  grep -Fqx -- '- FAIL Virtual-1 in hyprctl monitors: no Virtual-1 monitor; saw HEADLESS-1' <<< "$output"
}

@test "fc-list failing is recorded as no font, not counted as one" {
  echo 'fc-list: command failed' > "$FAKES/fc-list.out"
  echo 1 > "$FAKES/fc-list.status"

  gate_report

  grep -Fqx -- '- FAIL a Traditional Chinese font: fc-list exited 1' <<< "$output"
}

@test "a crashed Hyprland's leftover folder, sorted first, fails neither monitor check" {
  crashed_hyprland "$CRASHED"

  gate_report

  [ "$status" -eq 0 ]
  grep -Fqx -- '- PASS Virtual-1 in hyprctl monitors: Monitor Virtual-1 (ID 0):' <<< "$output"
  grep -Fqx -- '- PASS monitor scale 1.0: Virtual-1 at 1' <<< "$output"
}

@test "with no live Hyprland, both monitor checks fail and name the folder searched" {
  rm -r "$RUNTIME/hypr/$LIVE"
  crashed_hyprland "$CRASHED"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- "- FAIL Virtual-1 in hyprctl monitors: no live Hyprland instance in $RUNTIME/hypr" <<< "$output"
  grep -Fqx -- "- FAIL monitor scale 1.0: no live Hyprland instance in $RUNTIME/hypr" <<< "$output"
}

@test "hyprctl failing on the live Hyprland fails both monitor checks" {
  printf '#!/usr/bin/env bash\necho "Couldn'"'"'t connect"\nexit 4\n' > "$WORK/bin/hyprctl"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '- FAIL Virtual-1 in hyprctl monitors: hyprctl exited 4' <<< "$output"
  grep -Fqx -- '- FAIL monitor scale 1.0: hyprctl exited 4' <<< "$output"
  grep -Fqx "Couldn't connect" <<< "$output"
}

@test "an inherited signature from a crashed Hyprland is ignored" {
  crashed_hyprland "$CRASHED"

  DISPLAY_ENV="HYPRLAND_INSTANCE_SIGNATURE=$CRASHED" gate_report

  [ "$status" -eq 0 ]
  grep -Fqx -- '- PASS Virtual-1 in hyprctl monitors: Monitor Virtual-1 (ID 0):' <<< "$output"
  grep -Fqx -- '- PASS monitor scale 1.0: Virtual-1 at 1' <<< "$output"
}

@test "M3: every monitor at scale 1.0 passes the scale gate" {
  gate_report

  [ "$status" -eq 0 ]
  grep -Fqx -- '- PASS monitor scale 1.0: Virtual-1 at 1' <<< "$output"
}

@test "M3: a monitor at any other scale fails the scale gate" {
  echo '[{"name": "Virtual-1", "scale": 1.25}, {"name": "HEADLESS-2", "scale": 1}]' \
    > "$FAKES/hyprctl-j.out"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '- FAIL monitor scale 1.0: Virtual-1 at 1.25, HEADLESS-2 at 1' <<< "$output"
}

@test "M3: no monitors in hyprctl's JSON fails the scale gate" {
  echo 'HYPRLAND_INSTANCE_SIGNATURE invalid' > "$FAKES/hyprctl-j.out"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '- FAIL monitor scale 1.0: no monitors in hyprctl -j monitors' <<< "$output"
}

@test "M3: exact setup --check passes when it exits 0, run in the Exact checkout" {
  gate_report

  [ "$status" -eq 0 ]
  grep -Fqx -- '- PASS exact setup --check --platform linux: Linux: ready' <<< "$output"
  grep -Fqx -- "$WORK/home/exact: scripts/exact.mjs setup --check --platform linux (EXACT=)" "$WORK/bun-calls"
}

@test "M3: exact setup --check exiting non-zero fails the gate with its output" {
  printf '%s\n' 'rustup  missing' 'Linux: not ready' > "$FAKES/bun-setup.out"
  echo 1 > "$FAKES/bun-setup.status"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '- FAIL exact setup --check --platform linux: exited 1; Linux: not ready' <<< "$output"
  grep -Fqx -- 'rustup  missing' <<< "$output"
}

@test "M3: Exact's commands find rustup in ~/.cargo/bin, which an SSH command's PATH lacks" {
  cat > "$WORK/bin/bun" <<FAKE
#!/usr/bin/env bash
echo "\$PATH" >> "$WORK/bun-path"
FAKE

  gate_report

  grep -q "^$WORK/home/.cargo/bin:" "$WORK/bun-path"
}

@test "M3: exact-app's smoke test passes when test linux exits 0, run in exact-app on the pin" {
  gate_report

  [ "$status" -eq 0 ]
  grep -Fqx -- '- PASS bun exact.mjs test linux (smoke test): 12 passed, 0 failed' <<< "$output"
  local app
  app="$(cd "$BATS_TEST_DIRNAME/../../exact-app" && pwd)"
  grep -Fqx -- "$app: exact.mjs test linux (EXACT=$WORK/home/exact)" "$WORK/bun-calls"
}

@test "M3: a failing smoke test fails the gate" {
  printf '%s\n' 'tap 中正區 … FAILED: state.district is null' '11 passed, 1 failed' > "$FAKES/bun-test.out"
  echo 1 > "$FAKES/bun-test.status"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '- FAIL bun exact.mjs test linux (smoke test): exited 1; 11 passed, 1 failed' <<< "$output"
}

@test "M3: each painter's headless smoke run passes with its painter line" {
  gate_report

  [ "$status" -eq 0 ]
  grep -Fqx -- '- PASS headless tiny-skia painter (EXACT_PAINTER=cpu): painter: cpu; boot 32.0 ms; 212 nodes; root 960x1080; error none' <<< "$output"
  grep -Fqx -- '- PASS headless vello painter (EXACT_PAINTER=gpu): painter: gpu — llvmpipe (LLVM 23.1.5, 256 bits) (Vulkan); device 33.0 ms, shaders 151.0 ms (compiled); boot 356.0 ms; 212 nodes; root 960x1080; error none' <<< "$output"
}

@test "M3: the painter runs are headless: no Wayland display, no device-select layer" {
  DISPLAY_ENV="WAYLAND_DISPLAY=wayland-1" gate_report

  local app
  app="$(cd "$BATS_TEST_DIRNAME/../../exact-app" && pwd)"
  grep -Fqx -- "cpu in $app: SMOKE=1 WAYLAND_DISPLAY= NODEVICE_SELECT=1" "$WORK/painter-calls"
  grep -Fqx -- "gpu in $app: SMOKE=1 WAYLAND_DISPLAY= NODEVICE_SELECT=1" "$WORK/painter-calls"
}

@test "M3: a painter that falls back or boots with an error fails its gate" {
  printf '%s\n' 'boot 40.0 ms; 1 nodes; root 0x0; error no GPU: no adapter' 'painter: cpu' \
    > "$FAKES/painter-gpu.out"
  printf '%s\n' 'boot 32.0 ms; 212 nodes; root 960x1080; error source kpi failed' 'painter: cpu' \
    > "$FAKES/painter-cpu.out"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '- FAIL headless vello painter (EXACT_PAINTER=gpu): painter: cpu; boot 40.0 ms; 1 nodes; root 0x0; error no GPU: no adapter' <<< "$output"
  grep -Fqx -- '- FAIL headless tiny-skia painter (EXACT_PAINTER=cpu): painter: cpu; boot 32.0 ms; 212 nodes; root 960x1080; error source kpi failed' <<< "$output"
}

@test "M3: a painter run that crashes or prints no painter line fails its gate" {
  echo 'Segmentation fault' > "$FAKES/painter-gpu.out"
  echo 139 > "$FAKES/painter-gpu.status"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '- FAIL headless vello painter (EXACT_PAINTER=gpu): exited 139, no painter line' <<< "$output"
  grep -Fqx -- 'Segmentation fault' <<< "$output"
}

@test "M3: hud-window-check's PASS lines join the gate list and its RECORD lines the record list" {
  gate_report

  [ "$status" -eq 0 ]
  local gates records
  gates="$(sed -n '/^### Gate checks/,/^### Bring-up/p' <<< "$output")"
  records="$(sed -n '/^### Bring-up/,/^### Raw output/p' <<< "$output")"
  grep -Fqx -- '- PASS tiny-skia float took effect' <<< "$gates"
  grep -Fqx -- '- PASS Keyboard picks the Parking Layer: via send_shortcut' <<< "$gates"
  grep -Fqx -- '- RECORD tiny-skia time to window: 812 ms' <<< "$records"
  grep -Fqx -- '- RECORD tiny-skia CPU and RSS: 4.1% CPU, 70312 kB RSS' <<< "$records"
  grep -Fqx -- 'grim failed: vello-tiled.png' <<< "$output"
}

@test "M3: a FAIL from hud-window-check fails the gate" {
  printf '%s\n' '- PASS tiny-skia float took effect' '- FAIL vello window followed the last resize' \
    > "$FAKES/hud-window-check.out"
  echo 1 > "$FAKES/hud-window-check.status"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '- FAIL vello window followed the last resize' <<< "$output"
}

@test "M3: a hud-window-check that prints no checks or exits non-zero alone fails the gate" {
  : > "$FAKES/hud-window-check.out"
  echo 2 > "$FAKES/hud-window-check.status"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '- FAIL HUD window checks: hud-window-check printed no checks' <<< "$output"
  grep -Fqx -- '- FAIL HUD window checks: hud-window-check exited 2' <<< "$output"
}

@test "M3: the Exact pin and the checkout's commit are recorded, and pass when they match" {
  gate_report

  grep -Fqx -- '- PASS Exact checkout at exact.pin: pin e525fdb8735f, ~/exact at e525fdb8735f' <<< "$output"
}

@test "M3: an Exact checkout off the pin, or missing, is recorded as a failure only" {
  echo 0123456789abcdef0123456789abcdef01234567 > "$FAKES/exact-head"

  gate_report

  [ "$status" -eq 0 ]
  grep -Fqx -- '- FAIL Exact checkout at exact.pin: pin e525fdb8735f, ~/exact at 0123456789ab' <<< "$output"

  rm "$FAKES/exact-head"
  gate_report
  [ "$status" -eq 0 ]
  grep -Fqx -- '- FAIL Exact checkout at exact.pin: pin e525fdb8735f, ~/exact at no commit' <<< "$output"
}

@test "M3: free space in the home folder is recorded, and fails under the 5 GiB the next build needs" {
  gate_report
  [ "$status" -eq 0 ]
  grep -Fqx -- '- PASS free space in ~ for the next Exact build: 21.0 GiB (5 GiB needed)' <<< "$output"

  # 5119 MiB: df -BG would round it up to 5G.
  printf '%s\n' 'Avail' ' 5119' > "$FAKES/df-home.out"
  gate_report
  [ "$status" -eq 0 ]
  grep -Fqx -- '- FAIL free space in ~ for the next Exact build: 4.9 GiB (5 GiB needed)' <<< "$output"
}

@test "M4: the report asks the owner for the three checks only a person can make" {
  gate_report

  local owner
  owner="$(sed -n '/^### Owner checks/,/^### Raw output/p' <<< "$output" | grep '^- ')"
  [ "$(grep -c '^- OWNER ' <<< "$owner")" -eq 3 ]
  sed -n 1p <<< "$owner" | grep -q '50/50 split.*both painters.*crisp in noVNC'
  sed -n 2p <<< "$owner" | grep -q 'tokyo-night → catppuccin-latte → tokyo-night.*restyled the HUD and the Workbench charts'
  sed -n 3p <<< "$owner" | grep -q 'owner-operated.*HUD clicks update the Workbench.*map brush filters the bar chart and table'
}

@test "each list has the M4 lines first, then M3's and M2's under regression headings" {
  gate_report

  local gates records
  gates="$(sed -n '/^### Gate checks/,/^### Bring-up/p' <<< "$output" | grep -E '^(#### |- )')"
  records="$(sed -n '/^### Bring-up/,/^### Owner checks/p' <<< "$output" | grep -E '^(#### |- )')"
  [ "$(grep '^####' <<< "$gates")" = $'#### M4\n#### M3 regression\n#### M2 regression' ]
  [ "$(grep '^####' <<< "$records")" = $'#### M4\n#### M3 regression\n#### M2 regression' ]
  grep -A1 -x '#### M3 regression' <<< "$gates" | grep -Fqx -- '- PASS monitor scale 1.0: Virtual-1 at 1'
  grep -A1 -x '#### M2 regression' <<< "$gates" | grep -Fqx -- '- PASS Lavapipe in vulkaninfo: llvmpipe (LLVM 21.1.6, 256 bits)'
  grep -A1 -x '#### M2 regression' <<< "$records" | grep -Fq -- 'writer, hyprland-headless, wayvnc and workbench active'
}

@test "M3: the report is also written to ~/gate.md, word for word" {
  gate_report

  [ "$(cat "$WORK/home/gate.md")" = "$output" ]
}

@test "M3: a painter run with good lines that exits non-zero fails, naming the exit status" {
  echo 124 > "$FAKES/painter-cpu.status"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '- FAIL headless tiny-skia painter (EXACT_PAINTER=cpu): exited 124; painter: cpu; boot 32.0 ms; 212 nodes; root 960x1080; error none' <<< "$output"
}

@test "M3: the smoke test runs from YouBike and All Taipei, and the saved Surface State is put back" {
  echo '{"district":null,"layer":"YouBike"}' > "$FAKES/test-leaves-state"

  gate_report

  [ "$status" -eq 0 ]
  [ "$(jq -c . "$WORK/state-at-test")" = '{"district":null,"layer":"YouBike"}' ]
  [ "$(jq -c . "$FAKES/state.json")" = '{"district":"中正區","layer":"Parking"}' ]
  grep -Fqx -- '- PASS Surface State restored after the smoke test' <<< "$output"
}

@test "M3: a smoke test that fails partway still has the Surface State put back" {
  echo '{"district":"大安區","layer":"AirBox"}' > "$FAKES/test-leaves-state"
  echo 1 > "$FAKES/bun-test.status"

  gate_report

  [ "$(jq -c . "$FAKES/state.json")" = '{"district":"中正區","layer":"Parking"}' ]
  grep -Fqx -- '- PASS Surface State restored after the smoke test' <<< "$output"
}

@test "M3: with the Writer unreachable, the smoke test fails without running" {
  touch "$FAKES/writer-down"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '- FAIL bun exact.mjs test linux (smoke test): Writer unreachable on http://127.0.0.1:8787' <<< "$output"
  run grep -q 'exact.mjs test linux' "$WORK/bun-calls"
  [ "$status" -eq 1 ]
}

@test "M3: a vello run that quietly fell back to the CPU fails its gate" {
  printf '%s\n' 'boot 32.0 ms; 212 nodes; root 960x1080; error none' 'painter: cpu' \
    > "$FAKES/painter-gpu.out"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '- FAIL headless vello painter (EXACT_PAINTER=gpu): painter: cpu; boot 32.0 ms; 212 nodes; root 960x1080; error none' <<< "$output"
}

@test "M3: a FAIL line from hud-window-check fails the gate even if it exits 0" {
  printf '%s\n' '- PASS tiny-skia float took effect' '- FAIL vello re-tile took effect' \
    > "$FAKES/hud-window-check.out"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '**Gate: FAIL**' <<< "$output"
}

@test "M3: a run cancelled during the smoke test puts the saved Surface State back" {
  echo '{"district":"大安區","layer":"AirBox"}' > "$FAKES/test-leaves-state"
  echo TERM > "$FAKES/signal-in-test"

  gate_report

  [ "$status" -eq 143 ]
  [ "$(jq -c . "$FAKES/state.json")" = '{"district":"中正區","layer":"Parking"}' ]
}

@test "M3: a run stopped with Ctrl-C during the smoke test puts the saved Surface State back" {
  echo '{"district":"大安區","layer":"AirBox"}' > "$FAKES/test-leaves-state"
  echo INT > "$FAKES/signal-in-test"

  gate_report

  [ "$status" -eq 130 ]
  [ "$(jq -c . "$FAKES/state.json")" = '{"district":"中正區","layer":"Parking"}' ]
}

@test "M3: a run whose SSH session drops during the smoke test puts the saved Surface State back" {
  echo '{"district":"大安區","layer":"AirBox"}' > "$FAKES/test-leaves-state"
  echo HUP > "$FAKES/signal-in-test"

  gate_report

  [ "$status" -eq 129 ]
  [ "$(jq -c . "$FAKES/state.json")" = '{"district":"中正區","layer":"Parking"}' ]
}

@test "M3: a report that can't be saved to ~/gate.md exits 1 and says so" {
  mkdir "$WORK/home/gate.md"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '**Gate: PASS**' <<< "$output"
  grep -Fq -- "could not save the report to $WORK/home/gate.md" <<< "$stderr"
}

# m4_gates: the M4 lines of the report's gate list.
m4_gates() {
  sed -n '/^### Gate checks/,/^### Bring-up/p' <<< "$output" | sed -n '/^#### M4$/,/^#### M3 regression$/p' | grep '^- '
}

@test "M4: the three Console units active pass, first in the gate list" {
  gate_report

  [ "$status" -eq 0 ]
  [ "$(m4_gates | head -n 1)" = '- PASS console, exact-app and workbench-window active: active active active' ]
}

@test "M4: a stopped Console unit fails the gate" {
  echo failed > "$FAKES/active/workbench-window"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '- FAIL console, exact-app and workbench-window active: active active failed' <<< "$output"
}

# one_line_each: nothing spills out of the M4 lists' one line per check.
one_line_each() {
  [ -z "$(sed -n '/^#### M4$/,/^#### M3 regression$/p' <<< "$output" | grep -vE '^(- .*|####.*|)$')" ]
}

SPLIT_CHECK="50/50 split, HUD left of the Workbench"

@test "M4: the HUD tiled left of the Workbench passes the split check" {
  gate_report

  [ "$status" -eq 0 ]
  m4_gates | grep -Fqx -- "- PASS $SPLIT_CHECK: HUD 941x1056 at 12,12 on workspace 1; Workbench 941x1056 at 967,12 on workspace 1"
}

# split_fails JQ: with the windows changed by JQ, the split check fails.
split_fails() {
  windows "$1"
  gate_report
  [ "$status" -eq 1 ] && m4_gates | grep -Fq -- "- FAIL $SPLIT_CHECK: "
}

@test "M4: the Workbench left of the HUD fails the split check" {
  split_fails '.[0].at = [12, 12] | .[1].at = [967, 12]'
}

@test "M4: overlapping windows fail the split check" {
  split_fails '.[0].at = [900, 12]'
}

@test "M4: windows on different workspaces fail the split check" {
  split_fails '.[0].workspace.id = 2'
}

@test "M4: a floating window fails the split check" {
  split_fails '.[1].floating = true'
}

@test "M4: a HUD much narrower than the Workbench fails the split check" {
  split_fails '.[1].size = [500, 1056]'
}

@test "M4: a missing window fails the split check, which counts what it saw" {
  windows '.[1:]'

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- "- FAIL $SPLIT_CHECK: 1 HUD and 0 Workbench windows"
}

@test "M4: clients that hyprctl can't list fail the split check" {
  echo 'Unknown request' > "$FAKES/clients.json"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- "- FAIL $SPLIT_CHECK: unreadable hyprctl -j clients"

  : > "$FAKES/clients.json"
  gate_report
  m4_gates | grep -Fqx -- "- FAIL $SPLIT_CHECK: unreadable hyprctl -j clients"
}

# calls_until PATTERN: the calls logged up to the first that matches PATTERN.
calls_until() {
  sed "/$1/q" "$WORK/calls" | sed "s|$WORK/home|~|"
}

@test "M4: the baseline screenshot waits for the confirmed filter and 6 s" {
  gate_report

  [ "$status" -eq 0 ]
  m4_gates | grep -Fqx -- '- PASS Console on tokyo-night, YouBike / All Taipei: ~/m4-stage/screenshots/console-baseline-tokyo-night.png'
  [ "$(calls_until '^grim')" = 'filter {"district":null,"layer":"YouBike"}
verdict confirmed
sleep 6
grim ~/m4-stage/screenshots/console-baseline-tokyo-night.png: YouBike null tokyo-night on wayland-1' ]
}

@test "M4: a Console already at the baseline is pictured with no commit and no wait" {
  echo '{"district":null,"layer":"YouBike"}' > "$FAKES/state.json"

  gate_report

  [ "$(calls_until '^grim' | wc -l)" -eq 1 ]
}

@test "M4: another theme is switched to tokyo-night before the baseline screenshot" {
  echo '{"district":null,"layer":"YouBike"}' > "$FAKES/state.json"
  echo '{"name": "nord", "is_fallback": false}' > "$FAKES/curl.out"

  gate_report

  [ "$(calls_until '^grim')" = 'theme tokyo-night (wait=1)
verdict confirmed
sleep 6
grim ~/m4-stage/screenshots/console-baseline-tokyo-night.png: YouBike null tokyo-night on wayland-1' ]
}

@test "M4: a failed theme or Surface State request fails the baseline and changes nothing" {
  local step="Console on tokyo-night, YouBike / All Taipei"
  echo '{"district":null,"layer":"YouBike"}' > "$FAKES/state.json"
  echo 1 > "$FAKES/fail-theme"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- "- FAIL $step: GET /theme failed"
  ! grep -q 'console-baseline-tokyo-night.png' "$WORK/calls" || return 1

  # The first GET /kpi saves the owner's Surface State.
  : > "$WORK/calls"
  echo 2 > "$FAKES/fail-kpi"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- "- FAIL $step: Writer unreachable on http://127.0.0.1:8787"
  ! grep -q 'console-baseline-tokyo-night.png' "$WORK/calls" || return 1
  [ "$(grep -m 1 -E '^(filter|theme)' "$WORK/calls")" = 'filter {"district":"中正區","layer":"YouBike"}' ]
}

@test "M4: a theme request that fails after its body is no other theme" {
  echo '{"name": "gruvbox", "is_fallback": false}' > "$FAKES/curl.out"
  echo 18 > "$FAKES/curl.status"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- "- FAIL Console on tokyo-night, YouBike / All Taipei: GET /theme failed"
}

@test "M4: a missing baseline verdict fails the gate with no screenshot" {
  echo missing > "$FAKES/verdicts"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- '- FAIL Console on tokyo-night, YouBike / All Taipei: Commit Verdict for s_1 is missing'
  [ ! -e "$WORK/home/m4-stage/screenshots/console-baseline-tokyo-night.png" ]
}

@test "M4: a superseded commit is judged by the commit that replaced it" {
  echo superseded > "$FAKES/verdicts"

  gate_report

  [ "$status" -eq 0 ]
  [ "$(calls_until '^sleep')" = 'filter {"district":null,"layer":"YouBike"}
verdict superseded
verdict confirmed
sleep 6' ]
}

@test "M4: a grim that fails fails the gate" {
  echo 1 > "$FAKES/grim.status"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- '- FAIL Console on tokyo-night, YouBike / All Taipei: grim failed: compositor refused'
  # Not even the part it wrote.
  [ -z "$(ls "$WORK/home/m4-stage/screenshots")" ]
  one_line_each
}

@test "M4: the filter and the theme switch are each confirmed, settled and pictured, then put back" {
  gate_report

  [ "$status" -eq 0 ]
  m4_gates | grep -Fqx -- '- PASS live filter to 中正區 / YouBike: ~/m4-stage/screenshots/console-filtered-district.png'
  m4_gates | grep -Fqx -- '- PASS filter back to All Taipei'
  m4_gates | grep -Fqx -- '- PASS live theme switch to catppuccin-latte: ~/m4-stage/screenshots/console-theme-switched.png'
  m4_gates | grep -Fqx -- '- PASS theme back to tokyo-night'
  [ "$(calls_until '^theme tokyo-night' | sed '1,/^grim/d')" = 'filter {"district":"中正區","layer":"YouBike"}
verdict confirmed
sleep 6
grim ~/m4-stage/screenshots/console-filtered-district.png: YouBike 中正區 tokyo-night on wayland-1
filter {"district":null,"layer":"YouBike"}
verdict confirmed
sleep 6
theme catppuccin-latte (wait=1)
verdict confirmed
sleep 6
grim ~/m4-stage/screenshots/console-theme-switched.png: YouBike null catppuccin-latte on wayland-1
theme tokyo-night (wait=1)' ]
  [ "$(sed '1,/^theme tokyo-night/d' "$WORK/calls" | head -n 2)" = 'verdict confirmed
sleep 6' ]
}

@test "M4: a theme switch the Writer never hears of fails its gate, with no screenshot" {
  touch "$FAKES/hook-broken"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -q -- '^- FAIL live theme switch to catppuccin-latte: the Writer holds '
  [ ! -e "$WORK/home/m4-stage/screenshots/console-theme-switched.png" ]
  [ "$(cat "$WORK/home/.local/state/omarchy/current/theme.name")" = tokyo-night ]
}

@test "M4: a theme the Writer can't load, so serves its fallback for, fails its gate" {
  cat > "$WORK/bin/omarchy-theme-set" <<FAKE
#!/usr/bin/env bash
echo '{"name": "tokyo-night", "is_fallback": true}' > "$FAKES/curl.out"
echo >> "$FAKES/theme-reloads"
echo >> "$FAKES/commits"
FAKE

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- '- FAIL live theme switch to catppuccin-latte: GET /theme does not answer catppuccin-latte'
  # The fallback is named tokyo-night too, so its name alone proves nothing.
  m4_gates | grep -Fqx -- '- FAIL theme back to tokyo-night: GET /theme does not answer tokyo-night'
}

@test "M4: a theme engine that fails fails its gate with its last line" {
  echo 3 > "$FAKES/theme-set.status"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- '- FAIL live theme switch to catppuccin-latte: omarchy-theme-set catppuccin-latte exited 3: theme engine broke'
}

@test "M4: a late filter verdict fails its gate and the later steps still run" {
  printf '%s\n' confirmed late > "$FAKES/verdicts"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- '- FAIL live filter to 中正區 / YouBike: Commit Verdict for s_2 is late'
  [ ! -e "$WORK/home/m4-stage/screenshots/console-filtered-district.png" ]
  m4_gates | grep -Fqx -- '- PASS theme back to tokyo-night'
}

HUD_FAILED="the Console's HUD stopped: exact-app is failed"

@test "M4: a HUD that crashes at the theme switch fails that step, with no screenshot" {
  echo '^theme catppuccin-latte' > "$FAKES/hud-stopped-at"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -q -- '^- PASS filter back to All Taipei'
  m4_gates | grep -Fqx -- "- FAIL live theme switch to catppuccin-latte: $HUD_FAILED"
  m4_gates | grep -Fqx -- '- FAIL ~/m4-stage has the 5 screenshots, e2e-summary.json and scripted-window.json: missing or empty: screenshots/console-theme-switched.png'
}

@test "M4: a HUD that crashes while the filter goes back fails that step" {
  echo '{"district":null,"layer":"YouBike"}' > "$FAKES/state.json" # so the first such filter is this step's
  echo '^filter {"district":null' > "$FAKES/hud-stopped-at"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -q -- '^- PASS live filter to '
  m4_gates | grep -Fqx -- "- FAIL filter back to All Taipei: $HUD_FAILED"
}

@test "M4: a HUD that crashes while the theme goes back fails that step" {
  echo '^theme tokyo-night' > "$FAKES/hud-stopped-at"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -q -- '^- PASS live theme switch to catppuccin-latte'
  m4_gates | grep -Fqx -- "- FAIL theme back to tokyo-night: $HUD_FAILED"
}

@test "M4: a HUD that still runs but lost its window fails the step it lost it in" {
  echo '^filter .*中正區' > "$FAKES/hud-windowless-at"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -q -- '^- PASS Console on tokyo-night'
  m4_gates | grep -Fqx -- "- FAIL live filter to 中正區 / YouBike: the Console's HUD has no window"
  [ ! -e "$WORK/home/m4-stage/screenshots/console-filtered-district.png" ]
}

@test "M4: a HUD that crashed and was started again within a step fails that step" {
  echo '^theme catppuccin-latte' > "$FAKES/hud-restarted-at"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -q -- '^- PASS filter back to All Taipei'
  local why="the Console's HUD was restarted: exact-app's PID was 4242, now 4343"
  m4_gates | grep -Fqx -- "- FAIL live theme switch to catppuccin-latte: $why"
  # The later steps fail too: it is not the HUD the run began with.
  m4_gates | grep -Fqx -- "- FAIL theme back to tokyo-night: $why"
  m4_gates | grep -Fqx -- "- FAIL Console's HUD up through the end-to-end test: $why"
  [ ! -e "$WORK/home/m4-stage/screenshots/console-theme-switched.png" ]
}

@test "M4: a HUD lost in a step that fails anyway is named in that step's line" {
  printf '%s\n' confirmed late > "$FAKES/verdicts"
  echo '^filter .*中正區' > "$FAKES/hud-stopped-at"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- "- FAIL live filter to 中正區 / YouBike: Commit Verdict for s_2 is late; $HUD_FAILED"
}

@test "M4: a HUD that crashes while it is pictured leaves no screenshot" {
  echo '^grim' > "$FAKES/hud-stopped-at"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- "- FAIL Console on tokyo-night, YouBike / All Taipei: $HUD_FAILED"
  [ -z "$(ls "$WORK/home/m4-stage/screenshots")" ]
}

@test "M4: a HUD with no window until after the settle is not pictured" {
  echo '^sleep 6' > "$FAKES/hud-windowless-while"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- "- FAIL live theme switch to catppuccin-latte: the Console's HUD has no window"
  [ -z "$(ls "$WORK/home/m4-stage/screenshots")" ]
}

@test "M4: a HUD whose PID was unknown at the start is not called restarted" {
  echo once > "$FAKES/no-user-bus"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- "- FAIL Console on tokyo-night, YouBike / All Taipei: can't tell if the Console's HUD stopped: its PID at the start was not read: Failed to connect to bus"
}

@test "M4: a HUD that can't be asked about fails the steps, with no screenshots" {
  touch "$FAKES/no-user-bus"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- "- FAIL Console on tokyo-night, YouBike / All Taipei: can't tell if the Console's HUD runs: Failed to connect to bus"
  [ -z "$(ls "$WORK/home/m4-stage/screenshots")" ]
}

@test "M4: windows that hyprctl can't list fail the steps, with no screenshots" {
  local step="- FAIL Console on tokyo-night, YouBike / All Taipei: can't tell if the Console's HUD has its window"
  echo 'Unknown request' > "$FAKES/clients.json"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- "$step: unreadable hyprctl -j clients"
  [ -z "$(ls "$WORK/home/m4-stage/screenshots")" ]

  printf '#!/usr/bin/env bash\nexit 4\n' > "$WORK/bin/hyprctl"
  gate_report
  m4_gates | grep -Fqx -- "$step: hyprctl exited 4"
}

@test "M4: scripted-window.json holds the scripted checks' times and the other theme" {
  local before after window
  before="$(date -u +%Y-%m-%dT%H:%M:%S.%N)"
  gate_report
  after="$(date -u +%Y-%m-%dT%H:%M:%S.%N)"

  window="$WORK/home/m4-stage/scripted-window.json"
  jq -e --arg before "${before:0:23}Z" --arg after "${after:0:23}Z" \
    '$before <= .started_at and .started_at <= .ended_at and .ended_at <= $after
     and (.ended_at | test("[.][0-9]{3}Z$"))
     and .alt_theme == "catppuccin-latte" and length == 3' "$window"
}

@test "M4: the owner's Surface State is put back after the scripted checks" {
  echo 1 > "$FAKES/bun-test.status" # M3's smoke test puts its own back

  gate_report

  m4_gates | grep -Fqx -- '- PASS Surface State restored after the M4 checks'
  [ "$(jq -c . "$FAKES/state.json")" = '{"district":"中正區","layer":"Parking"}' ]
}

@test "M4: with the Writer unreachable, the steps fail without a theme switch" {
  touch "$FAKES/writer-down"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- '- FAIL live filter and theme switch: Writer unreachable on http://127.0.0.1:8787'
  run grep -q '^theme' "$WORK/calls"
  [ "$status" -eq 1 ]
}

@test "M4: the end-to-end test runs from All Taipei into the staging folder, and its lines join the lists" {
  gate_report

  [ "$status" -eq 0 ]
  local repo
  repo="$(cd "$BATS_TEST_DIRNAME/../.." && pwd)"
  grep -Fqx -- "e2e in $repo/analytics: --exact-dir $WORK/home/exact --out-dir $WORK/home/m4-stage" "$WORK/calls"
  [ "$(sed -n '/^e2e/,$p' "$WORK/calls" | grep -m 1 '^filter')" = 'filter {"district":"中正區","layer":"Parking"}' ]
  m4_gates | grep -Fqx -- '- PASS end-to-end tap district-中正區: HUD and surface_state.json show it'
  sed -n '/^### Bring-up/,/^#### M3 regression/p' <<< "$output" |
    grep -Fqx -- '- RECORD end-to-end acknowledging sessions: s_abc'
}

@test "M4: a failing end-to-end test fails the gate" {
  echo '- FAIL end-to-end tap layer-Parking: Commit Verdict for s_9 is missing' > "$FAKES/e2e.out"
  echo 1 > "$FAKES/e2e.status"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- '- FAIL end-to-end tap layer-Parking: Commit Verdict for s_9 is missing'
}

@test "M4: an end-to-end test that crashes before any check fails the gate" {
  echo "ModuleNotFoundError: No module named 'httpx'" > "$FAKES/e2e.out"
  echo 1 > "$FAKES/e2e.status"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- '- FAIL End-to-end driver test: python -m analytics.e2e exited 1'
}

@test "M4: a Console's HUD that crashes or loses its window during the end-to-end test fails the gate" {
  echo '^e2e ' > "$FAKES/hud-stopped-at"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -q -- '^- PASS theme back to tokyo-night'
  m4_gates | grep -q -- '^- PASS end-to-end tap'
  m4_gates | grep -Fqx -- "- FAIL Console's HUD up through the end-to-end test: $HUD_FAILED"

  rm -f "$FAKES/hud-stopped-at"
  : > "$WORK/calls"
  echo '^e2e ' > "$FAKES/hud-windowless-at"
  gate_report
  m4_gates | grep -Fqx -- "- FAIL Console's HUD up through the end-to-end test: the Console's HUD has no window"
}

@test "M4: a HUD that crashes when the Surface State is put back fails the gate" {
  echo '^filter .*Parking' > "$FAKES/hud-stopped-at"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- "- FAIL Console's HUD up through the end-to-end test: $HUD_FAILED"
  # The HUD hears of it at its next 5 s poll, so the check waits.
  [ "$(sed '1,/^filter .*Parking/d' "$WORK/calls" | head -n 1)" = 'sleep 6' ]
}

@test "M4: the Console's HUD still up after the end-to-end test is a line of its own" {
  gate_report

  [ "$status" -eq 0 ]
  m4_gates | grep -Fqx -- "- PASS Console's HUD up through the end-to-end test: still PID 4242, with its window"
}

@test "M4: a full staging folder passes, and gets the report too" {
  gate_report

  [ "$status" -eq 0 ]
  m4_gates | grep -Fqx -- '- PASS ~/m4-stage has the 5 screenshots, e2e-summary.json and scripted-window.json'
  [ "$(cat "$WORK/home/m4-stage/gate.md")" = "$output" ]
}

@test "M4: a last run's staged files don't stand in for this run's" {
  mkdir -p "$WORK/home/m4-stage/screenshots"
  echo old > "$WORK/home/m4-stage/screenshots/console-theme-switched.png"
  echo old > "$WORK/home/m4-stage/e2e-summary.json"
  echo late > "$FAKES/verdicts"
  touch "$FAKES/hook-broken"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- '- FAIL ~/m4-stage has the 5 screenshots, e2e-summary.json and scripted-window.json: missing or empty: screenshots/console-baseline-tokyo-night.png screenshots/console-theme-switched.png'
}

@test "M4: a last run's file that can't be deleted fails the gate" {
  mkdir -p "$WORK/home/m4-stage/e2e-summary.json/in-the-way"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -q -- "^- FAIL last run's files cleared from ~/m4-stage: rm: .*e2e-summary.json"
}

@test "M4: a report that can't be staged exits 1 and says so" {
  mkdir -p "$WORK/home/m4-stage"
  # cp can't write over a folder that appears after the staging folder is cleared.
  sed -i "s|^echo hud-window-check.*|&\nmkdir $WORK/home/m4-stage/gate.md|" "$WORK/bin/hud-window-check"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fq -- "could not save the report to $WORK/home/m4-stage/gate.md" <<< "$stderr"
}

RESTORE_CHECK="Console restored after the M3 regression"

@test "M4: the Console's HUD is restarted last, after hud-window-check stopped it" {
  gate_report

  [ "$status" -eq 0 ]
  [ "$(m4_gates | tail -n 1)" = "- PASS $RESTORE_CHECK: HUD 941x1056 at 12,12 on workspace 1; Workbench 941x1056 at 967,12 on workspace 1" ]
  # M4's steps, then M3's checks, then M2's, then the restart.
  [ "$(grep -E '^(grim|e2e|bun|hud-window-check|vulkaninfo|fc-list|systemctl)' "$WORK/calls" | cut -d ' ' -f 1 | uniq)" = 'grim
e2e
bun
hud-window-check
vulkaninfo
fc-list
systemctl' ]
}

@test "M4: a HUD that won't restart fails the gate" {
  touch "$FAKES/hud-broken"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- "- FAIL $RESTORE_CHECK: exact-app did not restart: Job for exact-app.service failed."
  one_line_each
}

@test "M4: a HUD window that never comes back fails the gate after 60 s" {
  # The restart works, but no window maps.
  sed -i 's/^    rm -f .*hud-stopped.*/    : ;;/' "$WORK/bin/systemctl"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- "- FAIL $RESTORE_CHECK: 0 HUD and 1 Workbench windows"
  local waited
  waited="$(sed '1,/^systemctl restart/d' "$WORK/calls" | grep -c '^sleep 1$')"
  [ "$waited" -ge 55 ] && [ "$waited" -le 60 ]
}

@test "M4: a restarted HUD that dies before its window maps is started again at the end" {
  sed -i 's/^    rm -f .*hud-stopped.*/    [ "$verb" = restart ] || &/' "$WORK/bin/systemctl"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- "- FAIL $RESTORE_CHECK: 0 HUD and 1 Workbench windows"
  [ "$(tail -n 1 "$WORK/calls")" = 'systemctl start exact-app' ]
  [ ! -e "$FAKES/hud-stopped" ]
}

# cancelled_in FAKE SIGNAL STATUS: a run sent SIGNAL from inside FAKE exits
# with STATUS and leaves tokyo-night, the owner's Surface State and the HUD.
cancelled_in() {
  echo "$2" > "$FAKES/signal-in-$1"
  gate_report
  [ "$status" -eq "$3" ]
  [ "$(cat "$WORK/home/.local/state/omarchy/current/theme.name")" = tokyo-night ]
  [ "$(jq -c . "$FAKES/state.json")" = '{"district":"中正區","layer":"Parking"}' ]
  [ ! -e "$FAKES/hud-stopped" ]
}

@test "M4: a run stopped with Ctrl-C during the theme switch puts the theme and Surface State back" {
  cancelled_in theme INT 130
  grep -qx 'theme catppuccin-latte (wait=1)' "$WORK/calls"
}

@test "M4: a run whose SSH session drops during the theme switch puts the theme and Surface State back" {
  cancelled_in theme HUP 129
}

@test "M4: a run cancelled during the end-to-end test puts the Surface State back" {
  cancelled_in e2e TERM 143
}

@test "M4: a run cancelled during hud-window-check starts the Console's HUD again" {
  cancelled_in hud TERM 143
  [ "$(tail -n 1 "$WORK/calls")" = 'systemctl start exact-app' ]
}

@test "M4: a cancelled run says what it could not put back" {
  # The Writer and the theme engine die as the run is cancelled.
  sed -i "s|^signal-run theme|touch $FAKES/writer-down; echo 1 > $FAKES/theme-set.status; echo 7 > $FAKES/curl.status\n&|" \
    "$WORK/bin/omarchy-theme-set"
  echo TERM > "$FAKES/signal-in-theme"

  gate_report

  [ "$status" -eq 143 ]
  grep -Fqx -- "gate-report: could not put the theme back to tokyo-night" <<< "$stderr"
  grep -Fqx -- 'gate-report: could not put the Surface State back to {"district":"中正區","layer":"Parking"}' <<< "$stderr"
  ! grep -Fq "Console's HUD" <<< "$stderr" || return 1
}

@test "M4: a cancelled run says when the Console's HUD did not come back" {
  touch "$FAKES/hud-broken"
  echo TERM > "$FAKES/signal-in-hud"

  gate_report

  [ "$status" -eq 143 ]
  grep -Fqx -- "gate-report: could not start the Console's HUD (exact-app)" <<< "$stderr"
  ! grep -Eq 'theme back|Surface State back' <<< "$stderr" || return 1
}

@test "M4: a finished run switches the theme and starts the HUD no more than its checks do" {
  gate_report

  [ "$(grep -c '^theme' "$WORK/calls")" -eq 2 ]
  [ "$(grep -c '^systemctl' "$WORK/calls")" -eq 1 ]
}

@test "M4: a failed switch back to tokyo-night is tried once more as the run ends" {
  cat > "$WORK/bin/omarchy-theme-set.once" <<FAKE
#!/usr/bin/env bash
[ "\$1 \$(cat "$WORK/home/.local/state/omarchy/current/theme.name")" != "tokyo-night catppuccin-latte" ] ||
  [ -e "$FAKES/tried" ] || { touch "$FAKES/tried"; echo 'engine busy'; exit 1; }
exec "$WORK/bin/omarchy-theme-set.real" "\$@"
FAKE
  mv "$WORK/bin/omarchy-theme-set" "$WORK/bin/omarchy-theme-set.real"
  mv "$WORK/bin/omarchy-theme-set.once" "$WORK/bin/omarchy-theme-set"
  chmod +x "$WORK/bin/omarchy-theme-set"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- '- FAIL theme back to tokyo-night: omarchy-theme-set tokyo-night exited 1: engine busy'
  [ "$(cat "$WORK/home/.local/state/omarchy/current/theme.name")" = tokyo-night ]
}

# m4_records: the M4 lines of the report's record list.
m4_records() {
  sed -n '/^### Bring-up/,/^#### M3 regression$/p' <<< "$output" | grep '^- '
}

@test "M4: the theme-set hook and the Workbench's hash seed are recorded" {
  gate_report

  [ "$status" -eq 0 ]
  m4_records | grep -Fqx -- '- PASS theme-set hook executable: ~/.config/omarchy/hooks/theme-set'
  m4_records | grep -Fqx -- '- PASS workbench.service sets PYTHONHASHSEED=0'
}

@test "M4: a hook that can't run and a random hash seed are recorded, not gated" {
  chmod -x "$WORK/home/.config/omarchy/hooks/theme-set"
  echo 'PYTHONHASHSEED=01 OTHER=1' > "$FAKES/workbench-env"

  gate_report

  [ "$status" -eq 0 ]
  m4_records | grep -Fqx -- '- FAIL theme-set hook executable: ~/.config/omarchy/hooks/theme-set'
  m4_records | grep -Fqx -- '- FAIL workbench.service sets PYTHONHASHSEED=0: PYTHONHASHSEED=01 OTHER=1'
}

@test "M4: a Surface State whose restore fails once is still put back in the end" {
  echo '{"district":"中正區","layer":"Parking"}' > "$FAKES/refuse-once"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -Fqx -- '- FAIL Surface State restored after the M4 checks: {"district":"中正區","layer":"Parking"} not put back'
  [ "$(jq -c . "$FAKES/state.json")" = '{"district":"中正區","layer":"Parking"}' ]
}

@test "M4: a HUD tap that supersedes a step's filter fails the step, with no screenshot" {
  printf '%s\n' confirmed superseded > "$FAKES/verdicts"
  echo '{"district":"大安區","layer":"AirBox"}' > "$FAKES/tapped"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -q -- '^- FAIL live filter to 中正區 / YouBike: the Writer holds {"district":"大安區","layer":"AirBox",'
  [ ! -e "$WORK/home/m4-stage/screenshots/console-filtered-district.png" ]
}

@test "M4: a staging folder that can't be made fails the gate and says why" {
  echo in-the-way > "$WORK/home/m4-stage"

  gate_report

  [ "$status" -eq 1 ]
  m4_gates | grep -q -- "^- FAIL last run's files cleared from ~/m4-stage: mkdir: ."
}

# first_run_in_e2e: starts a run in the background and returns once it is inside
# the end-to-end test, where it stays until $FAKES/held-e2e is gone. FIRST_RUN
# is its process group, as in an SSH session of its own.
first_run_in_e2e() {
  local deadline=$(( SECONDS + 30 ))
  touch "$FAKES/hold-e2e"
  set -m
  gate_run > "$WORK/first-run.log" 2>&1 3>&- &
  FIRST_RUN=$!
  set +m
  until [ -e "$FAKES/held-e2e" ]; do
    [ "$SECONDS" -lt "$deadline" ] || { echo "the first run is not in the end-to-end test after 30 s"; return 1; }
    /usr/bin/sleep 0.05
  done
}

# what_a_run_changes: the calls to the fakes, the Surface State and every file
# in the home folder, the theme, ~/m4-stage and ~/gate.md among them.
what_a_run_changes() {
  cat "$WORK/calls" "$FAKES/state.json"
  (cd "$WORK/home" && find . -type f -exec sha256sum {} + | sort -k 2)
}

@test "a second run during another refuses and changes nothing, and the first puts the owner's Surface State back" {
  echo "the last run's report" > "$WORK/home/gate.md"
  first_run_in_e2e
  local before
  before="$(what_a_run_changes)"

  gate_report

  [ "$status" -eq 1 ]
  [ -z "$output" ]
  grep -q '^gate-report: another gate-report.sh is still running, so this one changed nothing' <<< "$stderr"
  [ "$(what_a_run_changes)" = "$before" ]

  rm "$FAKES/held-e2e"
  wait "$FIRST_RUN"
  grep -Fqx '**Gate: PASS**' "$WORK/first-run.log"
  [ "$(jq -c . "$FAKES/state.json")" = '{"district":"中正區","layer":"Parking"}' ]
}

@test "a run killed with SIGKILL lets the next one start, although the check it was in goes on" {
  first_run_in_e2e
  pkill -KILL -P "$FIRST_RUN" # gate-report.sh itself
  local killed=0
  wait "$FIRST_RUN" || killed=$?
  [ "$killed" -eq 137 ]

  gate_report

  [ -e "$FAKES/held-e2e" ] # the killed run's end-to-end test
  [ "$status" -eq 0 ]
}

@test "a run cut off by a dropped SSH session, Ctrl-C or SIGTERM keeps a second one out until it has put everything back" {
  local signal run
  for signal in HUP INT TERM; do
    first_run_in_e2e
    run="$(pgrep -P "$FIRST_RUN")" # gate-report.sh itself
    kill -"$signal" -- "-$FIRST_RUN"

    gate_report

    [ "$status" -eq 1 ]
    grep -q 'another gate-report.sh is still running' <<< "$stderr"

    rm "$FAKES/held-e2e"
    timeout 30 tail --pid="$run" -f /dev/null
    [ "$(jq -c . "$FAKES/state.json")" = '{"district":"中正區","layer":"Parking"}' ]
    [ "$(cat "$FAKES/lock-at-last-filter")" = held ] # still, while putting it back
  done
}

@test "a run whose lock watcher can't start tail keeps a second one out too" {
  cat > "$WORK/bin/tail" <<'FAKE'
#!/usr/bin/env bash
case "$*" in *--pid=*) exit 127 ;; esac
exec /usr/bin/tail "$@"
FAKE
  chmod +x "$WORK/bin/tail"
  first_run_in_e2e

  gate_report

  [ "$status" -eq 1 ]
  grep -q 'another gate-report.sh is still running' <<< "$stderr"
}
