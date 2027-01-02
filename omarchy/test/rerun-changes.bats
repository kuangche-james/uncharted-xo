#!/usr/bin/env bats
# rerun-changes.sh decides whether container.sh's second setup.sh run changed
# anything (#191). Each test gives it two snapshots, as container.sh takes them.

setup() {
  WORK="$(mktemp -d)"
  mkdir "$WORK/before"
  printf '%s\n' '/etc/uncharted-xo/pulse.env f 41 644 1798264740.5 ' \
    '5d41402abc4b2a76b9719d911017c592  /etc/uncharted-xo/pulse.env' 'arch seat video' > "$WORK/before/state"
  printf '%s\n' 'jq 1.8.1-1' 'libnl 3.12.0-1' 'seatd 0.9.1-1' > "$WORK/before/packages"
  cp -r "$WORK/before" "$WORK/after"
}

teardown() {
  rm -rf "$WORK"
}

compare() {
  run "$BATS_TEST_DIRNAME/rerun-changes.sh" "$WORK/before" "$WORK/after"
}

@test "a rerun that changed nothing passes and prints nothing" {
  compare
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "a version Arch published between the runs passes and is printed" {
  sed -i 's/3.12.0-1/3.12.0-2/' "$WORK/after/packages"
  compare
  [ "$status" -eq 0 ]
  [[ "$output" == *"libnl 3.12.0-1 -> 3.12.0-2"* ]]
  [[ "$output" != *jq* ]]
}

@test "a package the second run added or removed fails and is printed" {
  echo 'zlib 1.3.1-2' >> "$WORK/after/packages"
  compare
  [ "$status" -ne 0 ]
  [[ "$output" == *"> zlib"* ]]

  grep -v seatd "$WORK/before/packages" > "$WORK/after/packages"
  compare
  [ "$status" -ne 0 ]
  [[ "$output" == *"< seatd"* ]]
}

@test "any other change fails and is printed, whatever the packages did" {
  sed -i 's/3.12.0-1/3.12.0-2/' "$WORK/after/packages"
  sed -i 's/ 644 / 600 /' "$WORK/after/state"
  compare
  [ "$status" -ne 0 ]
  [[ "$output" == *"> /etc/uncharted-xo/pulse.env f 41 600"* ]]
}

@test "a snapshot that is missing or empty fails" {
  : > "$WORK/before/packages"
  : > "$WORK/after/packages"
  compare
  [ "$status" -ne 0 ]
  rm -r "$WORK/after"
  compare
  [ "$status" -ne 0 ]
}
