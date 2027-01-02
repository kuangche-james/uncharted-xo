#!/usr/bin/env bats
# m4-bench takes M4's three VM measurements (#135, decided in #125 Q1-Q3), one
# JSON object per subcommand. Each test runs the whole script against fake
# system commands on PATH and a throwaway /proc and cgroup folder
# ($OMARCHY_ROOT), and checks only its JSON, exit code, messages, the calls it
# made and what it left running.

bats_require_minimum_version 1.5.0
load hyprland-helpers

setup() {
  WORK="$(mktemp -d)"
  FAKES="$WORK/fakes" CALLS="$WORK/calls" ROOT="$WORK/root" RUNTIME="$WORK/run/user/1000"
  DATA="$WORK/data"
  mkdir -p "$WORK/bin" "$FAKES" "$WORK/home" "$ROOT" "$RUNTIME" "$DATA"
  : > "$CALLS"
}

teardown() {
  stop_hyprland
  rm -rf "$WORK"
}

# fake NAME: a fake command, its body on stdin. It records its call first.
fake() {
  { printf '#!/usr/bin/env bash\nprintf "%%s\\n" "%s $*" >> "$FAKE_CALLS"\n' "$1"; cat; } > "$WORK/bin/$1"
  chmod +x "$WORK/bin/$1"
}

bench() {
  run --separate-stderr env -i HOME="$WORK/home" PATH="$WORK/bin:/usr/bin:/bin" \
    XDG_RUNTIME_DIR="$RUNTIME" TAIPEI_PULSE_DATA_DIR="$DATA" OMARCHY_ROOT="$ROOT" \
    FAKES="$FAKES" FAKE_CALLS="$CALLS" "$BATS_TEST_DIRNAME/../bin/m4-bench" "$@"
}

# value JQ: JQ of the JSON object the script printed.
value() { jq -c "$1" <<< "$output"; }

# --- cold-start: one boot of the VM, whose kernel started at 04:00:00 UTC ---

BOOT=1797912000 # 2026-12-22T04:00:00Z

# journal SECONDS UNIT MESSAGE: a line UNIT printed, SECONDS after kernel boot.
# journal SECONDS UNIT: systemd's own line that UNIT's start job is done.
journal() {
  jq -cn --argjson at "$1" --argjson boot "$BOOT" --arg unit "$2.service" --arg message "${3:-}" '
    {__MONOTONIC_TIMESTAMP: ($at * 1e6 | round | tostring),
     __REALTIME_TIMESTAMP: (($boot + $at) * 1e6 | round | tostring)}
    + if $message == "" then
        {MESSAGE: "Started \($unit).", USER_UNIT: $unit, MESSAGE_ID: "39f53479d3a045ac8e11786248231fbf"}
      else {MESSAGE: $message, _SYSTEMD_USER_UNIT: $unit} end' >> "$FAKES/journal"
}

# socket SECONDS: Hyprland's Wayland socket, bound SECONDS after kernel boot.
socket() {
  python3 -c 'import socket, sys; socket.socket(socket.AF_UNIX).bind(sys.argv[1])' "$RUNTIME/wayland-1"
  touch -d "@$(jq -n "$BOOT + $1")" "$RUNTIME/wayland-1"
}

# The Console's boot, in the order the VM logs it, with an Acknowledgement from
# before the reboot in the Surface Log, which is never trimmed.
a_boot() {
  journal 10.5 hyprland-headless
  journal 10.52 wayvnc
  journal 10.55 workbench
  journal 10.6 writer
  socket 11.25
  journal 11.4 exact-app
  journal 13.0 writer "2026-12-22 12:00:13,000 INFO Pulse Snapshot 2026-12-22T04:00:11+00:00: {'YouBike': 'fixture', 'Parking': 'live', 'AirBox': 'live'}"
  journal 17.75 workbench '        ➜  URL: http://localhost:2718'
  journal 18.0 workbench-window
  journal 18.1 console
  journal 73.5 writer "2026-12-22 12:01:13,500 INFO Pulse Snapshot 2026-12-22T04:01:12+00:00: {'YouBike': 'live', 'Parking': 'live', 'AirBox': 'live'}"
  cat > "$DATA/surface_log.jsonl" <<'LOG'
{"kind": "commit", "state_id": "aaa", "cause": "filter", "state": {"updated_at": "2026-12-22T03:50:00+00:00"}}
{"kind": "ack", "state_id": "aaa", "session_id": "s_old", "applied_at": "2026-12-22T03:50:01+00:00", "received_at": "2026-12-22T03:50:01.100000+00:00"}
{"kind": "commit", "state_id": "bbb", "cause": "writer_start", "state": {"updated_at": "2026-12-22T04:00:11.500000+00:00"}}
{"kind": "ack", "state_id": "bbb", "session_id": "s_new", "applied_at": "2026-12-22T04:00:34.100000+00:00", "received_at": "2026-12-22T04:00:34.200000+00:00"}
{"kind": "ack", "state_id": "bbb", "session_id": "s_two", "applied_at": "2026-12-22T04:02:00+00:00", "received_at": "2026-12-22T04:02:00+00:00"}
LOG
  fake journalctl <<'FAKE'
[ ! -e "$FAKES/journal-fails" ] || { echo "Failed to open the journal" >&2; exit 1; }
# The system journal, unless arch may not read it: then journalctl fails.
if [[ " $* " == *" --system "* ]]; then
  [ -e "$FAKES/system-journal" ] || { echo "No journal files were opened due to insufficient permissions." >&2; exit 1; }
  cat "$FAKES/system-journal"; exit
fi
[ -s "$FAKES/journal" ] || [[ " $* " == *" -q "* ]] || echo "-- No entries --"
cat "$FAKES/journal"
FAKE
  fake systemd-analyze <<'FAKE'
[ ! -e "$FAKES/booting" ] || { echo "Bootup is not yet finished (org.freedesktop.systemd1.Manager.FinishTimestampMonotonic=0)." >&2; exit 1; }
echo "Startup finished in 812ms (firmware) + 1.250s (kernel) + 2.5s (initrd) + 1min 2.755s (userspace) = 1min 7.317s "
echo "graphical.target reached after 9.001s in userspace."
FAKE
}

