#!/usr/bin/env bats
# gate-report.sh runs every M2 gate and bring-up check on the VM as `arch`
# and prints a pasteable Markdown report (#48, decided in #39). Every system
# command it reads is a fake here, and so is the Python gate helper.

bats_require_minimum_version 1.5.0

setup() {
  WORK="$(mktemp -d)"
  FAKES="$WORK/fakes"
  mkdir -p "$WORK/bin" "$FAKES/active" "$WORK/home/.local/state/omarchy/current"

  # A fake that prints $FAKES/<name>.out and exits with $FAKES/<name>.status.
  local name
  for name in vulkaninfo hyprctl ss journalctl df fc-list curl gate-python; do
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
  chmod +x "$WORK/bin/"*

  healthy_vm
}

teardown() {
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
Monitor HEADLESS-0 (ID 0):
	1920x1080@60.00000 at 0x0
OUT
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
  echo '/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc: Noto Sans CJK TC:style=Regular' \
    > "$FAKES/fc-list.out"
  printf '%s\n' 'installing packages' 'OMARCHY-LITE READY 5aa6bf4' > "$WORK/setup.log"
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
    OMARCHY_GATE_PYTHON="$WORK/bin/gate-python" OMARCHY_SETUP_LOG="$WORK/setup.log" \
    OMARCHY_PULSE_ENV="${OMARCHY_PULSE_ENV:-$WORK/no-pulse.env}" \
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

@test "on a healthy VM, HEADLESS-0, the wayvnc bind and both display units pass" {
  gate_report

  grep -Fqx -- '- PASS HEADLESS-0 in hyprctl monitors: Monitor HEADLESS-0 (ID 0):' <<< "$output"
  grep -Fqx -- '- PASS wayvnc listens on 127.0.0.1:5900 only: 127.0.0.1:5900' <<< "$output"
  grep -Fqx -- '- PASS hyprland-headless and wayvnc active: active active' <<< "$output"
}

@test "with no HEADLESS-0 monitor, that gate fails and the checks after it still run" {
  : > "$FAKES/hyprctl.out"

  gate_report

  [ "$status" -eq 1 ]
  grep -Fqx -- '- FAIL HEADLESS-0 in hyprctl monitors: no HEADLESS-0 monitor; saw none' <<< "$output"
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
  [ "$(sed -n '/^### Gate checks/,/^###/p' <<< "$output" | grep -c '^$')" -eq 2 ]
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

  [ "${lines[0]}" = '## M2 gate report' ]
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

@test "with no HEADLESS-0 monitor, the failure names the monitors there are" {
  printf '%s\n' 'Monitor HEADLESS-1 (ID 0):' '	1920x1080@60.00000 at 0x0' > "$FAKES/hyprctl.out"

  gate_report

  grep -Fqx -- '- FAIL HEADLESS-0 in hyprctl monitors: no HEADLESS-0 monitor; saw HEADLESS-1' <<< "$output"
}

@test "fc-list failing is recorded as no font, not counted as one" {
  echo 'fc-list: command failed' > "$FAKES/fc-list.out"
  echo 1 > "$FAKES/fc-list.status"

  gate_report

  grep -Fqx -- '- FAIL a Traditional Chinese font: fc-list exited 1' <<< "$output"
}

@test "over SSH, with no Hyprland signature set, hyprctl asks the first instance" {
  cat > "$WORK/bin/hyprctl" <<FAKE
#!/usr/bin/env bash
echo "\$*" > "$WORK/hyprctl-args"
cat "$FAKES/hyprctl.out"
FAKE

  gate_report

  [ "$(cat "$WORK/hyprctl-args")" = '-i 0 monitors' ]
}
