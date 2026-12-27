#!/usr/bin/env bats
# capture-evidence.sh packs M4's evidence after a passing gate (#138, decided
# in #124 and #125). Each test runs the whole script, with the real
# `python -m analytics.evidence`, against fake system commands, a fake Writer
# and a fake m4-bench, and checks only the tarball, the messages, the exit code
# and the calls it made. Needs `uv sync --locked` in analytics/ first.

bats_require_minimum_version 1.5.0

REPO_DIR="$(cd "$BATS_TEST_DIRNAME/../.." && pwd)"

setup() {
  # Set by a git hook, these would point git at the caller's repository.
  unset "${!GIT_@}"
  WORK="$(mktemp -d)"
  FAKES="$WORK/fakes" CALLS="$WORK/calls" DATA="$WORK/data" STAGE="$WORK/home/m4-stage"
  TARBALL="$WORK/home/m4-evidence.tar.gz"
  mkdir -p "$WORK/bin" "$FAKES" "$DATA" "$STAGE/screenshots" "$WORK/home/exact" "$WORK/run"
  : > "$CALLS"
  stage_gate_run
  put_writer
  put_commands
}

teardown() {
  rm -rf "$WORK"
}

# What a passing gate-report.sh leaves in ~/m4-stage.
stage_gate_run() {
  local name window size
  for name in screenshots/console-{baseline-tokyo-night,filtered-district,theme-switched}.png \
    e2e-district.png e2e-layer-Parking.png; do
    # The start and end of a PNG, and which one it is between them.
    printf '\x89PNG\r\n\x1a\n%s\x00\x00\x00\x00IEND\xaeB\x60\x82' "$name" > "$STAGE/$name"
  done
  echo '{"steps": [{"tap": "district-中正區", "tap_ms": 48}]}' > "$STAGE/e2e-summary.json"
  echo '{"started_at": "2026-12-20T08:00:10.000Z", "ended_at": "2026-12-20T08:01:00.000Z", "alt_theme": "catppuccin-latte"}' \
    > "$STAGE/scripted-window.json"
  HEAD="$(git -C "$REPO_DIR" rev-parse HEAD)"
  echo "Commit \`$HEAD\`, run at 2026-12-20T08:03:00Z." > "$STAGE/gate.md"
  for window in "synthetic 24h history" "real window"; do
    for name in hud_readout workbench_view; do
      echo "- PASS $name under 100 ms ($window): best of 5: 41.7 ms over 1440 Pulse Snapshots"
    done
  done >> "$STAGE/gate.md"
}

# log_commit ID CAUSE TIME: a Surface Commit; log_ack ID TIME: its Acknowledgement.
log_commit() {
  jq -cn --arg id "$1" --arg cause "$2" --arg at "$3" '
    {kind: "commit", state_id: $id, cause: $cause,
      state: {district: "中正區", layer: "YouBike", theme_version: 1, updated_at: $at, state_id: $id}},
    {kind: "published", state_id: $id}' >> "$DATA/surface_log.jsonl"
}
log_ack() {
  jq -cn --arg id "$1" --arg at "$2" \
    '{kind: "ack", state_id: $id, session_id: "tile", applied_at: $at, received_at: $at}' >> "$DATA/surface_log.jsonl"
}

# The Writer's data folder and answers: YouBike / All Taipei on tokyo-night.
put_writer() {
  log_commit s-filter filter 2026-12-20T08:00:12.000000+00:00
  log_ack s-filter 2026-12-20T08:00:12.400000+00:00
  log_commit s-theme theme 2026-12-20T08:00:30.000000+00:00
  log_ack s-theme 2026-12-20T08:00:31.200000+00:00
  echo '{"district": null, "layer": "YouBike", "theme_version": 1, "updated_at": "2026-12-20T08:01:02+00:00", "state_id": "s-now"}' \
    > "$DATA/surface_state.json"
  jq '{snapshot_count: 212, state: .}' "$DATA/surface_state.json" > "$FAKES/kpi.json"
  echo '{"name": "tokyo-night", "accent": "#7aa2f7", "is_fallback": false}' > "$FAKES/theme.json"
  echo "{\"commit\": \"$HEAD\", \"mode\": \"rerun\", \"total_s\": 74, \"result\": \"READY\"}" > "$FAKES/last-run.json"
}