# clock_set SECONDS AHEAD: the clock was set at SECONDS after kernel boot, by
# AHEAD, going by the user journal's entries.
clock_set() {
  jq -c --argjson at "$1" --argjson ahead "$2" 'if (.__MONOTONIC_TIMESTAMP | tonumber) >= $at * 1e6
    then .__REALTIME_TIMESTAMP |= (tonumber + $ahead * 1e6 | round | tostring) else . end' "$FAKES/journal" > "$FAKES/journal.new"
  mv "$FAKES/journal.new" "$FAKES/journal"
}

# sync_record SECONDS AHEAD: systemd-timesyncd's record of its first sync, in the
# system journal: written 2 ms after it set the clock at SECONDS, by AHEAD, with
# the time it got the server's answer, 1 ms before (systemd 263's source).
sync_record() {
  jq -cn --argjson at "$1" --argjson ahead "$2" --argjson boot "$BOOT" '
    {__MONOTONIC_TIMESTAMP: (($at + 0.002) * 1e6 | round | tostring),
     __REALTIME_TIMESTAMP: (($boot + $at + $ahead + 0.002) * 1e6 | round | tostring),
     MONOTONIC_USEC: (($at - 0.001) * 1e6 | round | tostring),
     MESSAGE_ID: "7c8a41f37b764941a0e1780b1be2f037", SYSLOG_IDENTIFIER: "systemd-timesyncd",
     MESSAGE: "Initial clock synchronization to Tue 2026-12-22 04:00:53.990000 UTC."}' > "$FAKES/system-journal"
}

# first_ack SECONDS: the first Acknowledgement's received_at, SECONDS after
# kernel boot by the clock the boot started with.
first_ack() {
  sed -i "4s/\"received_at\": \"[^\"]*\"/\"received_at\": \"$(date -u -d "@$(jq -n "$BOOT + $1")" +%Y-%m-%dT%H:%M:%S.%6N+00:00)\"/" \
    "$DATA/surface_log.jsonl"
}

@test "cold-start times the Console from kernel boot and from the Writer's start to the first Acknowledgement after the reboot" {
  a_boot
  bench cold-start
  [ "$status" -eq 0 ]
  [ "$(value .boot_to_console_s)" = 34.2 ]
  [ "$(value .services_to_console_s)" = 23.6 ]
}

@test "cold-start gives each milestone in seconds since kernel boot" {
  a_boot
  bench cold-start
  [ "$status" -eq 0 ]
  [ "$(value .milestones_s.writer_started)" = 10.6 ]
  # The first snapshot is on fixtures: YouBike turns live a minute later.
  [ "$(value .milestones_s.writer_first_live_snapshot)" = 73.5 ]
  [ "$(value .milestones_s.hyprland_socket)" = 11.25 ]
  [ "$(value .milestones_s.exact_app_started)" = 11.4 ]
  [ "$(value .milestones_s.workbench_serving)" = 17.75 ]
  [ "$(value .milestones_s.workbench_window_started)" = 18 ]
  [ "$(value .milestones_s.console_up)" = 18.1 ]
  [ "$(value .milestones_s.first_acknowledgement)" = 34.2 ]
}

@test "cold-start gives systemd's own split of the boot" {
  a_boot
  bench cold-start
  [ "$(value .systemd_analyze_s)" = '{"firmware":0.812,"kernel":1.25,"initrd":2.5,"userspace":62.755}' ]
}

@test "cold-start takes a unit's first start since boot, not a later restart" {
  a_boot
  journal 900 exact-app
  journal 901 writer "INFO Pulse Snapshot 2026-12-22T04:15:00+00:00: {'YouBike': 'live', 'Parking': 'live', 'AirBox': 'live'}"
  bench cold-start
  [ "$(value .milestones_s.exact_app_started)" = 11.4 ]
  [ "$(value .milestones_s.writer_first_live_snapshot)" = 73.5 ]
}

@test "cold-start only reads: this boot's journals, systemd-analyze and files" {
  a_boot
  before="$(cat "$DATA/surface_log.jsonl"; ls -A "$DATA")"
  bench cold-start
  [ "$status" -eq 0 ]
  [ "$(cut -d' ' -f1 "$CALLS" | sort | paste -sd ' ')" = "journalctl journalctl systemd-analyze" ]
  grep -q '^journalctl --user -b ' "$CALLS"
  grep -q '^journalctl --system -b ' "$CALLS"
  [ "$(cat "$DATA/surface_log.jsonl"; ls -A "$DATA")" = "$before" ]
}

# fails MESSAGE: the last run failed, saying MESSAGE, with no JSON to mistake
# for a measurement.
fails() {
  [ "$status" -ne 0 ]
  [ -z "$output" ]
  [[ $stderr == *"$1"* ]] || { echo "stderr: $stderr"; return 1; }
}

@test "cold-start names every milestone this boot never reached" {
  a_boot
  grep -v 'workbench-window\|URL: ' "$FAKES/journal" > "$FAKES/journal.new"
  mv "$FAKES/journal.new" "$FAKES/journal"
  bench cold-start
  fails "not reached since boot: workbench_serving, workbench_window_started"
}

@test "cold-start fails when no Acknowledgement came after the reboot" {
  a_boot
  sed -i '4,$d' "$DATA/surface_log.jsonl"
  bench cold-start
  fails "not reached since boot: first_acknowledgement"
}

@test "cold-start skips a torn last line in the Surface Log" {
  a_boot
  printf '{"kind": "ack", "state_id": "bb' >> "$DATA/surface_log.jsonl"
  bench cold-start
  [ "$(value .boot_to_console_s)" = 34.2 ]
}

