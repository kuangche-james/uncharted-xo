#!/usr/bin/env bats
# shell-lint: the checks behind CODING_STANDARDS.md's shell rules (#113). Each
# test writes a small script and runs the lint on it, as CI does on the repo.

bats_require_minimum_version 1.5.0

LINT="$BATS_TEST_DIRNAME/../shell-lint"

setup() {
  # Set by a git hook, these would point git at the caller's repository.
  unset "${!GIT_@}"
}

# script NAME: writes stdin to a script the lint can read.
script() { cat > "$BATS_TEST_TMPDIR/$1"; }

lint() { cd "$BATS_TEST_TMPDIR" && run --separate-stderr "$LINT" "$@"; }

@test "a curl with no time limit fails, naming its line and the fix" {
  script a.sh <<'SH'
#!/usr/bin/env bash
set -euo pipefail
curl -fsS http://127.0.0.1:8787/kpi
SH
  lint a.sh
  [ "$status" -eq 1 ]
  [ "$output" = "a.sh:3: curl has no time limit: add --max-time SECONDS (CODING_STANDARDS.md, Every wait has a deadline)" ]
}

@test "a finding after a continued line still names its own line" {
  script a.sh <<'SH'
printf '%s\n' \
  'two
lines'
curl http://127.0.0.1:8787/kpi
SH
  lint a.sh
  [ "$status" -eq 1 ]
  [[ $output == "a.sh:4: "* ]]
}

