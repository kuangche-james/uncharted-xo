#!/usr/bin/env bats
# Each @test runs in a subshell of its own, so a test's `export FAKE_…` is meant to stay local.
# shellcheck disable=SC2030,SC2031
# check.sh's own logic (#87 Q2): which Exact it checks out, and how it starts,
# waits for and stops the Writer. Every tool it calls is a fake on PATH, so
# nothing here builds or touches the network; the real run is check.sh itself.

bats_require_minimum_version 1.5.0

CHECK="$BATS_TEST_DIRNAME/../scripts/check.sh"
PIN="$BATS_TEST_DIRNAME/../exact.pin"

setup() {
  WORK="$(mktemp -d)"
  export FAKE_CALLS="$WORK/calls" FAKE_STATE="$WORK/state"
  export HOME="$WORK/home" EXACT_DIR="$WORK/exact" TMPDIR="$WORK/tmp"
  export WRITER_TIMEOUT=3
  mkdir -p "$WORK/bin" "$FAKE_STATE" "$HOME" "$TMPDIR"
  : > "$FAKE_CALLS"
  # pacman, rustup, cargo: log the call and pass.
  local tool
  for tool in pacman rustup cargo; do
    cat > "$WORK/bin/$tool" <<'FAKE'
#!/usr/bin/env bash
printf '%s\n' "$(basename "$0") $*" >> "$FAKE_CALLS"
FAKE
  done
  # git: `fetch … origin <sha>` remembers the SHA, and `rev-parse HEAD` gives it
  # back unless FAKE_HEAD says the checkout ended up somewhere else.
  cat > "$WORK/bin/git" <<'FAKE'
#!/usr/bin/env bash
printf '%s\n' "git $*" >> "$FAKE_CALLS"
args=("$@")
[[ ${args[0]} == -C ]] && args=("${args[@]:2}")
case "${args[0]}" in
  fetch) printf '%s\n' "${args[-1]}" > "$FAKE_STATE/fetched" ;;
  rev-parse)
    if [[ -n ${FAKE_HEAD:-} ]]; then printf '%s\n' "$FAKE_HEAD"
    elif [[ -f $FAKE_STATE/checked-out ]]; then cat "$FAKE_STATE/checked-out"
    else exit 128; fi ;;
  checkout) cp "$FAKE_STATE/fetched" "$FAKE_STATE/checked-out" ;;
  status)
    [[ -z ${FAKE_STATUS_FAILS:-} ]] || { echo 'fatal: index file corrupt' >&2; exit 128; }
    [[ -n ${FAKE_DIRTY:-} ]] && printf ' M %s\n' "$FAKE_DIRTY" ;;
  init) mkdir -p .git ;;
esac
exit 0
FAKE
  # bun: `test linux` exits FAKE_TEST_STATUS (0 by default); every other verb passes.
  # It notes the EXACT it was given.
  cat > "$WORK/bin/bun" <<'FAKE'
#!/usr/bin/env bash
printf '%s\n' "bun $*" >> "$FAKE_CALLS"
printf '%s\n' "${EXACT:-}" > "$FAKE_STATE/exact-env"
[[ "$*" == *"test linux"* ]] && exit "${FAKE_TEST_STATUS:-0}"
exit 0
FAKE
  # uv: `run … --serve` is the Writer. It logs a line, notes its pid and stays up
  # until killed, answering /kpi (see curl) unless FAKE_WRITER_DEAF is set.
  cat > "$WORK/bin/uv" <<'FAKE'
#!/usr/bin/env bash
printf '%s\n' "uv $*" >> "$FAKE_CALLS"
if [[ "$*" == *--serve* ]]; then
  echo "writer: fake Writer starting"
  echo $$ > "$FAKE_STATE/writer.pid"
  [[ -z ${FAKE_WRITER_DEAF:-} ]] && touch "$FAKE_STATE/writer.up"
  exec sleep 300
fi
exit 0
FAKE
  # curl: /kpi answers while the fake Writer is up (or FAKE_PORT_TAKEN is set),
  # with a captured Pulse Snapshot unless FAKE_WRITER_EMPTY is set.
  cat > "$WORK/bin/curl" <<'FAKE'
#!/usr/bin/env bash
printf '%s\n' "curl $*" >> "$FAKE_CALLS"
answer() {
  if [[ -n ${FAKE_WRITER_EMPTY:-} ]]; then echo '{"captured_at": null, "snapshot_count": 0}'
  else echo '{"captured_at": "2026-12-14T12:00:00+00:00", "snapshot_count": 1}'; fi
  exit 0
}
# FAKE_PORT_TAKEN=404: some other HTTP server, which `curl -f` reports as 22.
if [[ ${FAKE_PORT_TAKEN:-} == 404 ]]; then [[ " $* " == *" -f"* ]] && exit 22; exit 0; fi
[[ -n ${FAKE_PORT_TAKEN:-} ]] && answer
pid="$(cat "$FAKE_STATE/writer.pid" 2>/dev/null)" || exit 7
[[ -f $FAKE_STATE/writer.up ]] && kill -0 "$pid" 2>/dev/null && answer
exit 7
FAKE
  chmod +x "$WORK/bin/"*
  PATH="$WORK/bin:$PATH"
}