@test "cold-start fails on an unreadable Surface Log line, which could be the first Acknowledgement" {
  a_boot
  sed -i '4s/^{"kind"/{"ki/' "$DATA/surface_log.jsonl"
  bench cold-start
  fails "the Surface Log has an unreadable line"
  sed -i '4s/^{"ki/{"kind"/' "$DATA/surface_log.jsonl"
  sed -i '4s/"received_at": "[^"]*"/"received_at": "noon"/' "$DATA/surface_log.jsonl"
  bench cold-start
  fails "the Surface Log has an unreadable line"
}

@test "cold-start ignores an unreadable Surface Log line from before the reboot" {
  a_boot
  sed -i '1i not JSON' "$DATA/surface_log.jsonl"
  bench cold-start
  [ "$(value .boot_to_console_s)" = 34.2 ]
}

@test "cold-start leaves out an earlier boot's Acknowledgements even when its clock was ahead" {
  a_boot
  sed -i 's/T03:50/T04:50/g' "$DATA/surface_log.jsonl"
  bench cold-start
  [ "$(value .boot_to_console_s)" = 34.2 ]
}

@test "cold-start fails when the Surface Log doesn't show the Writer's start since boot" {
  a_boot
  sed -i 3,5d "$DATA/surface_log.jsonl"
  sed -i '1s/"filter"/"writer_start"/' "$DATA/surface_log.jsonl"
  bench cold-start
  fails "the Surface Log doesn't show the Writer's start since boot"
}

@test "cold-start fails when the Writer restarted since boot, as the Surface Log is then in doubt" {
  a_boot
  journal 900 writer
  bench cold-start
  fails "writer started 2 times since boot"
}

@test "cold-start fails without Hyprland's socket" {
  a_boot
  rm "$RUNTIME/wayland-1"
  bench cold-start
  fails "no Wayland socket at $RUNTIME/wayland-1"
}

@test "cold-start fails when Hyprland restarted since boot, as its socket is then not the boot's" {
  a_boot
  journal 500 hyprland-headless
  bench cold-start
  fails "hyprland-headless started 2 times since boot"
}

@test "cold-start fails when the journal, systemd-analyze or the Surface Log can't be read" {
  a_boot
  touch "$FAKES/journal-fails"
  bench cold-start
  fails "journalctl failed"
  rm "$FAKES/journal-fails"

  touch "$FAKES/booting"
  bench cold-start
  fails "Bootup is not yet finished"
  rm "$FAKES/booting"

  cp "$WORK/bin/systemd-analyze" "$WORK/analyze"
  echo 'echo "Something else"' | fake systemd-analyze
  bench cold-start
  fails "can't read systemd-analyze's answer: Something else"
  mv "$WORK/analyze" "$WORK/bin/systemd-analyze"

  rm "$DATA/surface_log.jsonl"
  bench cold-start
  fails "can't read the Surface Log at $DATA/surface_log.jsonl"
}

@test "cold-start corrects for a clock that was set during boot" {
  a_boot
  # The first two lines were logged with a clock 90 s behind.
  jq -c 'if (.__MONOTONIC_TIMESTAMP | tonumber) < 10530000
    then .__REALTIME_TIMESTAMP |= (tonumber - 90000000 | tostring) else . end' "$FAKES/journal" > "$FAKES/journal.new"
  mv "$FAKES/journal.new" "$FAKES/journal"
  # An Acknowledgement a minute before the reboot, so within those 90 s.
  sed -i '2s/03:50:01.100000/03:59:00.000000/' "$DATA/surface_log.jsonl"
  bench cold-start
  [ "$(value .boot_to_console_s)" = 34.2 ]
}

@test "cold-start corrects the socket's time too when the clock was set after it" {
  a_boot
  jq -c 'if (.__MONOTONIC_TIMESTAMP | tonumber) < 12000000
    then .__REALTIME_TIMESTAMP |= (tonumber - 90000000 | tostring) else . end' "$FAKES/journal" > "$FAKES/journal.new"
  mv "$FAKES/journal.new" "$FAKES/journal"
  touch -d "@$(jq -n "$BOOT + 11.25 - 90")" "$RUNTIME/wayland-1"
  bench cold-start
  [ "$(value .milestones_s.hyprland_socket)" = 11.25 ]
  [ "$(value .boot_to_console_s)" = 34.2 ]
}

@test "cold-start corrects the socket's time when the clock was set back after it" {
  a_boot
  # Until 11.3 s the clock was 2 s ahead, so by wall clock the socket is closest
  # to a line from after the change.
  jq -c 'if (.__MONOTONIC_TIMESTAMP | tonumber) < 11300000
    then .__REALTIME_TIMESTAMP |= (tonumber + 2000000 | tostring) else . end' "$FAKES/journal" > "$FAKES/journal.new"
  mv "$FAKES/journal.new" "$FAKES/journal"
  touch -d "@$(jq -n "$BOOT + 11.25 + 2")" "$RUNTIME/wayland-1"
  bench cold-start
  [ "$(value .milestones_s.hyprland_socket)" = 11.25 ]
}

@test "cold-start fails when a clock change leaves the socket's time in doubt" {
  a_boot
  cp "$FAKES/journal" "$FAKES/boot"
  # 2 s ahead until 11.3 s, with Exact slow enough that both readings fit. Then
  # 0.4 s, the least by which systemd-timesyncd sets a clock and doesn't slew it.
  for ahead in 2 0.4; do
    jq -c --argjson us "$(jq -n "$ahead * 1000000")" 'if .USER_UNIT == "exact-app.service"
        then .__MONOTONIC_TIMESTAMP = "14000000" | .__REALTIME_TIMESTAMP |= (tonumber + 2600000 | tostring) else . end
      | if (.__MONOTONIC_TIMESTAMP | tonumber) < 11300000
        then .__REALTIME_TIMESTAMP |= (tonumber + $us | tostring) else . end' "$FAKES/boot" > "$FAKES/journal"
    touch -d "@$(jq -n "$BOOT + 11.25 + $ahead")" "$RUNTIME/wayland-1"
    bench cold-start
    fails "can't tell when Hyprland's socket appeared, as the clock was set around then"
  done
}

