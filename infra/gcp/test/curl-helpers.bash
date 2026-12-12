# shellcheck shell=bash
# Shared bats helpers for tests that run against the fake curl (curl-bin/curl):
# builder-startup.bats, check-pin.bats and cloudshell-vnc.bats. No test reaches
# the network.
#
# serve URL FILE  makes the fake curl answer GET/HEAD URL with FILE's bytes;
#                 any URL not served answers 404.
# go_offline      makes every request fail as if DNS were down.
# put_body URL    prints the body last PUT to URL.

TEST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC2034 # used by the .bats files
GCP_DIR="$(dirname "$TEST_DIR")"

setup_fake_curl() {
  FAKE_CURL_DIR="$(mktemp -d)"
  export FAKE_CURL_DIR
  mkdir -p "$FAKE_CURL_DIR/www" "$FAKE_CURL_DIR/put"
  : > "$FAKE_CURL_DIR/calls.log"
  PATH="$TEST_DIR/curl-bin:$PATH"
}

teardown_fake_curl() { rm -rf "$FAKE_CURL_DIR"; }

serve() {
  local path="${1#*://}"
  mkdir -p "$(dirname "$FAKE_CURL_DIR/www/$path")"
  cp "$2" "$FAKE_CURL_DIR/www/$path"
}

go_offline() { : > "$FAKE_CURL_DIR/offline"; }

put_body() {
  local path="${1#*://}"
  cat "$FAKE_CURL_DIR/put/$path" 2>/dev/null
}