teardown() {
  local pid
  pid="$(cat "$FAKE_STATE/writer.pid" 2>/dev/null)" && kill "$pid" 2>/dev/null
  rm -rf "$WORK"
}

writer_running() {
  local pid
  pid="$(cat "$FAKE_STATE/writer.pid")" && kill -0 "$pid" 2>/dev/null
}

@test "checks out Exact at exact.pin's SHA and runs the smoke test against the Writer" {
  # shellcheck source=/dev/null
  source "$PIN"
  run --separate-stderr "$CHECK"
  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  grep -qx "git -C $EXACT_DIR fetch --depth 1 origin $EXACT_SHA" "$FAKE_CALLS"
  grep -qx "bun exact.mjs test linux" "$FAKE_CALLS"
  run ! writer_running
  # The Writer's temporary folder (venv, data, log) is gone too.
  [ -z "$(ls -A "$TMPDIR")" ]
}

@test "fails when the checkout is not at exact.pin's SHA" {
  export FAKE_HEAD=0000000000000000000000000000000000000000
  run --separate-stderr "$CHECK"
  [ "$status" -ne 0 ]
  [[ $stderr == *"not at exact.pin"* ]]
  run ! grep -q "bun exact.mjs linux" "$FAKE_CALLS"
}

@test "fails when git can't tell whether the checkout has local changes" {
  export FAKE_STATUS_FAILS=1
  run --separate-stderr "$CHECK"
  [ "$status" -ne 0 ]
  [[ $stderr == *"index file corrupt"* ]]
  run ! grep -q '^bun ' "$FAKE_CALLS"
}

@test "fails when the checkout has local changes to Exact's files" {
  export FAKE_DIRTY=scripts/exact.mjs
  run --separate-stderr "$CHECK"
  [ "$status" -ne 0 ]
  [[ $stderr == *"local changes"* ]]
  run ! grep -q "bun exact.mjs linux" "$FAKE_CALLS"
}

@test "a relative EXACT_DIR still points the app at the checkout" {
  cd "$WORK"
  export EXACT_DIR=exact-rel
  run --separate-stderr "$CHECK"
  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  [ "$(cat "$FAKE_STATE/exact-env")" = "$WORK/exact-rel" ]
}

@test "a Writer that never answers /kpi fails at the timeout, prints its log and is stopped" {
  export FAKE_WRITER_DEAF=1
  run --separate-stderr "$CHECK"
  [ "$status" -ne 0 ]
  [[ $stderr == *"no answer on /kpi after 3 s"* ]]
  [[ $stderr == *"fake Writer starting"* ]]
  run ! grep -q "bun exact.mjs test linux" "$FAKE_CALLS"
  run ! writer_running
}

@test "waits for the Writer's first Pulse Snapshot, not just for /kpi to answer" {
  export FAKE_WRITER_EMPTY=1
  run --separate-stderr "$CHECK"
  [ "$status" -ne 0 ]
  [[ $stderr == *"no Pulse Snapshot on /kpi after 3 s"* ]]
  run ! grep -q "bun exact.mjs test linux" "$FAKE_CALLS"
}

@test "a Pulse Snapshot that comes only after WRITER_TIMEOUT still fails the check" {
  # The loop's first try comes after a 1 s sleep, so with a 1 s budget the
  # fake Writer's first answer always lands at or past the deadline.
  export WRITER_TIMEOUT=1
  run --separate-stderr "$CHECK"
  [ "$status" -ne 0 ]
  [[ $stderr == *"no answer on /kpi after 1 s"* ]]
  run ! grep -q "bun exact.mjs test linux" "$FAKE_CALLS"
  run ! writer_running
}

@test "a failing smoke test fails the check, prints the Writer's log and still stops the Writer" {
  export FAKE_TEST_STATUS=3
  run --separate-stderr "$CHECK"
  [ "$status" -eq 3 ]
  [[ $stderr == *"fake Writer starting"* ]]
  run ! writer_running
}

@test "refuses to start when something already answers on 127.0.0.1:8787" {
  export FAKE_PORT_TAKEN=1
  run --separate-stderr "$CHECK"
  [ "$status" -ne 0 ]
  [[ $stderr == *"already answers"* ]]
  run ! grep -q -- "--serve" "$FAKE_CALLS"
}

@test "refuses to start when another server holds 127.0.0.1:8787, even one answering 404" {
  export FAKE_PORT_TAKEN=404
  run --separate-stderr "$CHECK"
  [ "$status" -ne 0 ]
  [[ $stderr == *"already answers"* ]]
  run ! grep -q -- "--serve" "$FAKE_CALLS"
}
