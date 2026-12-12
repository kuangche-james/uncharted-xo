#!/usr/bin/env bats
# omarchy-idle-check powers the VM off after 60 minutes with no ESTABLISHED
# connection on port 22 (#46; idle rule from #28 Q6). The timer runs it every minute;
# `ss` and `systemctl` are fakes here.

bats_require_minimum_version 1.5.0

setup() {
  WORK="$(mktemp -d)"
  STAMP="$WORK/run/last-active"
  CALLS="$WORK/calls"
  mkdir -p "$WORK/bin"
  : > "$CALLS"
  # Fake ss: prints $FAKE_SS_OUTPUT, as `ss -Htn state established` would, or
  # fails with no output when FAKE_SS_FAIL is set.
  cat > "$WORK/bin/ss" <<'FAKE'
#!/usr/bin/env bash
printf '%s\n' "ss $*" >> "$FAKE_CALLS"
[ -n "${FAKE_SS_FAIL:-}" ] && exit 1
[ -n "${FAKE_SS_OUTPUT:-}" ] && printf '%s\n' "$FAKE_SS_OUTPUT"
exit 0
FAKE
  cat > "$WORK/bin/systemctl" <<'FAKE'
#!/usr/bin/env bash
printf '%s\n' "systemctl $*" >> "$FAKE_CALLS"
FAKE
  chmod +x "$WORK/bin/ss" "$WORK/bin/systemctl"
}

teardown() {
  rm -rf "$WORK"
}

# A connection from IAP's range to sshd, as `ss -Htn` prints it.
SSH_CONNECTION='0      0      10.128.0.2:22      35.235.241.16:52144'

idle_check() {
  run env -i PATH="$WORK/bin:/usr/bin:/bin" FAKE_CALLS="$CALLS" \
    FAKE_SS_OUTPUT="${FAKE_SS_OUTPUT:-}" FAKE_SS_FAIL="${FAKE_SS_FAIL:-}" OMARCHY_IDLE_STAMP="$STAMP" \
    "$BATS_TEST_DIRNAME/../bin/omarchy-idle-check"
}

last_active() {
  mkdir -p "$(dirname "$STAMP")"
  touch -d "$1" "$STAMP"
}

@test "with no SSH connection for 61 minutes, it powers off" {
  last_active '61 minutes ago'

  idle_check

  [ "$status" -eq 0 ]
  grep -qx 'systemctl poweroff' "$CALLS"
}

@test "with no SSH connection for 59 minutes, it waits" {
  last_active '59 minutes ago'

  idle_check

  [ "$status" -eq 0 ]
  ! grep -q poweroff "$CALLS"
}

@test "with an SSH connection open, it never powers off and counts now as active" {
  last_active '3 hours ago'

  FAKE_SS_OUTPUT="$SSH_CONNECTION" idle_check

  [ "$status" -eq 0 ]
  ! grep -q poweroff "$CALLS"
  [ "$(( $(date +%s) - $(stat -c %Y "$STAMP") ))" -lt 60 ]
}

@test "it asks ss only for ESTABLISHED connections on local port 22" {
  last_active 'now'

  idle_check

  grep -qxF "ss -Htn state established ( sport = :22 )" "$CALLS"
}

@test "right after boot, with no record yet, it starts the 60 minutes from now" {
  idle_check

  [ "$status" -eq 0 ]
  ! grep -q poweroff "$CALLS"
  [ -e "$STAMP" ]
}

@test "when ss fails, it never powers off: no answer is not the same as no connection" {
  last_active '3 hours ago'

  FAKE_SS_FAIL=1 idle_check

  [ "$status" -ne 0 ]
  ! grep -q poweroff "$CALLS"
}

@test "after ss failed, the next empty answer waits a full hour: unknown time counts as active" {
  last_active '3 hours ago'
  FAKE_SS_FAIL=1 idle_check

  idle_check

  [ "$status" -eq 0 ]
  ! grep -q poweroff "$CALLS"
}
