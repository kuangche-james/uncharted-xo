#!/usr/bin/env bats
# cloudshell-vnc.sh: in Cloud Shell, serves noVNC through websockify on port
# 6080 for Web Preview, then runs the real vnc.sh tunnel (#49). gcloud, curl
# and the Python that runs websockify are faked; vnc.sh is the real one.

bats_require_minimum_version 1.5.0
load helpers
load curl-helpers

P=--project=uncharted-xo
Z=--zone=us-central1-a
VM=omarchy-exact-poc
WEB=cs-123-default.cs-asia-east1-jnrc.cloudshell.dev

STATUS=(compute instances list "$P" --zones=us-central1-a "--filter=name=$VM" "--format=value(status)")
TUNNEL=(compute ssh "arch@$VM" "$P" "$Z" --tunnel-through-iap --
  -N -o ExitOnForwardFailure=yes -L 127.0.0.1:5900:127.0.0.1:5900)

NOVNC_URL=https://registry.test/novnc-9.9.9.tgz
WEBSOCKIFY_URL=https://pypi.test/websockify-9.9.9-py3-none-any.whl

# A tiny noVNC package tarball and websockify wheel, laid out like the real
# ones, made once per file.
setup_file() {
  FIXTURE="$(mktemp -d)"
  export FIXTURE
  mkdir -p "$FIXTURE/novnc/package/core" "$FIXTURE/novnc/package/vendor/pako" "$FIXTURE/ws/websockify"
  printf 'export default class RFB {}\n' > "$FIXTURE/novnc/package/core/rfb.js"
  printf '' > "$FIXTURE/novnc/package/vendor/pako/README.md"
  tar -czf "$FIXTURE/novnc.tgz" -C "$FIXTURE/novnc" package
  printf '' > "$FIXTURE/ws/websockify/__init__.py"
  (cd "$FIXTURE/ws" && python3 -m zipfile -c "$FIXTURE/websockify.whl" websockify)
}

teardown_file() { rm -rf "$FIXTURE"; }

# A copy of infra/gcp with a pin for the fixtures, a HOME for the cache, the
# Cloud Shell WEB_HOST, and a fake Python that records how websockify was
# started and then runs until killed. Sets SCRIPT.
setup() {
  setup_fake_gcloud
  setup_fake_curl
  local dir="$BATS_TEST_TMPDIR/gcp"
  mkdir -p "$dir"
  cp "$GCP_DIR/cloudshell-vnc.sh" "$GCP_DIR/cloudshell-vnc.html" "$GCP_DIR/vnc.sh" "$dir/"
  {
    printf 'NOVNC_URL=%s\nNOVNC_SHA256=%s\n' "$NOVNC_URL" "$(sha256sum "$FIXTURE/novnc.tgz" | cut -d' ' -f1)"
    printf 'WEBSOCKIFY_URL=%s\nWEBSOCKIFY_SHA256=%s\n' "$WEBSOCKIFY_URL" "$(sha256sum "$FIXTURE/websockify.whl" | cut -d' ' -f1)"
  } > "$dir/novnc.pin"
  SCRIPT="$dir/cloudshell-vnc.sh"
  serve "$NOVNC_URL" "$FIXTURE/novnc.tgz"
  serve "$WEBSOCKIFY_URL" "$FIXTURE/websockify.whl"
  export HOME="$BATS_TEST_TMPDIR/home"
  mkdir -p "$HOME"
  unset XDG_CACHE_HOME
  export WEB_HOST="$WEB"
  RECORD="$BATS_TEST_TMPDIR/websockify"
  export RECORD
  given_python "$LISTEN_6080"
}

# A stand-in for a running websockify: listens on 6080 until killed.
LISTEN_6080='exec python3 -c "import socket, time; s = socket.socket(); s.bind((\"127.0.0.1\", 6080)); s.listen(); time.sleep(60)"'

# occupy PORT: something else listens on 127.0.0.1:PORT for this test.
occupy() {
  python3 -c "import socket, time; s = socket.socket(); s.bind(('127.0.0.1', $1)); s.listen(); time.sleep(60)" &
  OCCUPIER=$!
  local i
  for (( i = 0; i < 50; i++ )); do
    (exec 3<> "/dev/tcp/127.0.0.1/$1") 2> /dev/null && return
    sleep 0.1
  done
  return 1
}