@test "cold-start gives its numbers on M4's boot, whose clock was set after the Console came up" {
  # The boot of #139, by the VM's journal.
  a_boot
  : > "$FAKES/journal"
  rm "$RUNTIME/wayland-1"
  journal 29.25 hyprland-headless
  journal 29.3 writer
  socket 38.01
  journal 38.85 exact-app
  journal 41.9 workbench '        ➜  URL: http://localhost:2718'
  journal 42.3 workbench-window
  journal 42.35 console
  journal 92.1 writer "INFO Pulse Snapshot 2026-12-22T04:01:31+00:00: {'YouBike': 'live', 'Parking': 'live', 'AirBox': 'live'}"
  clock_set 53.51 0.48
  sync_record 53.51 0.48
  first_ack 60.48
  bench cold-start
  [ "$status" -eq 0 ] || { echo "$stderr"; false; }
  [ "$(value .milestones_s.hyprland_socket)" = 38.01 ]
  [ "$(value .milestones_s.first_acknowledgement)" = 60 ]
  first_ack 47.5
  bench cold-start
  [ "$(value .milestones_s.first_acknowledgement)" = 47.5 ]
  [ "$(value .services_to_console_s)" = 18.2 ]
}

@test "cold-start times the socket when the clock was set between Hyprland's start and the socket" {
  # #139's boot again, with the clock set at 31 s.
  a_boot
  : > "$FAKES/journal"
  journal 29.25 hyprland-headless
  journal 29.3 writer "INFO Pulse Snapshot 2026-12-22T04:00:29+00:00: {'YouBike': 'live', 'Parking': 'live', 'AirBox': 'live'}"
  journal 29.3 writer
  rm "$RUNTIME/wayland-1"
  socket 38.49
  journal 38.85 exact-app
  journal 41.9 workbench '        ➜  URL: http://localhost:2718'
  journal 42.3 workbench-window
  journal 42.35 console
  clock_set 31 0.48
  sync_record 31 0.48
  first_ack 60.48
  bench cold-start
  [ "$status" -eq 0 ] || { echo "$stderr"; false; }
  [ "$(value .milestones_s.hyprland_socket)" = 38.01 ]
}

@test "cold-start times the first Acknowledgement by the clock it was written with, when that was set later" {
  a_boot
  cp "$FAKES/journal" "$FAKES/boot"
  for ahead in 5 -0.4; do
    cp "$FAKES/boot" "$FAKES/journal"
    clock_set 60 "$ahead"
    sync_record 60 "$ahead"
    bench cold-start
    [ "$status" -eq 0 ] || { echo "$stderr"; false; }
    [ "$(value .boot_to_console_s)" = 34.2 ]
  done
}

@test "cold-start sees a clock change after the Console's last line" {
  a_boot
  jq -c 'select((.__MONOTONIC_TIMESTAMP | tonumber) < 2e7 or ._SYSTEMD_USER_UNIT != "writer.service")' "$FAKES/journal" > "$FAKES/journal.new"
  mv "$FAKES/journal.new" "$FAKES/journal"
  journal 18.2 writer "INFO Pulse Snapshot 2026-12-22T04:00:18+00:00: {'YouBike': 'live', 'Parking': 'live', 'AirBox': 'live'}"
  sync_record 25 0.48
  first_ack 34.48
  bench cold-start
  [ "$status" -eq 0 ] || { echo "$stderr"; false; }
  [ "$(value .boot_to_console_s)" = 34 ]
  # Without that record nothing shows the change, until the Console logs again.
  rm "$FAKES/system-journal"
  bench cold-start
  fails "the Console has logged nothing since and the system journal can't be read; measure again in a minute"
  [[ "$stderr" == *"insufficient permissions"* ]]
}

@test "cold-start fails when only the Console's own lines show when the clock was set, and both clocks fit" {
  a_boot
  clock_set 60 5
  # arch can't read the system journal, or it has no record of the change.
  for _ in 1 2; do
    bench cold-start
    fails "can't tell when the first Acknowledgement came, as the clock was set around then (5 s ahead, between 18.1 s and 73.5 s after boot)"
    : > "$FAKES/system-journal"
  done
}

@test "cold-start fails when the first Acknowledgement came so close to the change that both clocks fit" {
  a_boot
  # Set 0.4 s back at 34.3 s, so the clock showed 34.2 s twice.
  clock_set 34.3 -0.4
  sync_record 34.3 -0.4
  bench cold-start
  fails "can't tell when the first Acknowledgement came, as the clock was set around then (0.4 s back, between 34.299 s and 34.302 s after boot)"
}

@test "cold-start fails when no clock fits the first Acknowledgement" {
  a_boot
  clock_set 60 5
  sync_record 60 5
  first_ack 62
  bench cold-start
  fails "can't tell when the first Acknowledgement came"
}

@test "cold-start allows for the moment between journald's readings of its two clocks" {
  a_boot
  jq -c 'if (.__MONOTONIC_TIMESTAMP | tonumber) == 18000000
    then .__REALTIME_TIMESTAMP |= (tonumber + 3000 | tostring) else . end' "$FAKES/journal" > "$FAKES/journal.new"
  mv "$FAKES/journal.new" "$FAKES/journal"
  bench cold-start
  [ "$(value .boot_to_console_s)" = 34.2 ]
}

