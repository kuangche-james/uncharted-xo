#!/usr/bin/env bats
# console-wait is the bounded wait both Console tiles' units run before they
# start (#131, decided in #122 Q2 and Q8): `socket` waits for Hyprland's
# Wayland socket, `health` for marimo's /health. Here curl and hyprctl are
# fakes, and the deadlines are a second or two.

bats_require_minimum_version 1.5.0
load hyprland-helpers

setup() {
  WORK="$(mktemp -d)"
  RUNTIME="$WORK/run/user/1000"
  CALLS="$WORK/calls"
  mkdir -p "$WORK/bin" "$RUNTIME"
  : > "$CALLS"

  # hyprctl records each call with the Hyprland instance it was pointed at.
  cat > "$WORK/bin/hyprctl" <<'FAKE'
#!/usr/bin/env bash
printf '%s\n' "hyprctl $* [sig=${HYPRLAND_INSTANCE_SIGNATURE:-}]" >> "$FAKE_CALLS"
echo ok
FAKE
  chmod +x "$WORK/bin/hyprctl"

  # curl records each call; it gets an answer once $WORK/marimo-up exists,
  # and is refused until then.
  cat > "$WORK/bin/curl" <<'FAKE'
#!/usr/bin/env bash
printf '%s\n' "curl $*" >> "$FAKE_CALLS"
[ -e "$FAKE_WORK/marimo-up" ] && exit 0
echo "curl: (7) Failed to connect to 127.0.0.1 port 2718 after 0 ms: Couldn't connect to server" >&2
exit 7
FAKE
  chmod +x "$WORK/bin/curl"
}

teardown() {
  stop_hyprland
  rm -rf "$WORK"
}

# make_socket PATH: a Unix socket at PATH, as Hyprland's Wayland socket is.
make_socket() {
  python3 -c 'import socket, sys; socket.socket(socket.AF_UNIX).bind(sys.argv[1])' "$1"
}

# console_wait ARGS...: runs console-wait as a unit would, with a clean
# environment and stderr kept apart.
console_wait() {
  run --separate-stderr env -i \
    PATH="$WORK/bin:/usr/bin:/bin" \
    XDG_RUNTIME_DIR="$RUNTIME" \
    WAYLAND_DISPLAY=wayland-1 \
    FAKE_CALLS="$CALLS" \
    FAKE_WORK="$WORK" \
    "$BATS_TEST_DIRNAME/../bin/console-wait" "$@"
}

@test "socket returns once Hyprland's Wayland socket shows up" {
  (sleep 0.5; make_socket "$RUNTIME/wayland-1") &
  console_wait socket 5
  wait
  [ "$status" -eq 0 ]
  [ -S "$RUNTIME/wayland-1" ]
}

@test "socket fails after its deadline with one line naming the wait" {
  local start=$SECONDS
  console_wait socket 1
  [ "$status" -eq 1 ]
  [ $(( SECONDS - start )) -le 3 ]
  [ "${#stderr_lines[@]}" -eq 1 ]
  [ "${stderr_lines[0]}" = "console-wait: no Wayland socket at $RUNTIME/wayland-1 after 1 s (last seen: nothing there)" ]
}

@test "a timeout shows its line on screen through the live Hyprland" {
  crashed_hyprland crashed_1700000000_1
  live_hyprland live_1700000500_2
  console_wait socket 1
  [ "$status" -eq 1 ]
  [ "$(cat "$CALLS")" = "hyprctl notify 3 600000 0 ${stderr_lines[0]} [sig=live_1700000500_2]" ]
}

@test "a notify that fails still fails the wait, and says why on a line of its own" {
  crashed_hyprland crashed_1700000000_1
  live_hyprland live_1700000500_2
  printf '#!/usr/bin/env bash\necho "invalid command"\nexit 1\n' > "$WORK/bin/hyprctl"
  console_wait socket 1
  [ "$status" -eq 1 ]
  [ "${#stderr_lines[@]}" -eq 2 ]
  [[ ${stderr_lines[0]} == "console-wait: no Wayland socket at "* ]]
  [ "${stderr_lines[1]}" = "console-wait: hyprctl notify failed: invalid command" ]
}

@test "with no live Hyprland, a timeout fails without trying to notify" {
  crashed_hyprland crashed_1700000000_1
  console_wait socket 1
  [ "$status" -eq 1 ]
  [ "${#stderr_lines[@]}" -eq 1 ]
  [ ! -s "$CALLS" ]
}

@test "health returns once marimo answers on /health, asking with a bounded curl" {
  (sleep 0.5; touch "$WORK/marimo-up") &
  console_wait health 5
  wait
  [ "$status" -eq 0 ]
  grep -q . "$CALLS"
  run ! grep -vxE 'curl .*--max-time [0-9]+ .*http://127\.0\.0\.1:2718/health' "$CALLS"
}

@test "health fails after its deadline with one line naming the wait and curl's last error" {
  console_wait health 1
  [ "$status" -eq 1 ]
  [ "${#stderr_lines[@]}" -eq 1 ]
  [ "${stderr_lines[0]}" = "console-wait: no answer from marimo on http://127.0.0.1:2718/health after 1 s (last seen: curl: (7) Failed to connect to 127.0.0.1 port 2718 after 0 ms: Couldn't connect to server)" ]
}

@test "a 1 s wait that starts at the end of a second still looks once" {
  # date answers one second, then the next: the clock ticked over right after
  # the deadline was set, before the first look.
  cat > "$WORK/bin/date" <<'FAKE'
#!/usr/bin/env bash
echo tick >> "$FAKE_WORK/ticks"
echo $(( 1700000000 + $(wc -l < "$FAKE_WORK/ticks") ))
FAKE
  chmod +x "$WORK/bin/date"
  touch "$WORK/marimo-up"
  console_wait health 1
  [ "$status" -eq 0 ]
}

@test "an unknown wait is refused" {
  console_wait window 5
  [ "$status" -eq 2 ]
  [ "${stderr_lines[0]}" = "usage: console-wait socket|health SECONDS" ]
}

@test "a zero deadline is refused" {
  console_wait socket 0
  [ "$status" -eq 2 ]
  [ "${stderr_lines[0]}" = "usage: console-wait socket|health SECONDS" ]
}
