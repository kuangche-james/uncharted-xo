#!/usr/bin/env bats
# Each @test runs in a subshell of its own, so a test's `export FAKE_…` is meant to stay local.
# shellcheck disable=SC2030,SC2031
# omarchy/exact-build.sh, setup.sh's exact step as arch (#90; decided in #81
# Q1-Q4): Exact at exact.pin in ~/exact, `exact setup`, the production build
# copied to ~/.local/lib/exact-app/, then the dev build. git and bun are fakes
# on PATH, so nothing here builds or touches the network.

bats_require_minimum_version 1.5.0

BUILD="$BATS_TEST_DIRNAME/../exact-build.sh"
PIN="$BATS_TEST_DIRNAME/../../exact-app/exact.pin"

setup() {
  WORK="$(mktemp -d)"
  export FAKE_CALLS="$WORK/calls" FAKE_STATE="$WORK/state" FAKE_TARGET="$WORK/target/host-dev"
  export HOME="$WORK/home"
  mkdir -p "$WORK/bin" "$FAKE_STATE" "$FAKE_TARGET" "$HOME"
  : > "$FAKE_CALLS"
  # git: `fetch … <repo> <sha>` remembers the SHA, `checkout -q --detach
  # FETCH_HEAD` (and no other checkout) moves HEAD to it, and `rev-parse HEAD`
  # gives HEAD back, unless FAKE_HEAD says the checkout ended up somewhere
  # else. FAKE_DIRTY names a locally changed file; FAKE_STATUS_FAILS makes
  # `status` fail.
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
  checkout)
    [[ "${args[*]}" == "checkout -q --detach FETCH_HEAD" ]] || exit 1
    cp "$FAKE_STATE/fetched" "$FAKE_STATE/checked-out" ;;
  status)
    [[ -n ${FAKE_STATUS_FAILS:-} ]] && exit 128
    [[ -n ${FAKE_DIRTY:-} ]] && printf ' M %s\n' "$FAKE_DIRTY" ;;
  init) mkdir -p .git ;;
esac
exit 0
FAKE
  # bun: `exact.mjs linux` builds as Exact's build-linux.mjs does at the pin:
  # the binary and its desktop entry in target/host-dev/, their paths as the
  # last two lines of stdout. The binary holds the trust it was built with. Each
  # call is logged with its folder, trust and EXACT. FAKE_NO_BINARY makes the
  # build exit 0 without printing the two paths; FAKE_EXEC is the entry's Exec=
  # value in place of the binary's path.
  cat > "$WORK/bin/bun" <<'FAKE'
#!/usr/bin/env bash
printf '%s\n' "bun $* (in $PWD, trust ${EXACT_UPDATE_TRUST:-development}, EXACT=${EXACT:-})" >> "$FAKE_CALLS"
if [[ "$*" == "exact.mjs linux" ]]; then
  bin="$FAKE_TARGET/exact-app-linux"
  printf '%s\n' "${EXACT_UPDATE_TRUST:-development}" > "$bin"
  chmod +x "$bin"
  exec_value="$bin"
  [[ -n ${FAKE_EXEC:-} ]] && exec_value="$FAKE_EXEC"
  printf '[Desktop Entry]\nType=Application\nName=Taipei Pulse\nExec=%s\nPath=%s\n' "$exec_value" "$PWD" \
    > "$FAKE_TARGET/tw.uncharted.taipeipulse.desktop"
  echo "Compiling exact-app-linux"
  [[ -n ${FAKE_NO_BINARY:-} ]] && exit 0
  echo "$bin"
  echo "$FAKE_TARGET/tw.uncharted.taipeipulse.desktop"
fi
exit 0
FAKE
  chmod +x "$WORK/bin/"*
  export PATH="$WORK/bin:$PATH"
}

teardown() {
  rm -rf "$WORK"
}

pin_sha() {
  # shellcheck source=/dev/null # exact.pin
  (source "$PIN" && echo "$EXACT_SHA")
}

pin_repo() {
  # shellcheck source=/dev/null # exact.pin
  (source "$PIN" && echo "$EXACT_REPO")
}

@test "with no ~/exact, it makes a checkout of exact.pin's repo at the pinned SHA" {
  run bash "$BUILD"

  [ "$status" -eq 0 ] || { echo "$output"; false; }
  grep -qxF "git -C $HOME/exact fetch --depth 1 $(pin_repo) $(pin_sha)" "$FAKE_CALLS"
  [ "$(cat "$FAKE_STATE/checked-out")" = "$(pin_sha)" ]
}

@test "a new checkout gets exact.pin's repo as origin, the remote check.sh fetches from" {
  run bash "$BUILD"

  [ "$status" -eq 0 ] || { echo "$output"; false; }
  grep -qxF "git -C $HOME/exact remote add origin $(pin_repo)" "$FAKE_CALLS"
}

@test "with ~/exact at another commit, it moves that checkout to the pin" {
  mkdir -p "$HOME/exact/.git"
  echo 0000000000000000000000000000000000000000 > "$FAKE_STATE/checked-out"

  run bash "$BUILD"

  [ "$status" -eq 0 ] || { echo "$output"; false; }
  run ! grep -qE '^git .*(init|remote add)' "$FAKE_CALLS"
  grep -qxF "git -C $HOME/exact fetch --depth 1 $(pin_repo) $(pin_sha)" "$FAKE_CALLS"
  [ "$(cat "$FAKE_STATE/checked-out")" = "$(pin_sha)" ]
}