@test "cold-start allows a clock set later that would make the first Acknowledgement older than the boot" {
  a_boot
  # At 60 s the clock moved 90 s ahead. The first Acknowledgement, at 34.2 s,
  # was written before that and the second one after it.
  jq -c 'if (.__MONOTONIC_TIMESTAMP | tonumber) > 60000000
    then .__REALTIME_TIMESTAMP |= (tonumber + 90000000 | tostring) else . end' "$FAKES/journal" > "$FAKES/journal.new"
  mv "$FAKES/journal.new" "$FAKES/journal"
  sed -i '5s/04:02:00/04:03:30/g' "$DATA/surface_log.jsonl"
  bench cold-start
  [ "$(value .boot_to_console_s)" = 34.2 ]
}

@test "cold-start says so when the Console logged nothing since boot" {
  a_boot
  : > "$FAKES/journal"
  bench cold-start
  fails "the user journal has nothing from the Console since boot"
}

@test "cold-start reads a log line journald stored as bytes" {
  a_boot
  jq -c 'if (.MESSAGE | contains("URL: ")) then .MESSAGE = [27, 91, 51, 50, 109, 85, 82, 76, 58, 32, 104, 116, 116, 112] else . end' \
    "$FAKES/journal" > "$FAKES/journal.new"
  mv "$FAKES/journal.new" "$FAKES/journal"
  bench cold-start
  [ "$(value .milestones_s.workbench_serving)" = 17.75 ]
}

@test "m4-bench finds the data folder in the shared env file, as over SSH" {
  a_boot
  mkdir -p "$ROOT/etc/uncharted-xo"
  echo "TAIPEI_PULSE_DATA_DIR=$DATA" > "$ROOT/etc/uncharted-xo/pulse.env"
  DATA='' bench cold-start
  [ "$(value .boot_to_console_s)" = 34.2 ]
}

# --- steady-state: the six Console units, idle ---

UNITS=(writer workbench hyprland-headless wayvnc exact-app workbench-window)

# process UNIT PID RSS PSS: a process of UNIT, using RSS and PSS kB.
process() {
  echo "$2" >> "$ROOT/sys/fs/cgroup/app.slice/$1.service/cgroup.procs"
  mkdir -p "$ROOT/proc/$2"
  echo "0::/app.slice/$1.service" > "$ROOT/proc/$2/cgroup"
  cat > "$ROOT/proc/$2/smaps_rollup" <<ROLLUP
55d0c0000000-7ffd5e5f0000 ---p 00000000 00:00 0                          [rollup]
Rss:            $3 kB
Pss:            $4 kB
Pss_Dirty:             999 kB
ROLLUP
}

# cpu UNIT USEC: the CPU time UNIT has used so far.
cpu() {
  printf 'usage_usec %s\nuser_usec 1\nsystem_usec 1\n' "$2" > "$ROOT/sys/fs/cgroup/app.slice/$1.service/cpu.stat"
}

# Time moves only when something sleeps.
fake_clock() {
  mkdir -p "$ROOT/proc"
  echo "600.00 1200.00" > "$ROOT/proc/uptime"
  # The wall clock, set back 20 s while anything sleeps.
  echo 1797912600 > "$FAKES/wall"
  fake date <<'FAKE'
echo "$(cat "$FAKES/wall")000000000"
FAKE
  # on-sleep: what happens on the VM meanwhile.
  fake sleep <<'FAKE'
awk -v s="$1" '{printf "%.2f 1200.00\n", $1 + s}' "$OMARCHY_ROOT/proc/uptime" > "$FAKES/uptime.new"
mv "$FAKES/uptime.new" "$OMARCHY_ROOT/proc/uptime"
echo $(( $(cat "$FAKES/wall") - 20 )) > "$FAKES/wall"
[ ! -e "$FAKES/on-sleep" ] || . "$FAKES/on-sleep"
FAKE
}


# sudo: arch's, with no password asked, running the command as it is.
fake_sudo() {
  fake sudo <<'FAKE'
[ "$1" = -n ] || { echo "sudo: a password is required" >&2; exit 1; }
shift
[ ! -e "$FAKES/sudo-fails" ] || { echo "sudo: a password is required" >&2; exit 1; }
exec "$@"
FAKE
}

an_idle_console() {
  local unit pid=100
  fake_clock
  fake_sudo
  for unit in "${UNITS[@]}"; do
    mkdir -p "$ROOT/sys/fs/cgroup/app.slice/$unit.service"
    cpu "$unit" 5000000
    process "$unit" "$pid" 1000 900
    echo "$pid" > "$FAKES/main.$unit"
    pid=$(( pid + 1 ))
  done
  # Chromium: three processes that share pages.
  process workbench-window 201 200000 90000
  process workbench-window 202 150000 60000
  printf 'MemTotal:       16384000 kB\nMemFree:         9000000 kB\nMemAvailable:   14000000 kB\n' > "$ROOT/proc/meminfo"
  # stopped.UNIT: no cgroup; an inactive unit's is empty.
  fake systemctl <<'FAKE'
unit="${3%.service}"
[ "$1 $2" = "--user show" ] || exit 1
if [ -e "$FAKES/stopped.$unit" ]; then printf 'ControlGroup=\nInvocationID=\n'; exit 0; fi
printf 'ControlGroup=/app.slice/%s.service\nInvocationID=%s\nMainPID=%s\n' "$unit" \
  "$(cat "$FAKES/invocation.$unit" 2>/dev/null || echo first)" "$(cat "$FAKES/main.$unit")"
FAKE
}

@test "steady-state sums each unit's processes, RSS and PSS, and averages its CPU over 10 s" {
  an_idle_console
  cat > "$FAKES/on-sleep" <<'CODE'
echo 'usage_usec 5250000' > "$OMARCHY_ROOT/sys/fs/cgroup/app.slice/workbench.service/cpu.stat"
CODE
  bench steady-state
  [ "$status" -eq 0 ]
  [ "$(value '.units | keys')" = '["exact-app","hyprland-headless","wayvnc","workbench","workbench-window","writer"]' ]
  [ "$(value '.units["workbench-window"]')" = '{"rss_kb":351000,"pss_kb":150900,"cpu_percent":0}' ]
  [ "$(value .units.workbench)" = '{"rss_kb":1000,"pss_kb":900,"cpu_percent":2.5}' ]
  [ "$(value .seconds)" = 10 ]
  [ "$(value .vm)" = '{"mem_total_kb":16384000,"mem_used_kb":2384000,"mem_available_kb":14000000}' ]
}

