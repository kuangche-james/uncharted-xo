#!/usr/bin/env bats
# cleanup.sh: a cancelled script puts back what it changed (#113). Each test
# runs a small script that uses the helper and sends itself a real signal.

bats_require_minimum_version 1.5.0

# script: stdin becomes a script that has the helper loaded and logs to $LOG.
script() {
  LOG="$BATS_TEST_TMPDIR/log"
  export LOG
  {
    printf '#!/usr/bin/env bash\nset -euo pipefail\nsource %q\n' "$BATS_TEST_DIRNAME/../cleanup.sh"
    cat
  } > "$BATS_TEST_TMPDIR/script"
}

@test "INT, TERM and HUP each run the cleanup once and exit with their own status" {
  script <<'SH'
put_back() { echo "put back after $1" >> "$LOG"; }
cleanup_on_exit put_back
kill -s "$1" $$
echo "ran on" >> "$LOG"
SH
  local signal want
  for signal in INT:130 TERM:143 HUP:129; do
    want="${signal#*:}"
    : > "$LOG"
    run bash "$BATS_TEST_TMPDIR/script" "${signal%:*}"
    [ "$status" -eq "$want" ]
    [ "$(cat "$LOG")" = "put back after $want" ]
  done
}

@test "a failed run and a finished one clean up too, and keep their status" {
  script <<'SH'
put_back() { echo "put back after $1" >> "$LOG"; }
cleanup_on_exit put_back
(exit "$1")
SH
  local want
  for want in 0 7; do
    : > "$LOG"
    run bash "$BATS_TEST_TMPDIR/script" "$want"
    [ "$status" -eq "$want" ]
    [ "$(cat "$LOG")" = "put back after $want" ]
  done
}

@test "a cleanup step that fails doesn't stop the next one or change the status" {
  script <<'SH'
put_back() { false; echo "second step" >> "$LOG"; }
cleanup_on_exit put_back
kill -s HUP $$
SH
  run bash "$BATS_TEST_TMPDIR/script"
  [ "$status" -eq 129 ]
  [ "$(cat "$LOG")" = "second step" ]
}

@test "a second signal doesn't cut the cleanup short, for its commands either" {
  script <<'SH'
put_back() { kill -s HUP $$; bash -c 'kill -s INT $$; echo child >> "$LOG"'; echo done >> "$LOG"; }
cleanup_on_exit put_back
kill -s INT $$
SH
  run bash "$BATS_TEST_TMPDIR/script"
  [ "$status" -eq 130 ]
  [ "$(cat "$LOG")" = $'child\ndone' ]
}

# run_unread: runs the script with its output, stderr too, piped to a reader that
# leaves after one line, as `| tee log` does on Ctrl-C. $LEFT exists once the
# reader is gone. Python undoes an ignored PIPE, which a CI runner can hand down
# and bash can't trap.
run_unread() {
  export LEFT="$BATS_TEST_TMPDIR/left"
  rm -f "$LEFT"
  python3 -c 'import os, signal, sys
signal.signal(signal.SIGPIPE, signal.SIG_DFL)
os.execvp("bash", ["bash", sys.argv[1]])' "$BATS_TEST_TMPDIR/script" 2>&1 |
    { read -r _; exec <&-; : > "$LEFT"; }
  return "${PIPESTATUS[0]}"
}

@test "when the reader of its output leaves mid-run, the cleanup runs in full with 141, not 0" {
  script <<'SH'
put_back() { echo "Putting back."; echo "put back after $1" >> "$LOG"; }
cleanup_on_exit put_back
echo "first line"
until [ -e "$LEFT" ]; do sleep 0.05; done
echo "a line nobody reads"
echo "ran on" >> "$LOG"
SH
  run run_unread
  [ "$status" -eq 141 ]
  [ "$(cat "$LOG")" = "put back after 141" ]
}

@test "when Ctrl-C stops the reader of its output too, the cleanup runs in full" {
  script <<'SH'
put_back() { echo "Putting back."; echo "put back after $1" >> "$LOG"; }
cleanup_on_exit put_back
echo "first line"
until [ -e "$LEFT" ]; do sleep 0.05; done
kill -s INT $$
echo "ran on" >> "$LOG"
SH
  run run_unread
  [ "$status" -eq 130 ]
  [ "$(cat "$LOG")" = "put back after 130" ]
}