@test "with local changes to Exact's files, it names them and builds nothing" {
  export FAKE_DIRTY=scripts/exact.mjs

  run bash "$BUILD"

  [ "$status" -ne 0 ]
  [[ $output == *"local changes"* && $output == *"scripts/exact.mjs"* ]]
  run ! grep -q '^bun ' "$FAKE_CALLS"
}

@test "after the checkout, it runs exact setup in it" {
  run bash "$BUILD"

  [ "$status" -eq 0 ] || { echo "$output"; false; }
  grep -qxF "bun scripts/exact.mjs setup (in $HOME/exact, trust development, EXACT=)" "$FAKE_CALLS"
  [ "$(grep -nF ' checkout ' "$FAKE_CALLS" | cut -d: -f1)" -lt \
    "$(grep -nF 'exact.mjs setup' "$FAKE_CALLS" | cut -d: -f1)" ]
}

@test "it copies the production build and its desktop entry to ~/.local/lib/exact-app, Exec pointing at the copy" {
  local app lib="$HOME/.local/lib/exact-app"
  app="$(cd "$BATS_TEST_DIRNAME/../../exact-app" && pwd)"

  run bash "$BUILD"

  [ "$status" -eq 0 ] || { echo "$output"; false; }
  grep -qxF "bun exact.mjs linux (in $app, trust production, EXACT=$HOME/exact)" "$FAKE_CALLS"
  [ -x "$lib/exact-app" ]
  [ "$(cat "$lib/exact-app")" = production ]
  grep -qxF "Exec=$lib/exact-app" "$lib/tw.uncharted.taipeipulse.desktop"
  grep -qxF "Path=$app" "$lib/tw.uncharted.taipeipulse.desktop"
}

@test "after the copy, it makes the dev build, which stays in target/host-dev" {
  run bash "$BUILD"

  [ "$status" -eq 0 ] || { echo "$output"; false; }
  [ "$(grep -cF 'bun exact.mjs linux' "$FAKE_CALLS")" -eq 2 ]
  [[ $(grep -F 'bun exact.mjs linux' "$FAKE_CALLS" | tail -n1) == *"trust development"* ]]
  [ "$(cat "$FAKE_TARGET/exact-app-linux")" = development ]
  [ "$(cat "$HOME/.local/lib/exact-app/exact-app")" = production ]
}

@test "a production build that names no binary fails before the dev build" {
  export FAKE_NO_BINARY=1

  run bash "$BUILD"

  [ "$status" -ne 0 ]
  [[ $output == *"did not end with its binary"* ]]
  [ "$(grep -cF 'bun exact.mjs linux' "$FAKE_CALLS")" -eq 1 ]
  [ ! -e "$HOME/.local/lib/exact-app/exact-app" ]
}

@test "a desktop entry whose Exec= doesn't name the built binary fails rather than launch the dev build" {
  export FAKE_EXEC='"/elsewhere/exact-app-linux" %U'

  run bash "$BUILD"

  [ "$status" -ne 0 ]
  [[ $output == *"Exec="* ]]
  [ "$(grep -cF 'bun exact.mjs linux' "$FAKE_CALLS")" -eq 1 ]
  [ ! -e "$HOME/.local/lib/exact-app/tw.uncharted.taipeipulse.desktop" ]
}

@test "an existing checkout fetches from exact.pin's repo and leaves its remotes alone" {
  mkdir -p "$HOME/exact/.git"

  run bash "$BUILD"

  [ "$status" -eq 0 ] || { echo "$output"; false; }
  grep -qxF "git -C $HOME/exact fetch --depth 1 $(pin_repo) $(pin_sha)" "$FAKE_CALLS"
  run ! grep -qE '^git .* remote ' "$FAKE_CALLS"
}

@test "a rerun whose production build is unchanged leaves the copies alone" {
  local lib="$HOME/.local/lib/exact-app" before
  run bash "$BUILD"
  [ "$status" -eq 0 ] || { echo "$output"; false; }
  before="$(find "$lib" -type f -printf '%p %T@ %i\n' | sort)"

  run bash "$BUILD"

  [ "$status" -eq 0 ] || { echo "$output"; false; }
  [ "$(find "$lib" -type f -printf '%p %T@ %i\n' | sort)" = "$before" ]
}

@test "a checkout that doesn't end at the pin fails before exact setup" {
  export FAKE_HEAD=1111111111111111111111111111111111111111

  run bash "$BUILD"

  [ "$status" -ne 0 ]
  [[ $output == *"not at exact.pin"* ]]
  run ! grep -q '^bun ' "$FAKE_CALLS"
}

@test "with ~/exact a linked worktree (.git a file), it reuses that checkout" {
  mkdir -p "$HOME/exact"
  echo 'gitdir: /elsewhere/.git/worktrees/exact' > "$HOME/exact/.git"

  run bash "$BUILD"

  [ "$status" -eq 0 ] || { echo "$output"; false; }
  run ! grep -qE '^git .*(init|remote add)' "$FAKE_CALLS"
}

@test "if git can't say whether Exact has local changes, it builds nothing" {
  export FAKE_STATUS_FAILS=1

  run bash "$BUILD"

  [ "$status" -ne 0 ]
  run ! grep -q '^bun ' "$FAKE_CALLS"
}
