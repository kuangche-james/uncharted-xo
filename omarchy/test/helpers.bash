# shellcheck shell=bash
# Shared bats helpers for omarchy tests.
#
# Each test gets a throwaway $HOME laid out the way the VM's `arch` user is:
# the vendored themes in ~/.config/omarchy/themes/ and OMARCHY_PATH unset.
# The stand-ins listed in omarchy/stand-ins are links to `true` in a directory
# on PATH, as setup.sh makes them in /usr/local/bin.
#
# The same directory holds the theme-set hook's two commands (#133): a curl
# that runs the real one, with the Writer's 127.0.0.1:8787 sent to the test
# server's port, and a logger that appends its arguments to $LOGGED, one line
# per call. Until a test calls `serve`, the Writer is down.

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

  LOGGED="$TEST_HOME/logged"
  REQUESTS="$TEST_HOME/requests"
  printf '#!/usr/bin/env bash\nprintf "%%s\\n" "$*" >> %q\n' "$LOGGED" > "$STAND_IN_DIR/logger"
  chmod +x "$STAND_IN_DIR/logger"
  # Nothing listens on loopback port 1, so it refuses, as 8787 does with no
  # Writer.
  writer_port 1
}

teardown() {
  [ -z "${SERVER_PID:-}" ] || kill "$SERVER_PID" 2>/dev/null || true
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

# writer_port PORT: sends the hook's calls to 127.0.0.1:8787 to PORT instead.
writer_port() {
  printf '#!/usr/bin/env bash\nexec /usr/bin/curl --connect-to 127.0.0.1:8787:127.0.0.1:%s "$@"\n' \
    "$1" > "$STAND_IN_DIR/curl"
  chmod +x "$STAND_IN_DIR/curl"
}

# serve STATUS BODY [DELAY]: a stand-in Writer that answers every POST with
# STATUS at once and BODY after DELAY seconds, and appends each request line
# to $REQUESTS.
serve() {
  python3 - "$TEST_HOME/port" "$REQUESTS" "$@" 3>&- <<'PY' &
import sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer

port_file, requests, status, body = sys.argv[1:5]
delay = float(sys.argv[5]) if len(sys.argv) > 5 else 0


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        with open(requests, "a") as log:
            print(self.command, self.path, file=log)
        self.send_response(int(status))
        self.send_header("Content-Length", str(len(body.encode())))
        self.end_headers()
        time.sleep(delay)
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


server = HTTPServer(("127.0.0.1", 0), Handler)
with open(port_file, "w") as out:
    print(server.server_port, file=out)
server.serve_forever()
PY
  SERVER_PID=$!
  local deadline=$(( SECONDS + 10 ))
  until [ -s "$TEST_HOME/port" ]; do
    [ "$SECONDS" -lt "$deadline" ] || { echo "the test server didn't start in 10 s" >&2; return 1; }
    sleep 0.05
  done
  writer_port "$(cat "$TEST_HOME/port")"
}