@test "steady-state follows Chromium into the scope it moves itself to, and counts what it left behind" {
  an_idle_console
  # Its main process and one other move; 202 stays in the unit's cgroup.
  scope="$ROOT/sys/fs/cgroup/app.slice/app-org.chromium.Chromium-105.scope"
  mkdir -p "$scope"
  printf '105\n201\n' > "$scope/cgroup.procs"
  echo 202 > "$ROOT/sys/fs/cgroup/app.slice/workbench-window.service/cgroup.procs"
  echo 0::/app.slice/app-org.chromium.Chromium-105.scope | tee "$ROOT/proc/105/cgroup" > "$ROOT/proc/201/cgroup"
  echo 'usage_usec 1000000' > "$scope/cpu.stat"
  echo 'echo "usage_usec 2000000" > "$OMARCHY_ROOT/sys/fs/cgroup/app.slice/app-org.chromium.Chromium-105.scope/cpu.stat"' > "$FAKES/on-sleep"
  bench steady-state
  [ "$status" -eq 0 ]
  [ "$(value '.units["workbench-window"]')" = '{"rss_kb":351000,"pss_kb":150900,"cpu_percent":10}' ]
}

@test "steady-state samples over the seconds it is given" {
  an_idle_console
  echo 'echo "usage_usec 5250000" > "$OMARCHY_ROOT/sys/fs/cgroup/app.slice/writer.service/cpu.stat"' > "$FAKES/on-sleep"
  bench steady-state --seconds 2
  [ "$(value .seconds)" = 2 ]
  [ "$(value .units.writer.cpu_percent)" = 12.5 ]
  bench steady-state --seconds none
  [ "$status" -eq 2 ]
  [[ $stderr == usage:* ]]
}

@test "steady-state fails, naming the unit, when one isn't running" {
  an_idle_console
  touch "$FAKES/stopped.wayvnc"
  bench steady-state
  fails "wayvnc isn't running"
}

@test "steady-state fails when a unit restarts while it samples" {
  an_idle_console
  echo 'echo second > "$FAKES/invocation.writer"' > "$FAKES/on-sleep"
  bench steady-state
  fails "writer restarted or stopped during the sample"
}

@test "steady-state skips a process that ended, but fails on one it can't read" {
  an_idle_console
  # Listed, but gone by the time its memory is read.
  echo 4242 >> "$ROOT/sys/fs/cgroup/app.slice/writer.service/cgroup.procs"
  bench steady-state
  [ "$(value .units.writer.rss_kb)" = 1000 ]
  # Ended, but its parent hasn't collected it yet: no memory to read.
  mkdir "$ROOT/proc/4242"
  printf 'Name:\tchromium\nState:\tZ (zombie)\n' > "$ROOT/proc/4242/status"
  bench steady-state
  [ "$(value .units.writer.rss_kb)" = 1000 ]

  touch "$FAKES/sudo-fails"
  bench steady-state
  fails "can't read the memory of writer's process 100"
}

@test "steady-state skips a process that ends while it looks why its memory can't be read" {
  an_idle_console
  echo 4242 >> "$ROOT/sys/fs/cgroup/app.slice/writer.service/cgroup.procs"
  mkdir "$ROOT/proc/4242"
  printf 'Name:\tchromium\nState:\tS (sleeping)\n' > "$ROOT/proc/4242/status"
  fake grep <<'FAKE'
[[ "$*" != */proc/4242/status ]] || rm -r "$OMARCHY_ROOT/proc/4242"
exec /usr/bin/grep "$@"
FAKE
  bench steady-state
  [ "$(value .units.writer.rss_kb)" = 1000 ]
}

@test "steady-state fails when the CPU time or the VM's memory can't be read" {
  an_idle_console
  rm "$ROOT/sys/fs/cgroup/app.slice/exact-app.service/cpu.stat"
  bench steady-state
  fails "can't read exact-app's CPU time"
  cpu exact-app 1
  rm "$ROOT/proc/meminfo"
  bench steady-state
  fails "can't read $ROOT/proc/meminfo"
}

# --- painter-bench: the production HUD, four times ---

HUD_UNIT=m4-bench-hud