teardown() {
  # A websockify the script left running would outlive the test.
  local pid
  pid="$(cat "$RECORD.pid" 2>/dev/null)" || pid=""
  if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
    kill "$pid"
    printf 'websockify (pid %s) was still running\n' "$pid" >&2
    LEFT_RUNNING=yes
  fi
  [[ -n "${OCCUPIER:-}" ]] && kill "$OCCUPIER" 2> /dev/null
  teardown_fake_curl
  # Its failure (an undeclared gcloud command) must survive the check below.
  teardown_fake_gcloud || return
  [[ -z "${LEFT_RUNNING:-}" ]]
}

# given_python BODY: the fake Python records its arguments, PYTHONPATH, its
# pid (which BODY keeps by exec) and a listing of the folder it was given to serve (--web, its 4th
# argument; the script deletes it on exit), then runs BODY.
given_python() {
  local fake="$BATS_TEST_TMPDIR/python"
  cat > "$fake" <<FAKE
#!/usr/bin/env bash
printf '%s\n' "\$*" > "\$RECORD.args"
printf '%s\n' "\$PYTHONPATH" > "\$RECORD.pythonpath"
printf '%s\n' "\$\$" > "\$RECORD.pid"
cp "\$4/index.html" "\$RECORD.index.html"
(cd "\$4" && find -L . -type f | sort) > "\$RECORD.web"
$1
FAKE
  chmod +x "$fake"
  export CLOUDSHELL_VNC_PYTHON="$fake"
}

run_script() { run --separate-stderr "$SCRIPT" "$@"; }

websockify_stopped() {
  local pid
  pid="$(cat "$RECORD.pid")"
  ! kill -0 "$pid" 2>/dev/null
}

@test "serves the viewer on 6080, opens the tunnel, and stops websockify afterwards" {
  expect_gcloud --stdout RUNNING -- "${STATUS[@]}"
  expect_gcloud -- "${TUNNEL[@]}"

  run_script

  [ "$status" -eq 0 ]
  calls_in_order STATUS TUNNEL
  read -r -a args < "$RECORD.args"
  [ "${args[0]}" = -m ] && [ "${args[1]}" = websockify ] && [ "${args[2]}" = --web ]
  [ "${args[*]:4}" = "127.0.0.1:6080 127.0.0.1:5900" ]
  cmp "$RECORD.index.html" "$GCP_DIR/cloudshell-vnc.html"
  grep -qx ./core/rfb.js "$RECORD.web"
  grep -qx ./vendor/pako/README.md "$RECORD.web"
  [ -f "$(cat "$RECORD.pythonpath")/websockify/__init__.py" ]
  [[ "$output" == *"https://6080-$WEB/"* ]]
  [[ "$output" != *"2718"* ]]
  websockify_stopped
}

@test "a second run reuses the downloads" {
  expect_gcloud --stdout RUNNING -- "${STATUS[@]}"
  expect_gcloud -- "${TUNNEL[@]}"
  run_script
  [ "$status" -eq 0 ]
  : > "$FAKE_CURL_DIR/calls.log"

  run_script

  [ "$status" -eq 0 ]
  [ ! -s "$FAKE_CURL_DIR/calls.log" ]
}

@test "--workbench also tunnels 2718 and gives its Web Preview address" {
  expect_gcloud --stdout RUNNING -- "${STATUS[@]}"
  expect_gcloud -- "${TUNNEL[@]}" -L 127.0.0.1:2718:127.0.0.1:2718

  run_script --workbench

  [ "$status" -eq 0 ]
  [[ "$output" == *"https://2718-$WEB/"* ]]
}

@test "--restore-test reaches vnc.sh, which tunnels to the restore test's VM (#187)" {
  local test_vm=omarchy-restore-test
  expect_gcloud --stdout RUNNING -- "${STATUS[@]/$VM/$test_vm}"
  expect_gcloud -- "${TUNNEL[@]/$VM/$test_vm}"

  run_script --restore-test

  [ "$status" -eq 0 ]
  grep -q "Connected to $test_vm" "$RECORD.index.html"
  ! grep -q "$VM" "$RECORD.index.html"
}