@test "a bounded curl passes: --max-time on any of its lines, or timeout around it" {
  script a.sh <<'SH'
answer="$(curl -fsS \
  -H 'Accept: application/json' \
  --max-time "$left" "$KPI_URL" 2>/dev/null)" || answer=""
timeout 30 curl -fsS "$KPI_URL" > /dev/null
SH
  lint a.sh
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "a time limit on the next command doesn't bound an earlier curl" {
  script a.sh <<'SH'
curl -fsS "$A" | curl --max-time 5 -T - "$B"
fetch "$(curl -fsS "$A")" --max-time 5
SH
  lint a.sh
  [ "$status" -eq 1 ]
  [ "${#lines[@]}" -eq 2 ]
  [[ ${lines[0]} == "a.sh:1: "* && ${lines[1]} == "a.sh:2: "* ]]
}

@test "curl as text is not a call: comments, messages, package lists and heredocs" {
  script a.sh <<'SH'
# curl waits for the Writer; curl http://example.test
PACKAGES=(bun curl uv)
FIRST=(curl jq)
LINES_OF=(
  jq
  curl # for the Writer
)
echo "then; curl it" 'and | curl it'
SEEN="${err:-curl failed with no message}"
cat > fake <<'FAKE'
curl http://example.test
FAKE
cat > fake <<-FAKE
	curl http://example.test
	FAKE
command -v curl > /dev/null
SH
  lint a.sh
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "a curl that fills an array is a call too" {
  script a.sh <<'SH'
answers=("$(curl "$A")" $(curl "$B") curl)
SH
  lint a.sh
  [ "$status" -eq 1 ]
  [ "${#lines[@]}" -eq 2 ]
}

@test "a curl in backticks is a call too, also in quotes or an array" {
  script a.sh <<'SH'
answers=(`curl "$A"` jq)
echo "answer: `curl "$A"` curl it"
curl --max-time 5 `curl "$A"`
curl `curl --max-time 5 "$A"`
[ -z "`git status`" ]
echo "run \`curl it\`" '`curl it`'
echo "`case x in x) printf ok;; esac`"; curl "$A"
SH
  lint a.sh
  [ "$status" -eq 1 ]
  [ "$(cut -d: -f1,2 <<< "$output" | sort)" = $'a.sh:1\na.sh:2\na.sh:3\na.sh:4\na.sh:5\na.sh:7' ]
}

@test "a curl a heredoc runs is a call; its other text and a quoted heredoc are not" {
  script a.sh <<'SH'
cat <<EOF
curl "is text", it's (fine) # `curl "$A"`
$(curl "$A" | jq '.a') and \$(curl it)
$(curl --max-time 5 "$A")
EOF
cat <<'EOF'
$(curl "$A")
EOF
cat <<ONE; cat <<-"TWO"
$(curl "$A")
ONE
	$(curl "$A")
	TWO
curl "$A"
SH
  lint a.sh
  [ "$status" -eq 1 ]
  [ "$(cut -d: -f1,2 <<< "$output")" = $'a.sh:2\na.sh:3\na.sh:10\na.sh:14' ]
}

@test "a shift in arithmetic doesn't start a heredoc that hides the next lines" {
  script a.sh <<'SH'
bits=$((1 << shift))
curl "$A"
shift
(( bits = (2 << more) ))
curl "$A"
more
n=$(( $(cat <<EOF
curl as text
EOF
) + 1 ))
SH
  lint a.sh
  [ "$status" -eq 1 ]
  [ "$(cut -d: -f1,2 <<< "$output")" = $'a.sh:2\na.sh:5' ]
}

@test "a time limit on a curl inside another one's arguments doesn't bound the outer curl" {
  script a.sh <<'SH'
curl "$(curl --max-time 5 "$A")"
curl --max-time 5 "$(curl "$A")"
curl --max-time 5 "$(curl --max-time 5 "$A")"
SH
  lint a.sh
  [ "$status" -eq 1 ]
  [ "$(cut -d: -f1,2 <<< "$output")" = $'a.sh:1\na.sh:2' ]
}

@test "a curl in a case arm or after -- is a call too" {
  script a.sh <<'SH'
case "$1" in
  health) curl http://127.0.0.1:2718/health ;;
esac
runuser -u arch -- curl http://127.0.0.1:2718/health
SH
  lint a.sh
  [ "$status" -eq 1 ]
  [ "$(cut -d: -f1,2 <<< "$output")" = $'a.sh:2\na.sh:4' ]
}

@test "a file that can't be read fails the run, with or without other findings" {
  script a.sh <<< 'curl http://example.test'
  lint gone.sh a.sh
  [ "$status" -eq 2 ]
  [[ $stderr == *"gone.sh"* ]]
}

@test "a wait that counts tries instead of seconds fails (check.sh before PR 97's fix)" {
  script a.sh <<'SH'
waited=0
answered=""
until [[ $answered =~ captured_at ]]; do
  if ((waited >= WRITER_TIMEOUT)); then
    exit 1
  fi
  sleep 1
  waited=$((waited + 1))
  answered="$(curl -fsS --max-time 5 "$KPI_URL" 2>/dev/null)" || answered=""
done
SH
  lint a.sh
  [ "$status" -eq 1 ]
  [ "$output" = "a.sh:3: this loop sleeps between tries but never reads the clock: stop it at a deadline in seconds, such as deadline=\$((SECONDS + 30)) (CODING_STANDARDS.md, Every wait has a deadline)" ]
}

@test "a wait bounded by the clock passes, however it reads it" {
  script a.sh <<'SH'
deadline=$((SECONDS + 30))
until ready; do
  ((SECONDS < deadline)) || exit 1
  sleep 1
done
while [ "$(date +%s)" -lt "$end" ]; do ready && break; sleep 0.5; done
while [ "$SECONDS" -lt "$end" ]; do sleep 0.5; done
SH
  lint a.sh
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "a for loop that only spaces out its work is not a wait" {
  script a.sh <<'SH'
for i in $(seq 20); do
  resize "$i" # break it up for the compositor
  sleep 0.2
done
SH
  lint a.sh
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "a wait that sleeps through a for loop is still a wait" {
  script a.sh <<'SH'
while ! ready; do
  for i in 1 2 3; do sleep 1; done
done
for unit in a b; do
  for i in 1 2 3; do sleep 1; done
done
SH
  lint a.sh
  [ "$status" -eq 1 ]
  [ "$(cut -d: -f1,2 <<< "$output")" = a.sh:1 ]
}

@test "a counted for loop that stops early is a wait, also inside another loop" {
  script a.sh <<'SH'
for unit in a b; do
  for i in 1 2 3; do
    sleep 0.5
    up "$unit" && break
  done
done
SH
  lint a.sh
  [ "$status" -eq 1 ]
  [ "$(cut -d: -f1,2 <<< "$output")" = a.sh:2 ]
}

@test "nested loops pair with their own done, also when nothing is indented" {
  script a.sh <<'SH'
while ! ready; do
for i in 1 2; do
:
done
sleep 1
done
SH
  lint a.sh
  [ "$status" -eq 1 ]
  [[ $output == "a.sh:1: "* ]]
}

@test "a wait whose condition is the sleep itself counts too" {
  script a.sh <<< 'while sleep 1; do ready && break; done'
  lint a.sh
  [ "$status" -eq 1 ]
}

@test "with no arguments it checks the repo's own scripts, new ones too" {
  local repo="$BATS_TEST_TMPDIR/repo" bad='curl http://example.test' file
  mkdir -p "$repo"/{infra/gcp/test,omarchy/{bin,vendor/bin,test},exact-app/scripts,tools/cloud/test,docs}
  for file in infra/gcp/up.sh infra/gcp/test/run.sh omarchy/setup.sh omarchy/bin/no-extension \
    omarchy/vendor/bin/theirs omarchy/test/run.sh exact-app/scripts/check.sh \
    tools/cloud/check.sh tools/cloud/test/run.sh docs/spike.sh; do
    printf '#!/usr/bin/env bash\n%s\n' "$bad" > "$repo/$file"
  done
  printf 'text about: curl\n%s\n' "$bad" > "$repo/omarchy/README.md"
  git -C "$repo" init -q
  git -C "$repo" add .
  printf '#!/bin/sh\n%s\n' "$bad" > "$repo/omarchy/bin/untracked"
  cd "$repo/docs"
  run --separate-stderr "$LINT"
  [ "$status" -eq 1 ]
  [ "$(cut -d: -f1 <<< "$output" | sort)" = "$(printf '%s\n' exact-app/scripts/check.sh infra/gcp/up.sh \
    omarchy/bin/no-extension omarchy/bin/untracked omarchy/setup.sh tools/cloud/check.sh)" ]
}

@test "with no arguments and nothing to check it fails, rather than passing unread" {
  git -C "$BATS_TEST_TMPDIR" init -q
  lint
  [ "$status" -eq 2 ]
  [[ $stderr == *"no scripts"* ]]
}

@test "a script with its own signal traps fails (gate-report.sh before PR 105's HUP fix)" {
  script a.sh <<'SH'
trap 'rm -f "$tmp"' EXIT
trap 'on_cancel 130' INT
trap 'on_cancel 143' TERM
trap - SIGHUP
trap on_cancel 2 15
trap on_cancel PIPE
SH
  lint a.sh
  [ "$status" -eq 1 ]
  [ "$output" = "$(printf 'a.sh:%s: this script traps signals itself, where one is easily missed: use cleanup_on_exit from tools/shell/cleanup.sh (CODING_STANDARDS.md, A cancelled run puts back what it changed)\n' 2 3 4 5 6)" ]
}

@test "an exception needs its reason on the offending line" {
  script a.sh <<'SH'
trap 'closed=yes' INT # shell-lint: allowed, Ctrl-C only closes the tunnel
trap 'closed=yes' INT # shell-lint: allowed
trap 'closed=yes' INT
SH
  lint a.sh
  [ "$status" -eq 1 ]
  [ "$(cut -d: -f1,2 <<< "$output")" = $'a.sh:2\na.sh:3' ]
}

@test "an exception quoted in a string is not an exception" {
  script a.sh <<'SH'
printf '%s' "# shell-lint: allowed, example"; curl "$URL"
SH
  lint a.sh
  [ "$status" -eq 1 ]
}

@test "an empty answer read from a command that may have failed fails (exact-build.sh before PR 98's fix)" {
  script a.sh <<'SH'
if [[ -n $(git -C "$EXACT_DIR" status --porcelain --untracked-files=no) ]]; then exit 1; fi
if [[ -d $root &&
  -z "$(findmnt -rn)" ]]; then rm -rf "$root"; fi
SH
  lint a.sh
  [ "$status" -eq 1 ]
  [ "$output" = "$(printf 'a.sh:%s: a failed command here reads as an empty answer: assign its output first, such as out="$(git status)" || exit 1, then test "$out" (CODING_STANDARDS.md, A failed probe is a failure)\n' 1 3)" ]
}

@test "testing a variable, or comparing a command's answer with a known one, passes" {
  script a.sh <<'SH'
changes="$(git status --porcelain)" || exit 1
if [[ -n $changes || -z "${2:-}" ]]; then exit 1; fi
[ "$(systemctl is-active wayvnc)" = active ]
echo -n "$(date)"
SH
  lint a.sh
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}