# a_console: Hyprland with the Console's HUD running. A HUD the script starts
# maps its window after a time that depends on what is still cached, as on the
# VM: its own shaders, Mesa's, and the page cache.
a_console() {
  live_hyprland live_1700000000_1
  crashed_hyprland crashed_1700000500_2 wayland-2
  fake_clock
  fake_sudo
  mkdir -p "$WORK/home/.local/lib/exact-app" "$WORK/home/.cache"/{mesa_shader_cache_db,exact/binaryen} \
    "$ROOT/proc/sys/vm" "$ROOT/proc/42" "$ROOT/sys/fs/cgroup/app.slice/$HUD_UNIT.service"
  touch "$WORK/home/.cache/mesa_shader_cache_db/index" "$WORK/home/.cache/exact/pipelines-llvmpipe.bin" \
    "$WORK/home/.cache/exact/binaryen/wasm-opt" "$FAKES/running.exact-app"
  printf '#!/bin/sh\n' > "$WORK/home/.local/lib/exact-app/exact-app"
  chmod +x "$WORK/home/.local/lib/exact-app/exact-app"
  echo 0 > "$ROOT/proc/sys/vm/drop_caches"
  fake sync < /dev/null

  # systemd-run: only one HUD runs at a time, else it fails as systemd does.
  fake systemd-run <<'FAKE'
[ "$*" != --version ] || exit 0
[ ! -e "$FAKES/run-fails" ] || { echo "Failed to start transient service unit" >&2; exit 1; }
[[ "$*" == *" --unit=m4-bench-hud "* ]] || exit 1
! compgen -G "$FAKES/running.*" > /dev/null || { echo "another HUD is running" >&2; exit 1; }
painter=cpu ms=300
[[ "$*" == *EXACT_PAINTER=cpu* ]] || painter=gpu ms=700
if [ "$(cat "$OMARCHY_ROOT/proc/sys/vm/drop_caches")" = 3 ]; then ms=$(( ms + 1000 )); fi
if [ "$painter" = gpu ] && [ ! -e "$HOME/.cache/exact/pipelines-llvmpipe.bin" ]; then ms=$(( ms + 2000 )); fi
if [ "$painter" = gpu ] && ! compgen -G "$HOME/.cache/mesa_shader_cache*" > /dev/null; then ms=$(( ms + 4000 )); fi
mkdir -p "$HOME/.cache/exact" "$HOME/.cache/mesa_shader_cache"
touch "$HOME/.cache/exact/pipelines-llvmpipe.bin"
echo 0 > "$OMARCHY_ROOT/proc/sys/vm/drop_caches"
awk -v ms="$ms" '{print $1 + ms / 1000}' "$OMARCHY_ROOT/proc/uptime" > "$FAKES/window-at"
cgroup="$OMARCHY_ROOT/sys/fs/cgroup/app.slice/m4-bench-hud.service"
echo 777 > "$cgroup/cgroup.procs"
echo "usage_usec $(( ms * 1000 ))" > "$cgroup/cpu.stat"
mkdir -p "$OMARCHY_ROOT/proc/777"
echo 0::/app.slice/m4-bench-hud.service > "$OMARCHY_ROOT/proc/777/cgroup"
printf 'Rss: %s kB\nPss: 50 kB\n' "$ms" > "$OMARCHY_ROOT/proc/777/smaps_rollup"
touch "$FAKES/running.m4-bench-hud"
[ ! -e "$FAKES/hud-dies" ] || rm -r "$OMARCHY_ROOT/proc/777" "$FAKES/running.m4-bench-hud"
FAKE

  fake hyprctl <<'FAKE'
[[ $HYPRLAND_INSTANCE_SIGNATURE == live_* && $* == "clients -j" ]] || { echo "Couldn't connect to the socket"; exit 1; }
if [ ! -e "$FAKES/no-window" ] && [ -e "$FAKES/running.m4-bench-hud" ] &&
  awk 'NR == FNR {at = $1; next} {exit !($1 >= at - 0.001)}' "$FAKES/window-at" "$OMARCHY_ROOT/proc/uptime"; then
  echo '[{"pid": 42}, {"pid": 777}]'
  # hyprctl-hangs: it answers, but is then killed at its timeout.
  [ ! -e "$FAKES/hyprctl-hangs" ] || exit 124
  # hyprctl-slow: its answer comes 60 s later.
  [ ! -e "$FAKES/hyprctl-slow" ] || awk '{printf "%.2f 1200.00\n", $1 + 60}' "$OMARCHY_ROOT/proc/uptime" > "$FAKES/uptime.new"
  [ ! -e "$FAKES/uptime.new" ] || mv "$FAKES/uptime.new" "$OMARCHY_ROOT/proc/uptime"
else
  # The Console's own HUD, unless console-hud-dies.
  [ -e "$FAKES/running.exact-app" ] && [ -d "$OMARCHY_ROOT/proc/42" ] && echo '[{"pid": 42}]' || echo '[]'
fi
FAKE

  fake systemctl <<'FAKE'
[ "$1" = --user ] || exit 1
case "$2" in
  start)
    [ ! -e "$FAKES/start-fails" ] || { echo "Job for $3 failed" >&2; exit 1; }
    touch "$FAKES/running.${3%.service}"
    [ ! -e "$FAKES/console-hud-dies" ] || rm -rf "$OMARCHY_ROOT/proc/42" ;;
  stop)
    unit="${3%.service}"
    [ ! -e "$FAKES/running.$unit" ] || [ ! -e "$FAKES/stop-fails.$unit" ] || { echo "Failed to stop $3: Connection timed out" >&2; exit 1; }
    [ -e "$FAKES/running.$unit" ] || [ "$unit" = exact-app ] || { echo "Failed to stop $3: Unit $3 not loaded." >&2; exit 5; }
    rm -f "$FAKES/running.$unit"
    # term-at-stop: cancelled while the Console's HUD is being stopped.
    [ "$unit" != exact-app ] || [ ! -e "$FAKES/term-at-stop" ] || kill -TERM "$PPID" ;;
  show)
    unit="${3%.service}"
    if [ ! -e "$FAKES/running.$unit" ]; then
      [[ "$*" == *--value* ]] && echo 0 || printf 'ControlGroup=\nInvocationID=\n'
    elif [[ "$*" == *--value* ]]; then [ "$unit" = exact-app ] && echo 42 || echo 777
    else printf 'ControlGroup=/app.slice/%s.service\nInvocationID=x\nMainPID=777\n' "$unit"; fi ;;
  *) exit 1 ;;
esac
FAKE
}

# console_restored: the Console's HUD runs again, and the bench's doesn't.
console_restored() { [ "$(cd "$FAKES" && echo running.*)" = running.exact-app ]; }

