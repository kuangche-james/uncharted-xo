#!/usr/bin/env bash
# cloudshell-vnc.sh [--workbench] [--restore-test]: the owner runs this in Google Cloud Shell,
# which has no VNC client, to see the omarchy-exact-poc desktop in the browser,
# or omarchy-restore-test's with --restore-test.
# It serves a noVNC viewer through websockify on Cloud Shell's port 6080, for
# Web Preview, then runs vnc.sh's IAP tunnel in the foreground until Ctrl-C.
# websockify carries the viewer's WebSocket to the tunnel's 127.0.0.1:5900.
# Web Preview reaches ports 2000-65000 over HTTPS, for the owner's account only.
# Background: issues #47, #49.
set -euo pipefail
# fetch runs in $(...), which drops set -e unless told to keep it.
shopt -s inherit_errexit

GCP_DIR="$(cd "$(dirname "$0")" && pwd)"
PORT=6080
USAGE="Usage: cloudshell-vnc.sh [--workbench] [--restore-test]"
# Only the tests set this: the Python that runs websockify.
PYTHON="${CLOUDSHELL_VNC_PYTHON:-python3}"
# shellcheck source=/dev/null # novnc.pin: four NOVNC_/WEBSOCKIFY_ variables
source "$GCP_DIR/novnc.pin"

say() { printf '  %s\n' "$1"; }
# fail "..." prints why the run stopped and exits non-zero.
fail() { printf '  ✗ %s\n' "$1" >&2; exit 1; }

workbench=no
vm=omarchy-exact-poc
for arg in "$@"; do
  case "$arg" in
    --workbench) workbench=yes ;;
    --restore-test) vm=omarchy-restore-test ;; # vnc.sh picks it too
    *) fail "$USAGE" ;;
  esac
done

[[ -n "${WEB_HOST:-}" ]] || fail "WEB_HOST is not set, so this isn't Cloud Shell. On your own machine, run infra/gcp/vnc.sh and point a VNC client at 127.0.0.1:5900."

# A download's folder is named by its pinned SHA256, so a bumped pin downloads
# again and a folder only exists once its file matched the pin. The scratch
# folder sits in the cache, so a checked download moves in with one rename
# that an interrupted run can't leave half done.
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/uncharted-xo"
mkdir -p "$CACHE"
# One run at a time: a second run could take the first one's websockify for
# its own, or race it into the cache. The lock goes when this script exits.
exec 9> "$CACHE/run.lock"
flock -n 9 || fail "Another cloudshell-vnc.sh is already running in this Cloud Shell. Use its tab, or close it (Ctrl-C) and rerun."
tmp=$(mktemp -d -p "$CACHE" .run-XXXXXX)
websockify_pid=""
# shellcheck disable=SC2329 # run by the EXIT trap
cleanup() {
  if [[ -n "$websockify_pid" ]]; then
    kill "$websockify_pid" 2>/dev/null || true
    wait "$websockify_pid" 2>/dev/null || true
  fi
  rm -rf "$tmp"
}
trap cleanup EXIT

# fetch NAME URL SHA256: prints the folder holding NAME's unpacked download
# (a .tgz, or a wheel, which is a zip), downloading and checking it first if
# the cache doesn't have it.
fetch() {
  local name="$1" url="$2" sha="$3" dir
  dir="$CACHE/$name-$sha"
  if [[ ! -d "$dir" ]]; then
    curl -fsSL --max-time 120 -o "$tmp/$name" "$url" || fail "Couldn't download $name from $url."
    sha256sum --status -c <<< "$sha  $tmp/$name" ||
      fail "The $name download's SHA256 differs from novnc.pin, so it wasn't used: $url"
    mkdir "$tmp/$name.d"
    case "$url" in
      *.whl) python3 -m zipfile -e "$tmp/$name" "$tmp/$name.d" ;;
      *) tar -xzf "$tmp/$name" -C "$tmp/$name.d" ;;
    esac || fail "Couldn't unpack the $name download from $url."
    # Another run may have moved its copy in first; either copy matched the pin.
    mv -T "$tmp/$name.d" "$dir" 2>/dev/null || [[ -d "$dir" ]] ||
      fail "Couldn't move the $name download into $dir."
  fi
  printf '%s\n' "$dir"
}

# listening PORT: whether something accepts connections on 127.0.0.1:PORT.
listening() { (exec 3<> "/dev/tcp/127.0.0.1/$1") 2> /dev/null; }

# Both ports must be free, so the viewer can only ever reach this run's own
# websockify and, through it, this run's own tunnel.
if listening 5900; then
  fail "Something in Cloud Shell already listens on 127.0.0.1:5900, likely a tunnel from an earlier run. Close it (Ctrl-C in its tab), then rerun."
fi
if [[ "$workbench" == yes ]] && listening 2718; then
  fail "Something in Cloud Shell already listens on 127.0.0.1:2718, so the Workbench address would reach it instead of the VM. Stop it, then rerun."
fi
if listening "$PORT"; then
  fail "Something in Cloud Shell already listens on 127.0.0.1:$PORT. If it's a websockify an earlier run left behind, stop it with: pkill -f 'websockify --web $CACHE/' and rerun."
fi

novnc=$(fetch novnc "$NOVNC_URL" "$NOVNC_SHA256")
websockify=$(fetch websockify "$WEBSOCKIFY_URL" "$WEBSOCKIFY_SHA256")

# The page Web Preview opens (/) is our viewer, beside the library it imports.
web="$tmp/web"
mkdir "$web"
ln -s "$novnc/package/core" "$novnc/package/vendor" "$web/"
# The page names the VM it shows.
sed "s/omarchy-exact-poc/$vm/g" "$GCP_DIR/cloudshell-vnc.html" > "$web/index.html"

log="$tmp/websockify.log"
PYTHONPATH="$websockify" "$PYTHON" -m websockify --web "$web" \
  "127.0.0.1:$PORT" 127.0.0.1:5900 > "$log" 2>&1 9>&- &
websockify_pid=$!
# Wait up to 10 s for websockify to listen; port 6080 was free, so whatever
# listens now is this run's websockify.
deadline=$((SECONDS + 10))
while ((SECONDS < deadline)); do
  if ! kill -0 "$websockify_pid" 2> /dev/null; then
    websockify_pid=""
    cat "$log" >&2
    fail "websockify didn't start (its output is above), so no tunnel was opened."
  fi
  listening "$PORT" && break
  sleep 0.2
done
if ! listening "$PORT"; then
  cat "$log" >&2
  fail "websockify didn't listen on 127.0.0.1:$PORT within 10 seconds (its output is above), so no tunnel was opened."
fi

say "Once the tunnel is up, open the desktop with Web Preview on port $PORT:"
say "  https://$PORT-$WEB_HOST/"
if [[ "$workbench" == yes ]]; then
  say "and the Workbench with Web Preview on port 2718:"
  say "  https://2718-$WEB_HOST/"
fi
say "(vnc.sh's 127.0.0.1 addresses below are inside Cloud Shell.)"

# Ctrl-C belongs to vnc.sh, which closes the tunnel cleanly. A trap, not an
# ignored signal: vnc.sh can't catch a signal its parent ignored.
trap ':' INT # shell-lint: allowed, leaves Ctrl-C to vnc.sh and cleans nothing up
"$GCP_DIR/vnc.sh" "$@"