# fake NAME: a fake command, its body on stdin. It records its call first.
# $FAKES/fail-NAME makes it fail, saying so.
fake() {
  {
    printf '#!/usr/bin/env bash\nprintf "%%s\\n" "%s $*" >> "$FAKE_CALLS"\n' "$1"
    printf '[ ! -e "$FAKES/fail-%s" ] || { echo "fake %s: broken" >&2; exit 1; }\n' "$1" "$1"
    cat
  } > "$WORK/bin/$1"
  chmod +x "$WORK/bin/$1"
}

put_commands() {
  fake curl <<< 'url="${!#}"; cat "$FAKES/${url##*/}.json"'
  fake pacman <<'FAKE'
printf '%s\n' 'wayvnc 0.10-1' 'bun 1.4.2-1' 'chromium 145.0-1' 'hyprland 0.57.0-2' 'mesa 26.3.1-1' \
  'seatd 0.9.1-1' 'uv 0.10.2-1' 'vulkan-swrast 26.3.1-1' 'zlib 1.3.1-2'
FAKE
  fake uname <<< 'echo 6.18.1-arch1-1'
  fake rustc <<< 'echo "rustc 1.100.1 (abcdef012 2026-11-20)"'
  fake cargo <<< 'echo "cargo 1.100.1 (abcdef012 2026-11-20)"'
  fake df <<< 'printf "1M-blocks Avail\n    29800 11200\n"'
  fake sleep <<< ''
  # One JSON object per probe; $FAKES/fail-PROBE makes that probe fail.
  fake m4-bench <<'FAKE'
[ ! -e "$FAKES/fail-$1" ] || { echo "m4-bench $1: broken" >&2; exit 1; }
echo "{\"probe\": \"$1\"}"
FAKE
}

# capture_env: what every run gets, as `env` arguments.
capture_env() {
  printf '%s\n' HOME="$WORK/home" PATH="$WORK/bin:/usr/bin:/bin" XDG_RUNTIME_DIR="$WORK/run" \
    TAIPEI_PULSE_DATA_DIR="$DATA" OMARCHY_M4_BENCH="$WORK/bin/m4-bench" \
    OMARCHY_LAST_RUN="$FAKES/last-run.json" FAKES="$FAKES" FAKE_CALLS="$CALLS"
}

# capture ARG...: runs the script with no terminal.
capture() {
  local -a envs
  mapfile -t envs < <(capture_env)
  run --separate-stderr env -i "${envs[@]}" "$REPO_DIR/omarchy/capture-evidence.sh" "$@" < /dev/null
}

# captured: the run worked. Unpacks the tarball into $UNPACKED, as Cloud Shell
# does into docs/evidence/m4.
captured() {
  [ "$status" -eq 0 ] || { printf '%s\n' "$output" "$stderr" >&2; return 1; }
  unpack
}

unpack() {
  UNPACKED="$WORK/unpacked"
  mkdir -p "$UNPACKED"
  tar -xzf "$TARBALL" -C "$UNPACKED"
}

@test "it packs the gate's stage, the Writer's files and the assembler's outputs into ~/m4-evidence.tar.gz" {
  capture --no-walkthrough

  captured
  diff - <(cd "$UNPACKED" && find . -type f | LC_ALL=C sort) <<'FILES'
./baseline.json
./e2e-summary.json
./expected/kpi.json
./expected/surface_state.json
./expected/theme.json
./gate.md
./inputs/cold-start.json
./inputs/painter-bench.json
./inputs/scripted-window.json
./inputs/steady-state.json
./manifest.json
./packages-pacman.txt
./rebuild.json
./screenshots/console-baseline-tokyo-night.png
./screenshots/console-filtered-district.png
./screenshots/console-theme-switched.png
./screenshots/e2e-district.png
./screenshots/e2e-layer-Parking.png
./sessions.json
./surface_log.jsonl
./timings.json
./verdicts.json
FILES
  # Each of the manifest's checksums holds for the unpacked file.
  (cd "$UNPACKED" && jq -r '.files[] | "\(.sha256)  \(.path)"' manifest.json | sha256sum --check --quiet)
  cmp "$DATA/surface_log.jsonl" "$UNPACKED/surface_log.jsonl"
  cmp "$FAKES/last-run.json" "$UNPACKED/rebuild.json"
  cmp "$STAGE/e2e-district.png" "$UNPACKED/screenshots/e2e-district.png"
  [ "$(jq -r .state.state_id "$UNPACKED/expected/kpi.json")" = s-now ]
  [ "$(jq -r .name "$UNPACKED/expected/theme.json")" = tokyo-night ]
}

