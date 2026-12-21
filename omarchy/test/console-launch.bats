#!/usr/bin/env bats
# console-launch brings up the Console's two tiles (#131, decided in #122 Q1,
# Q2 and Q9): console.service runs it whenever Hyprland starts, and the owner
# can rerun it by hand. Here systemctl is a fake that records each call;
# FAKE_FAIL=<unit> makes starting that unit fail, as systemctl does when a
# unit's start fails.

bats_require_minimum_version 1.5.0

setup() {
  WORK="$(mktemp -d)"
  CALLS="$WORK/calls"
  mkdir -p "$WORK/bin"
  : > "$CALLS"
  cat > "$WORK/bin/systemctl" <<'FAKE'
#!/usr/bin/env bash
printf '%s\n' "systemctl $*" >> "$FAKE_CALLS"
if [ -n "${FAKE_FAIL:-}" ] && [ "${*: -1}" = "$FAKE_FAIL" ]; then
  echo "Job for $FAKE_FAIL failed because the control process exited with error code." >&2
  exit 1
fi
exit 0
FAKE
  chmod +x "$WORK/bin/systemctl"
}

teardown() {
  rm -rf "$WORK"
}

# console_launch: runs console-launch with a clean environment, stderr apart.
console_launch() {
  run --separate-stderr env -i \
    PATH="$WORK/bin:/usr/bin:/bin" \
    FAKE_CALLS="$CALLS" \
    FAKE_FAIL="${FAKE_FAIL:-}" \
    "$BATS_TEST_DIRNAME/../bin/console-launch"
}

@test "starts the HUD's unit, then the Workbench window's" {
  console_launch
  [ "$status" -eq 0 ]
  [ "$(cat "$CALLS")" = "systemctl --user start exact-app.service
systemctl --user start workbench-window.service" ]
}

@test "a tile that fails to start fails the launch with a line naming it, and the other tile still starts" {
  FAKE_FAIL=exact-app.service console_launch
  [ "$status" -eq 1 ]
  grep -qx 'systemctl --user start workbench-window.service' "$CALLS"
  [ "${stderr_lines[-1]}" = "console-launch: exact-app.service didn't start; journalctl --user -u exact-app.service says why." ]
}

@test "a Workbench window that fails to start fails the launch too" {
  FAKE_FAIL=workbench-window.service console_launch
  [ "$status" -eq 1 ]
  [ "${stderr_lines[-1]}" = "console-launch: workbench-window.service didn't start; journalctl --user -u workbench-window.service says why." ]
}
