#!/usr/bin/env bats
# gate-report.sh runs every M2 gate and bring-up check on the VM as `arch`
# and prints a pasteable Markdown report (#48, decided in #39). Every system
# command it reads is a fake here, and so is the Python gate helper.

bats_require_minimum_version 1.5.0
load hyprland-helpers

setup() {
  WORK="$(mktemp -d)"
  FAKES="$WORK/fakes"
  mkdir -p "$WORK/bin" "$FAKES/active" "$WORK/home/.local/state/omarchy/current"

  RUNTIME="$WORK/run/user/1000"
  LIVE=live_1700000500_2
  CRASHED=crashed_1700000000_1 # sorted before the live one
  live_hyprland "$LIVE"

  # A fake that prints $FAKES/<name>.out and exits with $FAKES/<name>.status.
  local name
  for name in vulkaninfo ss journalctl fc-list gate-python hud-window-check; do
    cat > "$WORK/bin/$name" <<FAKE
#!/usr/bin/env bash
[ -e "$FAKES/$name.out" ] && cat "$FAKES/$name.out"
exit "\$(cat "$FAKES/$name.status" 2>/dev/null || echo 0)"
FAKE
  done
  # Fake systemctl: `systemctl --user is-active UNIT...` prints each unit's
  # state from $FAKES/active/UNIT (default active) and, like the real one,
  # exits 0 when at least one of them is active.
  cat > "$WORK/bin/systemctl" <<FAKE
#!/usr/bin/env bash
shift 2
status=3
for unit in "\$@"; do
  state="\$(cat "$FAKES/active/\$unit" 2>/dev/null || echo active)"
  echo "\$state"
  [ "\$state" != active ] || status=0
done
exit "\$status"
FAKE
  # Fake hyprctl: only the live instance, named in HYPRLAND_INSTANCE_SIGNATURE,
  # answers: `-j monitors` with $FAKES/hyprctl-j.out, anything else with
  # $FAKES/hyprctl.out.
  cat > "$WORK/bin/hyprctl" <<FAKE
#!/usr/bin/env bash
if [ "\${HYPRLAND_INSTANCE_SIGNATURE:-}" != "$LIVE" ]; then
  echo "Couldn't connect to \$XDG_RUNTIME_DIR/hypr/\${HYPRLAND_INSTANCE_SIGNATURE:-}/.socket.sock. (4)"
  exit 4
fi
case " \$* " in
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
if [ "\$2" = test ]; then
  cat "$FAKES/state.json" > "$WORK/state-at-test"
  [ ! -e "$FAKES/test-leaves-state" ] || cp "$FAKES/test-leaves-state" "$FAKES/state.json"
  # signal-in-test: the run is sent the signal named in the file (TERM,
  # HUP) mid-test. A subshell keeps its parent's command line, so the run
  # is the last ancestor running gate-report.sh before the first one that
  # isn't.
  if [ -e "$FAKES/signal-in-test" ]; then
    pid=\$PPID run=''
    while [ "\$pid" -gt 1 ]; do
      if tr '\\0' ' ' < "/proc/\$pid/cmdline" | grep -q 'gate-report.sh'; then
        run=\$pid
      elif [ -n "\$run" ]; then
        break
      fi
      pid="\$(awk '{ print \$4 }' "/proc/\$pid/stat")"
    done
    kill -"\$(cat "$FAKES/signal-in-test")" "\$run"
  fi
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
  # Fake curl, a Writer with a Surface State: GET /kpi answers {"state":
  # $FAKES/state.json} and POST /filter replaces that file, failing with 7
  # while $FAKES/writer-down exists. Any other URL (GET /theme) prints
  # $FAKES/curl.out and exits with $FAKES/curl.status.
  cat > "$WORK/bin/curl" <<FAKE
#!/usr/bin/env bash
url="\${*: -1}"
case "\$url" in
  */kpi | */filter)
    [ ! -e "$FAKES/writer-down" ] || exit 7
    if [ "\${url##*/}" = filter ]; then
      while [ "\$#" -gt 0 ] && [ "\$1" != -d ]; do shift; done
      echo "\$2" > "$FAKES/state.json"
    else
      echo "{\"state\": \$(cat "$FAKES/state.json"), \"citywide_bikes\": 936}"
    fi ;;
  *)
    [ -e "$FAKES/curl.out" ] && cat "$FAKES/curl.out"
    exit "\$(cat "$FAKES/curl.status" 2>/dev/null || echo 0)" ;;