# refused PATTERN: the run failed before the walkthrough with PATTERN on
# stderr, and left no tarball, an earlier run's included.
refused() {
  [ "$status" -ne 0 ]
  grep -qE -- "$1" <<< "$stderr" || { printf '%s\n' "$output" "$stderr" >&2; return 1; }
  [ ! -e "$TARBALL" ]
}

@test "without a whole ~/m4-stage it names what is missing or empty and measures nothing" {
  echo old > "$TARBALL"
  rm "$STAGE/gate.md" "$STAGE/screenshots/console-theme-switched.png"
  : > "$STAGE/e2e-district.png"

  capture --no-walkthrough

  refused 'gate-report\.sh'
  local file
  for file in gate.md screenshots/console-theme-switched.png e2e-district.png; do
    grep -qF "$file" <<< "$stderr"
  done
  run ! grep -F e2e-summary.json <<< "$stderr"
  [ ! -s "$CALLS" ]

  rm -r "$STAGE"
  capture --no-walkthrough
  refused 'gate-report\.sh'
}

@test "baseline.json has the headline versions, the repo's commit and pins, and the disk" {
  capture --no-walkthrough

  captured
  local lock="$REPO_DIR/analytics/uv.lock"
  # pin NAME FILE: its value in a .pin file.
  pin() { sed -n "s/^$1=//p" "$REPO_DIR/$2"; }
  # locked NAME: its version in uv.lock.
  locked() { grep -A1 -Fx "name = \"$1\"" "$lock" | sed -n 's/^version = "\(.*\)"$/\1/p'; }
  diff - <(jq -S 'del(.versions.python)' "$UNPACKED/baseline.json") <<JSON
$(jq -Sn --arg head "$(git -C "$REPO_DIR" rev-parse HEAD)" --arg lock "$(sha256sum < "$lock" | cut -d ' ' -f 1)" \
    --arg polars "$(locked polars)" --arg marimo "$(locked marimo)" --arg altair "$(locked altair)" \
    --arg exact "$(pin EXACT_SHA exact-app/exact.pin)" --arg build "$(pin ARCH_BOXES_BUILD infra/gcp/arch-boxes.pin)" \
    --arg sha "$(pin ARCH_BOXES_SHA256 infra/gcp/arch-boxes.pin)" --arg omarchy "$(cat "$REPO_DIR/omarchy/vendor/SOURCE")" '{
      versions: {kernel: "6.18.1-arch1-1", hyprland: "0.57.0-2", mesa: "26.3.1-1", "vulkan-swrast": "26.3.1-1",
        chromium: "145.0-1", wayvnc: "0.10-1", seatd: "0.9.1-1", bun: "1.4.2-1", uv: "0.10.2-1",
        rustc: "1.100.1", cargo: "1.100.1", polars: $polars, marimo: $marimo, altair: $altair},
      commit: $head,
      pins: {exact: $exact, arch_boxes: {build: $build, sha256: $sha}, omarchy: $omarchy, uv_lock_sha256: $lock},
      disk: {size_mib: 29800, free_mib: 11200}}')
JSON
  [[ "$(jq -r .versions.python "$UNPACKED/baseline.json")" =~ ^3\.[0-9]+\.[0-9]+$ ]]
  # The full list, sorted.
  [ "$(sed -n '1p;$p' "$UNPACKED/packages-pacman.txt")" = $'bun 1.4.2-1\nzlib 1.3.1-2' ]
  LC_ALL=C sort -c "$UNPACKED/packages-pacman.txt"
}

@test "a version, count or answer it can't read stops it before the walkthrough" {
  local name
  for name in pacman uname rustc cargo df curl; do
    : > "$FAKES/fail-$name"
    capture --no-walkthrough
    refused "$name|Writer"
    rm "$FAKES/fail-$name"
  done

  # A headline package that isn't installed.
  sed -i "s/'seatd 0.9.1-1' //" "$WORK/bin/pacman"
  capture --no-walkthrough
  refused seatd
}

@test "it stops when setup.sh left no rebuild record" {
  echo '{"commit": ' > "$FAKES/last-run.json"
  capture --no-walkthrough
  refused 'last-run\.json.*setup\.sh'

  rm "$FAKES/last-run.json"
  capture --no-walkthrough
  refused 'last-run\.json.*setup\.sh'
}

@test "it stops before it measures anything when the Surface Log can't be read" {
  rm "$DATA/surface_log.jsonl"
  capture --no-walkthrough
  refused surface_log.jsonl
  run ! grep m4-bench "$CALLS"
}

