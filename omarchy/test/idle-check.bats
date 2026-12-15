#!/usr/bin/env bats
# omarchy-idle-check powers the VM off after 60 minutes with no ESTABLISHED
# connection on port 22 (#46; idle rule from #28 Q6). The timer runs it every minute;
# `ss` and `systemctl` are fakes here.

bats_require_minimum_version 1.5.0

setup() {
  WORK="$(mktemp -d)"
  STAMP="$WORK/run/last-active"
  LOCK="$WORK/run/omarchy-setup.lock"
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
  if [ -n "${HOLDER:-}" ]; then kill "$HOLDER" 2>/dev/null || true; fi
  rm -rf "$WORK"
}

# A connection from IAP's range to sshd, as `ss -Htn` prints it.
SSH_CONNECTION='0      0      10.128.0.2:22      35.235.241.16:52144'

idle_check() {
  run env -i PATH="$WORK/bin:/usr/bin:/bin" FAKE_CALLS="$CALLS" \
    FAKE_SS_OUTPUT="${FAKE_SS_OUTPUT:-}" FAKE_SS_FAIL="${FAKE_SS_FAIL:-}" OMARCHY_IDLE_STAMP="$STAMP" \
    OMARCHY_SETUP_LOCK="$LOCK" \
    "$BATS_TEST_DIRNAME/../bin/omarchy-idle-check"
}

# Holds the setup lock as a running setup.sh does: a `flock` command locks an
# fd the shell keeps, then exits (it waits rather than -n, since the loop
# below probes the lock too). In a PID namespace /proc/locks
# hides a lock whose taker has exited, so like the VM's idle unit these tests
# need the initial namespace (CI's runner and the sandbox both are).
hold_setup_lock() {
  mkdir -p "$(dirname "$LOCK")"
  ( exec 8>> "$LOCK"; flock 8; exec sleep 60 ) > /dev/null 2>&1 3>&- &
  HOLDER=$!
  # Wait until the lock is really held before checking.
  local tries=0
  while flock -n "$LOCK" true; do
    tries=$(( tries + 1 ))
    [ "$tries" -lt 50 ] || return 1
    sleep 0.1
  done
}

# Ends the holder, as setup.sh's exit does, and checks the lock is free.
release_setup_lock() {
  kill "$HOLDER"
  wait "$HOLDER" 2>/dev/null || true
  HOLDER=
  flock -n "$LOCK" true
}

# A helper, not a bare `! grep`: bash's errexit ignores a negated command, so
# a bare one only fails a test as its last line.
never_powered_off() {
  ! grep -q poweroff "$CALLS"
}

# The stamp says activity was seen within the last minute.
stamp_is_fresh() {
  [ "$(( $(date +%s) - $(stat -c %Y "$STAMP") ))" -lt 60 ]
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
  never_powered_off
}

@test "with an SSH connection open, it never powers off and counts now as active" {
  last_active '3 hours ago'

  FAKE_SS_OUTPUT="$SSH_CONNECTION" idle_check

  [ "$status" -eq 0 ]
  never_powered_off
  stamp_is_fresh
}

@test "it asks ss only for ESTABLISHED connections on local port 22" {
  last_active 'now'

  idle_check

  grep -qxF "ss -Htn state established ( sport = :22 )" "$CALLS"
}

@test "right after boot, with no record yet, it starts the 60 minutes from now" {
  idle_check

  [ "$status" -eq 0 ]
  never_powered_off
  [ -e "$STAMP" ]
}

@test "when ss fails, it never powers off: no answer is not the same as no connection" {
  last_active '3 hours ago'

  FAKE_SS_FAIL=1 idle_check

  [ "$status" -ne 0 ]
  never_powered_off
}

@test "after ss failed, the next empty answer waits a full hour: unknown time counts as active" {
  last_active '3 hours ago'
  FAKE_SS_FAIL=1 idle_check

  idle_check

  [ "$status" -eq 0 ]
  never_powered_off
}

@test "while setup.sh runs, it never powers off and counts now as active" {
  last_active '3 hours ago'
  hold_setup_lock

  idle_check

  [ "$status" -eq 0 ]
  never_powered_off
  stamp_is_fresh
}

@test "after setup.sh ends, the next empty answer waits a full hour: the 60 minutes start at its end" {
  last_active '3 hours ago'
  hold_setup_lock
  idle_check
  release_setup_lock

  idle_check

  [ "$status" -eq 0 ]
  never_powered_off
}

@test "with the setup lock file left behind but free, it powers off after 61 minutes as before" {
  last_active '61 minutes ago'
  hold_setup_lock
  release_setup_lock

  idle_check

  [ "$status" -eq 0 ]
  grep -qx 'systemctl poweroff' "$CALLS"
}

@test "with no setup lock file, it powers off after 61 minutes as before and creates none" {
  last_active '61 minutes ago'

  idle_check

  [ "$status" -eq 0 ]
  grep -qx 'systemctl poweroff' "$CALLS"
  [ ! -e "$LOCK" ]
  # Nothing new in the journal every minute, such as stat's complaint.
  [ "$output" = 'No SSH connection for 61 minutes: powering off.' ]
}