esac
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

# writer_logged TIME ORIGINS: the Writer's journal ends with that capture line.
writer_logged() {
  printf '%s\n' \
    "2026-12-12 01:00:00,000 INFO HTTP API on 127.0.0.1:8787" \
    "2026-12-12 01:00:01,000 INFO Pulse Snapshot $1: $2" \
    > "$FAKES/journalctl.out"
}

gate_report() {
  run --separate-stderr env -i PATH="$WORK/bin:/usr/bin:/bin" HOME="$WORK/home" \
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

  grep -Eq -- "^- PASS $WRITER_CHECK: 3[0-9] s old, origins \{'YouBike': 'live'" <<< "$output"
}

@test "a Writer capture over 2 minutes old fails the gate" {
  writer_logged "$(date -u -d '3 minutes ago' --iso-8601=seconds)" "{'YouBike': 'live'}"

  gate_report

  [ "$status" -eq 1 ]
  grep -Eq -- "^- FAIL $WRITER_CHECK: 18[0-9] s old" <<< "$output"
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
  echo 'catppuccin' > "$WORK/home/.local/state/omarchy/current/theme.name"
  echo '{"name": "tokyo-night", "is_fallback": true}' > "$FAKES/curl.out"
  printf '%s\n' 'Size  Avail' ' 10G     2G' > "$FAKES/df.out"
  : > "$FAKES/fc-list.out"
  printf '%s\n' 'OMARCHY-LITE READY 1111111' 'OMARCHY-LITE FAILED packages' > "$WORK/setup.log"

  gate_report

  [ "$status" -eq 0 ]
  grep -Fqx -- '- FAIL writer, hyprland-headless, wayvnc and workbench active: active active active inactive' <<< "$output"
  grep -Fqx -- '- FAIL theme.name is tokyo-night: catppuccin' <<< "$output"
  grep -Fqx -- '- FAIL GET /theme is not the fallback: the Tokyo Night fallback' <<< "$output"
  grep -Fqx -- '- FAIL root disk about 30 GB: size 10G, free 2G' <<< "$output"
  grep -Fqx -- '- FAIL a Traditional Chinese font: no font for zh-tw' <<< "$output"
  grep -Fqx -- '- FAIL last setup line is READY: OMARCHY-LITE FAILED packages' <<< "$output"
}

@test "an unreachable Writer API and a missing setup log are recorded as failures" {
  echo 7 > "$FAKES/curl.status"
  : > "$FAKES/curl.out"
  rm "$WORK/setup.log"

  gate_report

  [ "$status" -eq 0 ]
  grep -Fqx -- '- FAIL GET /theme is not the fallback: no answer from 127.0.0.1:8787' <<< "$output"
  grep -Fqx -- '- FAIL last setup line is READY: no OMARCHY-LITE line in the setup log' <<< "$output"
}

@test "the report opens with the commit it ran at and the gate result" {
  gate_report

  [ "${lines[0]}" = '## M3 gate report' ]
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

@test "M3: the report asks the owner to judge crispness in noVNC" {
  gate_report

  grep -Fqx -- '- OWNER crisp in noVNC (tick in the bring-up issue)' <<< "$output"
}

@test "M3: each list has the M3 lines first, then M2's under an M2 regression heading" {
  gate_report

  local gates records
  gates="$(sed -n '/^### Gate checks/,/^### Bring-up/p' <<< "$output" | grep -E '^(#### |- )')"
  records="$(sed -n '/^### Bring-up/,/^### Owner checks/p' <<< "$output" | grep -E '^(#### |- )')"
  [ "$(head -n 2 <<< "$gates")" = $'#### M3\n- PASS monitor scale 1.0: Virtual-1 at 1' ]
  grep -A1 -x '#### M2 regression' <<< "$gates" | grep -Fqx -- '- PASS Lavapipe in vulkaninfo: llvmpipe (LLVM 21.1.6, 256 bits)'
  [ "$(head -n 1 <<< "$records")" = '#### M3' ]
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