@test "the expected outputs need tokyo-night and YouBike / All Taipei, so it says what the Console shows" {
  jq '.name = "nord"' "$FAKES/theme.json" > "$FAKES/new" && mv "$FAKES/new" "$FAKES/theme.json"
  capture --no-walkthrough
  refused 'nord.*omarchy-theme-set tokyo-night'

  # Its fallback has the same name.
  echo '{"name": "tokyo-night", "is_fallback": true}' > "$FAKES/theme.json"
  capture --no-walkthrough
  refused 'fallback.*omarchy-theme-set tokyo-night'

  echo '{"name": "tokyo-night", "is_fallback": false}' > "$FAKES/theme.json"
  jq '.district = "中正區" | .layer = "Parking"' "$DATA/surface_state.json" > "$FAKES/new" && mv "$FAKES/new" "$DATA/surface_state.json"
  jq '{state: .}' "$DATA/surface_state.json" > "$FAKES/kpi.json"
  capture --no-walkthrough
  refused '中正區.*Parking.*HUD'
}

@test "it stops when surface_state.json isn't the state /kpi answered with" {
  jq '.state.state_id = "s-later"' "$FAKES/kpi.json" > "$FAKES/new" && mv "$FAKES/new" "$FAKES/kpi.json"
  capture --no-walkthrough
  refused surface_state.json
}

@test "it runs the probes in order: cold-start, steady-state, painter-bench last" {
  capture --no-walkthrough

  captured
  [ "$(grep '^m4-bench' "$CALLS")" = $'m4-bench cold-start\nm4-bench steady-state\nm4-bench painter-bench' ]
  [ "$(jq -c '[.cold_start, .steady_state, .painter_bench | .probe]' "$UNPACKED/timings.json")" = \
    '["cold-start","steady-state","painter-bench"]' ]
}