@test "painter-bench measures both painters cold, then warm, and starts the Console's HUD again" {
  a_console
  bench painter-bench
  [ "$status" -eq 0 ]
  [ "$(value '."tiny-skia".cold.window_ms')" = 1300 ]
  [ "$(value '."tiny-skia".warm.window_ms')" = 300 ]
  # Cold means none of the three caches: page cache, Exact's and Mesa's.
  [ "$(value .vello.cold.window_ms)" = 7700 ]
  [ "$(value .vello.warm.window_ms)" = 700 ]
  [ "$(value .vello.warm.rss_kb)" = 700 ]
  [ "$(value .vello.warm.pss_kb)" = 50 ]
  # 0.7 s of CPU in the 0.7 s to the window and the 5 s after it.
  [ "$(value .vello.warm.cpu_percent)" = 12.28 ]
  console_restored
}

@test "painter-bench runs the production build as exact-app.service does, but for vello's painter" {
  a_console
  bench painter-bench
  runs="$(grep "^systemd-run --user" "$CALLS")"
  [ "$(wc -l <<< "$runs")" -eq 4 ]
  [ "$(grep -o 'EXACT_PAINTER=[a-z]*' <<< "$runs" | paste -sd ' ')" = "EXACT_PAINTER=cpu EXACT_PAINTER=cpu EXACT_PAINTER=gpu EXACT_PAINTER=gpu" ]
  [ "$(grep -c -- "--setenv=NODEVICE_SELECT=1 .*--setenv=WAYLAND_DISPLAY=wayland-1 .*$WORK/home/.local/lib/exact-app/exact-app\$" <<< "$runs")" -eq 4 ]
}

@test "painter-bench writes dirty pages before it drops the page cache, and keeps Exact's tools" {
  a_console
  bench painter-bench
  [ "$(grep -c ^sync "$CALLS")" -eq 2 ]
  [ "$(grep -A1 ^sync "$CALLS" | grep -c '^sudo -n tee .*/proc/sys/vm/drop_caches$')" -eq 2 ]
  [ -e "$WORK/home/.cache/exact/binaryen/wasm-opt" ]
}

@test "painter-bench cancelled by INT, TERM or HUP starts the Console's HUD again" {
  local signal
  a_console
  for signal in INT:130 TERM:143 HUP:129; do
    : > "$CALLS"
    # During the third run, vello's cold one.
    echo '[ "$(grep -c "^systemd-run --user" "$FAKE_CALLS")" -ne 3 ] || kill -'"${signal%:*}"' "$PPID"' > "$FAKES/on-sleep"
    bench painter-bench
    [ "$status" -eq "${signal#*:}" ]
    [ -z "$output" ]
    [ "$(grep -c "^systemd-run --user" "$CALLS")" -eq 3 ]
    console_restored
  done
}

@test "painter-bench cancelled while it stops the Console's HUD starts it again" {
  a_console
  touch "$FAKES/term-at-stop"
  bench painter-bench
  [ "$status" -eq 143 ]
  console_restored
}

@test "painter-bench fails when its own HUD won't stop" {
  a_console
  touch "$FAKES/stop-fails.$HUD_UNIT"
  bench painter-bench
  fails "Connection timed out"
  [ -e "$FAKES/running.exact-app" ]
}

@test "painter-bench fails within 60 s when no window maps, and starts the Console's HUD again" {
  a_console
  touch "$FAKES/no-window"
  # Each look at the clock comes a second later, to spare the test 1,200 tries.
  cat > "$FAKES/on-sleep" <<'CODE'
awk '{printf "%.2f 1200.00\n", $1 + 0.95}' "$OMARCHY_ROOT/proc/uptime" > "$FAKES/uptime.new"
mv "$FAKES/uptime.new" "$OMARCHY_ROOT/proc/uptime"
CODE
  bench painter-bench
  fails "tiny-skia cold: no window of PID 777 within 60 s"
  [ "$(cut -d. -f1 "$ROOT/proc/uptime")" -eq 660 ]
  console_restored
}

@test "painter-bench doesn't trust the answer of a hyprctl that failed" {
  a_console
  touch "$FAKES/hyprctl-hangs"
  bench painter-bench
  fails "tiny-skia cold: hyprctl failed: "
  console_restored
}

@test "painter-bench fails when the window is first seen after 60 s" {
  a_console
  touch "$FAKES/hyprctl-slow"
  bench painter-bench
  fails "tiny-skia cold: the window mapped after more than 60 s"
  console_restored
}

@test "painter-bench fails at once when the HUD exits before its window maps" {
  a_console
  touch "$FAKES/hud-dies"
  bench painter-bench
  fails "tiny-skia cold: the HUD exited before its window mapped"
  console_restored
}

@test "painter-bench fails, and starts the Console's HUD again, when it can't make a cold start or start the HUD" {
  a_console
  touch "$FAKES/sudo-fails"
  bench painter-bench
  fails "can't drop the page cache"
  console_restored
  rm "$FAKES/sudo-fails"
  touch "$FAKES/run-fails"
  bench painter-bench
  fails "tiny-skia cold: systemd-run failed"
  console_restored
}

@test "painter-bench fails when the Console's HUD doesn't come back" {
  a_console
  touch "$FAKES/start-fails"
  bench painter-bench
  fails "the Console's HUD wasn't put back"
  rm "$FAKES/start-fails"
  touch "$FAKES/console-hud-dies"
  bench painter-bench
  fails "the Console's HUD: the HUD exited before its window mapped"
}

@test "painter-bench changes nothing without Hyprland, a production build or while another run holds the lock" {
  a_console
  exec 8> "$RUNTIME/m4-bench.lock"
  flock 8
  bench painter-bench
  fails "another painter-bench is running"
  exec 8>&-

  mv "$WORK/home/.local/lib/exact-app/exact-app" "$WORK/built"
  bench painter-bench
  fails "no production build at $WORK/home/.local/lib/exact-app/exact-app"
  mv "$WORK/built" "$WORK/home/.local/lib/exact-app/exact-app"

  rm "$RUNTIME/hypr/live_1700000000_1/hyprland.lock"
  bench painter-bench
  fails "no live Hyprland"
  run ! grep '^systemctl' "$CALLS"
  console_restored
}
