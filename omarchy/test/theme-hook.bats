#!/usr/bin/env bats
# omarchy/hooks/theme-set tells the Writer about a theme switch (#133, decided
# in #122 Q5): one POST /theme/reload, one journal line, no retry. The hook's
# curl is the real one, sent to a throwaway server on a free loopback port
# instead of the Writer's 8787; only logger is a fake.

bats_require_minimum_version 1.5.0
load helpers

# run_hook ARGS...: runs the hook as omarchy-hook does, with a clean
# environment and stderr kept apart.
run_hook() {
  run --separate-stderr env -i HOME="$TEST_HOME" PATH="$STAND_IN_DIR:/usr/bin:/bin" \
    bash "$OMARCHY_DIR/hooks/theme-set" "$@"
}

@test "a 200 logs the theme, the status and the new state_id, and exits 0" {
  serve 200 '{"state": {"theme_version": 2, "state_id": "0f8fad5bd9cb469fa16570867728950e"}, "palette": {}}'

  run_hook nord

  [ "$status" -eq 0 ] || { echo "$stderr" >&2; false; }
  [ "$(cat "$LOGGED")" = "-t uncharted-theme-hook theme=nord status=200 state_id=0f8fad5bd9cb469fa16570867728950e" ]
  [ "$(cat "$REQUESTS")" = "POST /theme/reload" ]
}

@test "a 500 logs the status, asks only once and exits non-zero" {
  serve 500 '{"error": "colors.toml went away"}'

  run_hook nord

  [ "$status" -eq 1 ]
  [ "$(cat "$LOGGED")" = "-t uncharted-theme-hook theme=nord status=500 state_id=none" ]
  [ "$(cat "$REQUESTS")" = "POST /theme/reload" ]
}

@test "a Writer that is down logs curl's error and exits non-zero" {
  run_hook nord

  [ "$status" -eq 1 ]
  grep -qxE -- '-t uncharted-theme-hook theme=nord status="curl 7: .*127\.0\.0\.1.*" state_id=none' "$LOGGED"
  [ "$(wc -l < "$LOGGED")" -eq 1 ]
}

@test "a 200 whose body doesn't arrive within 2 s logs the timeout, asks only once and exits non-zero" {
  serve 200 '{"state": {"state_id": "0f8fad5bd9cb469fa16570867728950e"}}' 10
  local began=$SECONDS

  run_hook nord

  [ "$status" -eq 1 ]
  [ $(( SECONDS - began )) -lt 5 ]
  grep -qxE -- '-t uncharted-theme-hook theme=nord status="curl 28: .* after 2[0-9]{3} .*" state_id=none' "$LOGGED"
  [ "$(cat "$REQUESTS")" = "POST /theme/reload" ]
}

@test "with no theme argument it logs the current theme" {
  serve 200 '{"state": {"state_id": "0f8fad5bd9cb469fa16570867728950e"}}'
  mkdir -p "$TEST_HOME/.local/state/omarchy/current"
  echo gruvbox > "$TEST_HOME/.local/state/omarchy/current/theme.name"

  run_hook

  [ "$status" -eq 0 ]
  [ "$(cat "$LOGGED")" = "-t uncharted-theme-hook theme=gruvbox status=200 state_id=0f8fad5bd9cb469fa16570867728950e" ]
}

@test "a 200 whose body isn't the Writer's JSON still exits 0, with no state_id" {
  serve 200 'hello'

  run_hook nord

  [ "$status" -eq 0 ]
  [ "$(cat "$LOGGED")" = "-t uncharted-theme-hook theme=nord status=200 state_id=none" ]
}