@test "--skip-PROBE leaves that probe out, recorded as null" {
  local probe
  for probe in cold-start steady-state painter-bench; do
    : > "$CALLS"
    capture --no-walkthrough "--skip-$probe"

    captured
    run ! grep "m4-bench $probe" "$CALLS"
    [ "$(grep -c '^m4-bench' "$CALLS")" -eq 2 ]
    [ "$(jq -c ".${probe//-/_}" "$UNPACKED/timings.json")" = null ]
    [ ! -e "$UNPACKED/inputs/$probe.failed" ]
  done
}

@test "a failed cold-start stops it before the walkthrough, since only a reboot helps" {
  : > "$FAKES/fail-cold-start"

  capture --no-walkthrough

  refused 'm4-bench cold-start: broken'
  grep -q -- 'sudo reboot.*--skip-cold-start' <<< "$stderr"
  run ! grep steady-state "$CALLS"
}

# packed_but_failed PATTERN: the run says PATTERN and fails, but the evidence
# is still packed, so the owner can defer the failure (#126 Q5).
packed_but_failed() {
  [ "$status" -eq 1 ]
  grep -qE -- "$1" <<< "$stderr" || { printf '%s\n' "$output" "$stderr" >&2; return 1; }
  unpack
  [ -s "$UNPACKED/manifest.json" ]
}

@test "a failed steady-state or painter-bench still packs the rest, and fails the run" {
  local probe
  for probe in steady-state painter-bench; do
    : > "$FAKES/fail-$probe"
    capture --no-walkthrough

    packed_but_failed "m4-bench $probe: broken"
    [ "$(jq -c ".${probe//-/_}" "$UNPACKED/timings.json")" = null ]
    [ ! -e "$UNPACKED/inputs/$probe.json" ]
    # The close-out tells it from a skipped probe, also null.
    [ -s "$UNPACKED/inputs/$probe.failed" ]
    rm -r "$FAKES/fail-$probe" "$UNPACKED"
  done
}

@test "evidence that fails, by a late Commit Verdict, is packed all the same, and fails the run" {
  log_commit s-late filter 2026-12-20T08:00:40.000000+00:00
  log_ack s-late 2026-12-20T08:00:49.000000+00:00

  capture --no-walkthrough

  packed_but_failed 's-late.*is late'
  [ "$(jq '.totals.scripted.filter.late' "$UNPACKED/verdicts.json")" -eq 1 ]
}

@test "files the assembler can't use stop it before it measures anything" {
  local whole="$WORK/whole" file
  cp -r "$STAGE" "$whole"
  for file in e2e-district.png e2e-summary.json scripted-window.json; do
    head -c 9 "$whole/$file" > "$STAGE/$file"

    capture --no-walkthrough

    refused "$file"
    run ! grep m4-bench "$CALLS"
    cp "$whole/$file" "$STAGE/$file"
  done
}

@test "an assembler that can't run at the end packs nothing, though it ran before the walkthrough" {
  # It refuses a folder that another run holds.
  fake m4-bench <<'FAKE'
if [ "$1" = painter-bench ]; then
  flock "$HOME/m4-evidence" /usr/bin/sleep 3 > /dev/null 2>&1 &
  /usr/bin/sleep 0.3
fi
echo '{}'
FAKE

  capture --no-walkthrough

  refused 'nothing packed'
}

@test "a rerun sets the last tarball aside, so one that is refused doesn't lose a walkthrough" {
  echo walkthrough > "$TARBALL"
  : > "$FAKES/fail-curl"

  capture --no-walkthrough
  refused Writer
  capture --no-walkthrough
  refused Writer

  [ "$(cat "$WORK/home/m4-evidence.last.tar.gz")" = walkthrough ]
}

@test "it warns when setup.sh or the gate ran on another commit than the checkout's" {
  capture --no-walkthrough
  captured
  run ! grep WARNING <<< "$stderr"

  jq '.commit = "abc"' "$FAKES/last-run.json" > "$FAKES/new"
  mv "$FAKES/new" "$FAKES/last-run.json"
  capture --no-walkthrough
  captured
  grep -q "WARNING: setup.sh last ran on another commit than $HEAD" <<< "$stderr"

  sed -i 's/^Commit .*/Commit `abc`/' "$STAGE/gate.md"
  capture --no-walkthrough
  captured
  grep -q "WARNING: gate-report.sh last ran on another commit than $HEAD" <<< "$stderr"
}

@test "an unknown flag, or no terminal for the walkthrough, stops it before it touches anything" {
  echo old > "$TARBALL"
  mkdir "$WORK/home/m4-evidence"

  capture --no-walkthrough --skip-everything
  [ "$status" -eq 2 ]
  grep -q usage: <<< "$stderr"

  capture
  [ "$status" -ne 0 ]
  grep -q -- 'terminal.*--no-walkthrough' <<< "$stderr"

  [ "$(cat "$TARBALL")" = old ]
  [ -d "$WORK/home/m4-evidence" ]
  [ ! -s "$CALLS" ]
}

# on_terminal [EARLY]: runs the script on a pseudo-terminal, as the owner does
# over SSH. EARLY is typed while it still captures. At the first prompt it
# sends $FIRST_KEYS, 0.3 s apart and Enter by default, then runs $FAKES/owner (the walkthrough), and at the second
# sends $LAST_KEY, Enter by default. $output has both of the script's streams.
on_terminal() {
  local -a envs
  mapfile -t envs < <(capture_env)
  run python3 - "$FAKES/owner" "${1:-}" "${FIRST_KEYS-$'\n'}" "${LAST_KEY-$'\n'}" \
    env -i "${envs[@]}" "$REPO_DIR/omarchy/capture-evidence.sh" <<'PY'
import os, pty, select, subprocess, sys, time

owner, early, first_keys, last_key, *command = sys.argv[1:]
master, terminal = pty.openpty()
run = subprocess.Popen(command, stdin=terminal, stdout=terminal, stderr=terminal)
os.close(terminal)
os.write(master, early.encode())
shown, prompts = b"", [b"Press Enter to start", b"Press Enter to end"]
deadline = time.monotonic() + 30
while time.monotonic() < deadline and select.select([master], [], [], 30)[0]:
    try:
        shown += os.read(master, 4096)
    except OSError:  # the script has closed the terminal
        break
    if prompts and prompts[0] in shown:
        if len(prompts) == 2:
            for key in first_keys:
                os.write(master, key.encode())
                time.sleep(0.3)
            subprocess.run(["bash", owner], check=True)
        else:
            os.write(master, last_key.encode())
        prompts.pop(0)
sys.stdout.buffer.write(shown)
sys.stdout.flush()
if prompts:
    print("never asked:", prompts)
sys.exit(run.wait(timeout=10))
PY
}

# now_us: the time as the Writer logs it. Cut from %N, as the Rust date on CI's
# runner drops %6N's leading zeros.
now_us() {
  local now
  now="$(date -u +%Y-%m-%dT%H:%M:%S.%N)" && echo "${now:0:26}+00:00"
}

# owner_clicks: in the walkthrough, a filter the Workbench acknowledges only
# during the script's wait after it, so a log copied too early has no verdict.
owner_clicks() {
  {
    declare -f now_us log_commit log_ack
    printf 'DATA=%q\nsleep 0.2\n' "$DATA"
    echo 'log_commit o-filter filter "$(now_us)"; sleep 0.2'
  } > "$FAKES/owner"
  {
    declare -f now_us log_ack
    printf 'DATA=%q\n' "$DATA"
    echo 'log_ack o-filter "$(now_us)"'
  } > "$FAKES/after-walkthrough"
  fake sleep <<< '[ "$1" -lt 6 ] || bash "$FAKES/after-walkthrough"'
}

@test "the owner's walkthrough runs from one Enter to the next, and its commits are owner-operated" {
  owner_clicks

  on_terminal

  captured
  jq -e '.started_at < .ended_at' "$UNPACKED/inputs/owner-window.json"
  [ "$(jq -c '.sessions["owner-operated"].state_ids' "$UNPACKED/sessions.json")" = '["o-filter"]' ]
  [ "$(jq '.totals["owner-operated"].filter.confirmed' "$UNPACKED/verdicts.json")" -eq 1 ]
  # Idle again before steady-state, and the painters last.
  [ "$(grep -E '^(m4-bench|sleep)' "$CALLS")" = \
    $'m4-bench cold-start\nsleep 6\nm4-bench steady-state\nm4-bench painter-bench' ]
}

@test "Enter pressed before the prompt neither starts nor ends the walkthrough" {
  owner_clicks

  on_terminal $'\n\n\n'

  captured
  [ "$(jq -c '.sessions["owner-operated"].state_ids' "$UNPACKED/sessions.json")" = '["o-filter"]' ]
}

@test "Enter pressed twice at the first prompt doesn't end the walkthrough" {
  owner_clicks

  FIRST_KEYS=$'\n\n' on_terminal

  captured
  [ "$(jq -c '.sessions["owner-operated"].state_ids' "$UNPACKED/sessions.json")" = '["o-filter"]' ]
}

@test "Ctrl-D at a prompt ends the run without a tarball" {
  owner_clicks

  LAST_KEY=$'\x04' on_terminal

  [ "$status" -eq 1 ]
  [[ $output == *"walkthrough"*"run this again"* ]]
  [ ! -e "$TARBALL" ]
  run ! grep steady-state "$CALLS"
}

@test "a walkthrough without a click on the HUD is packed, but fails the run" {
  : > "$FAKES/owner"

  on_terminal

  [ "$status" -eq 1 ]
  [[ $output == *"no filter or theme in the owner-operated session"* ]]
  [ -s "$TARBALL" ]
}

# cancelled_in NAME SIGNAL STATUS BODY: a run sent SIGNAL while the fake NAME
# runs BODY exits with STATUS, says so, and leaves no tarball, nor part of one.
cancelled_in() {
  printf '#!/usr/bin/env bash\nkill -%s "$PPID"\n%s\n' "$2" "$4" > "$WORK/bin/$1"
  chmod +x "$WORK/bin/$1"
  capture --no-walkthrough
  [ "$status" -eq "$3" ]
  grep -q 'cancelled.*no tarball' <<< "$stderr"
  [ "$(ls -A "$WORK/home")" = $'exact\nm4-evidence\nm4-stage' ]
}

@test "a run cancelled while it packs, by a dropped SSH session too, leaves no tarball" {
  cancelled_in tar HUP 129 'exec /usr/bin/tar "$@"'
  cancelled_in tar INT 130 'exec /usr/bin/tar "$@"'
}

@test "a tarball that can't be written whole is not left behind" {
  fake tar <<< 'echo half > "$4"; exit 2'

  capture --no-walkthrough

  [ "$status" -eq 1 ]
  [ "$(ls -A "$WORK/home")" = $'exact\nm4-evidence\nm4-stage' ]
}

@test "a second run at the same time stops at once and changes nothing" {
  echo old > "$TARBALL"
  exec 8> "$WORK/run/capture-evidence.lock"
  flock 8

  capture --no-walkthrough

  [ "$status" -ne 0 ]
  grep -q 'another capture-evidence.sh is running' <<< "$stderr"
  [ "$(cat "$TARBALL")" = old ]
  [ ! -s "$CALLS" ]
}