@test "when vnc.sh refuses, fails with its reason and stops websockify" {
  expect_gcloud --stdout TERMINATED -- "${STATUS[@]}"

  run_script

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"$VM is TERMINATED"* ]]
  websockify_stopped
}

@test "refuses outside Cloud Shell and points to vnc.sh" {
  unset WEB_HOST

  run_script

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"Cloud Shell"* ]]
  [[ "$stderr" == *"infra/gcp/vnc.sh"* ]]
  [ ! -s "$FAKE_CURL_DIR/calls.log" ]
  [ "$(gcloud_calls)" = "" ]
}

@test "refuses an unknown argument before downloading anything" {
  run_script --wrokbench

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"Usage: cloudshell-vnc.sh [--workbench]"* ]]
  [ ! -s "$FAKE_CURL_DIR/calls.log" ]
  [ "$(gcloud_calls)" = "" ]
}

@test "a download whose SHA256 differs from the pin is refused, kept nowhere, and nothing starts" {
  serve "$WEBSOCKIFY_URL" "$FIXTURE/novnc.tgz"

  run_script

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"websockify"* ]]
  [[ "$stderr" == *"SHA256"* ]]
  [ ! -e "$RECORD.args" ]
  [ "$(gcloud_calls)" = "" ]
  [ -z "$(find "$HOME/.cache" -path '*websockify*' -print -quit 2>/dev/null)" ]
}

@test "a failed download stops the run before the tunnel" {
  go_offline

  run_script

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"$NOVNC_URL"* ]]
  [ "$(gcloud_calls)" = "" ]
}

@test "when websockify exits at start, shows its output and opens no tunnel" {
  given_python 'echo "OSError: [Errno 98] Address already in use" >&2; exit 1'

  run_script

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"Address already in use"* ]]
  [ "$(gcloud_calls)" = "" ]
}

@test "a download that matches the pin but won't unpack is not cached, and nothing starts" {
  printf 'not a gzip file\n' > "$BATS_TEST_TMPDIR/bad.tgz"
  serve "$NOVNC_URL" "$BATS_TEST_TMPDIR/bad.tgz"
  sed -i "s/^NOVNC_SHA256=.*/NOVNC_SHA256=$(sha256sum "$BATS_TEST_TMPDIR/bad.tgz" | cut -d' ' -f1)/" "${SCRIPT%/*}/novnc.pin"

  run_script

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"Couldn't unpack the novnc download"* ]]
  [ ! -e "$RECORD.args" ]
  [ "$(gcloud_calls)" = "" ]
  [ -z "$(find "$HOME/.cache" -path '*novnc*' -print -quit 2>/dev/null)" ]
}

@test "refuses when 5900 is already taken in Cloud Shell, before starting anything" {
  occupy 5900

  run_script

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"already listens on 127.0.0.1:5900"* ]]
  [ ! -e "$RECORD.args" ]
  [ "$(gcloud_calls)" = "" ]
}

@test "refuses when 6080 is already taken, and says how to stop a leftover websockify" {
  occupy 6080

  run_script

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"already listens on 127.0.0.1:6080"* ]]
  [[ "$stderr" == *"pkill -f 'websockify --web $HOME/.cache/uncharted-xo/'"* ]]
  [ ! -e "$RECORD.args" ]
  [ "$(gcloud_calls)" = "" ]
}

@test "refuses while another run holds the lock, before starting anything" {
  mkdir -p "$HOME/.cache/uncharted-xo"
  exec 8> "$HOME/.cache/uncharted-xo/run.lock"
  flock -n 8

  run_script

  exec 8>&-
  [ "$status" -ne 0 ]
  [[ "$stderr" == *"Another cloudshell-vnc.sh is already running"* ]]
  [ ! -e "$RECORD.args" ]
  [ "$(gcloud_calls)" = "" ]
}

@test "with --workbench, refuses when 2718 is already taken" {
  occupy 2718

  run_script --workbench

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"already listens on 127.0.0.1:2718"* ]]
  [ ! -e "$RECORD.args" ]
  [ "$(gcloud_calls)" = "" ]
}
