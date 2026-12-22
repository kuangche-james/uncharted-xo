#!/usr/bin/env bats
# The vendored Omarchy theme engine runs on Omarchy-Lite (#45; #31, #35).

bats_require_minimum_version 1.5.0
load helpers

# The engine's state folder, relative to $HOME.
STATE_REL=".local/state/omarchy/current"

@test "switching theme stages colors.toml and writes theme.name" {
  theme_set tokyo-night

  [ "$status" -eq 0 ]
  [ "$(cat "$TEST_HOME/$STATE_REL/theme.name")" = "tokyo-night" ]
  grep -q '^background = "#1a1b26"$' "$TEST_HOME/$STATE_REL/theme/colors.toml"
}

@test "the theme-set hook at its exact path runs with the theme name" {
  mkdir -p "$TEST_HOME/.config/omarchy/hooks"
  # shellcheck disable=SC2016 # expanded by the hook, not here
  printf '%s\n' 'printf "%s" "$1" > "$HOME/hook-ran"' > "$TEST_HOME/.config/omarchy/hooks/theme-set"

  theme_set nord

  [ "$status" -eq 0 ]
  [ "$(cat "$TEST_HOME/hook-ran")" = "nord" ]
}

# install_hook: our hook where setup.sh puts it.
install_hook() {
  install -D -m 755 "$OMARCHY_DIR/hooks/theme-set" "$TEST_HOME/.config/omarchy/hooks/theme-set"
}

@test "a theme switch runs our hook, which asks the Writer once to reload the new theme" {
  install_hook
  serve 200 '{"state": {"theme_version": 2, "state_id": "0f8fad5bd9cb469fa16570867728950e"}, "palette": {}}'

  theme_set nord

  [ "$status" -eq 0 ]
  [ "$(cat "$REQUESTS")" = "POST /theme/reload" ]
  [ "$(cat "$LOGGED")" = "-t uncharted-theme-hook theme=nord status=200 state_id=0f8fad5bd9cb469fa16570867728950e" ]
}

@test "with no Writer yet, as at first boot, a theme switch still succeeds and the hook logs why" {
  install_hook

  theme_set tokyo-night

  [ "$status" -eq 0 ]
  [ "$(cat "$TEST_HOME/$STATE_REL/theme.name")" = tokyo-night ]
  grep -qE 'theme=tokyo-night status="curl 7: .*" state_id=none' "$LOGGED"
}

@test "with the stand-ins on PATH, no Omarchy command is missing" {
  theme_set tokyo-night

  [ "$status" -eq 0 ]
  if grep -F 'command not found' <<< "$stderr"; then
    echo "add each command above to omarchy/stand-ins" >&2
    false
  fi
}

@test "every vendored theme switches cleanly and stages its own colors.toml" {
  local dir name
  for dir in "$VENDOR_DIR"/themes/*/; do
    name="$(basename "$dir")"
    theme_set "$name"

    [ "$status" -eq 0 ] || { echo "$name: exit $status: $stderr" >&2; false; }
    [ -z "$stderr" ] || { echo "$name: stderr: $stderr" >&2; false; }
    [ "$(cat "$TEST_HOME/$STATE_REL/theme.name")" = "$name" ]
    cmp "$dir/colors.toml" "$TEST_HOME/$STATE_REL/theme/colors.toml"
  done
}

# OMARCHY_THEME_HEADLESS=1 (or OMARCHY_THEME_OFFLINE=1) skips the theme-set
# hook, so the Surfaces would never reload. Our files must never name either.
# omarchy/vendor/ only reads them, omarchy/test/ is this check, and Markdown
# states the rule.
@test "nothing under omarchy/ sets OMARCHY_THEME_HEADLESS or OMARCHY_THEME_OFFLINE" {
  run bash -c 'find "$1" \( -path "$1/vendor" -o -path "$1/test" \) -prune \
    -o -type f ! -name "*.md" -exec grep -nHE "OMARCHY_THEME_(HEADLESS|OFFLINE)" {} +' _ "$OMARCHY_DIR"

  [ -z "$output" ] || { echo "$output" >&2; false; }
}
