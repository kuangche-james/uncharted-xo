# shellcheck shell=bash
# Shared bats helpers for omarchy tests.
#
# Each test gets a throwaway $HOME laid out the way the VM's `arch` user is:
# the vendored themes in ~/.config/omarchy/themes/ and OMARCHY_PATH unset.
# The stand-ins listed in omarchy/stand-ins are links to `true` in a directory
# on PATH, as setup.sh makes them in /usr/local/bin.

TEST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OMARCHY_DIR="$(dirname "$TEST_DIR")"
VENDOR_DIR="$OMARCHY_DIR/vendor"

setup() {
  TEST_HOME="$(mktemp -d)"
  mkdir -p "$TEST_HOME/.config/omarchy/themes"
  cp -R "$VENDOR_DIR/themes/." "$TEST_HOME/.config/omarchy/themes/"

  STAND_IN_DIR="$TEST_HOME/stand-ins"
  mkdir -p "$STAND_IN_DIR"
  local name
  while IFS= read -r name; do
    [[ -z $name || $name == \#* ]] && continue
    ln -s /usr/bin/true "$STAND_IN_DIR/$name"
  done < "$OMARCHY_DIR/stand-ins"
}

teardown() {
  rm -rf "$TEST_HOME"
}

# theme_set NAME: runs the vendored omarchy-theme-set as a script caller would,
# with a clean environment, OMARCHY_THEME_WAIT=1 and stderr kept apart.
theme_set() {
  run --separate-stderr env -i \
    HOME="$TEST_HOME" \
    PATH="$VENDOR_DIR/bin:$STAND_IN_DIR:/usr/bin:/bin" \
    OMARCHY_THEME_WAIT=1 \
    "$VENDOR_DIR/bin/omarchy-theme-set" "$@"
}
