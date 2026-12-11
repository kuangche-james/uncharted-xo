#!/usr/bin/env bats
# check-pin.sh: warns, without failing, when the pinned arch-boxes build has
# left the mirror or is close to Arch's 90-day cleanup (#36, #42).

bats_require_minimum_version 1.5.0
load curl-helpers

# shellcheck source=../arch-boxes.pin
source "$GCP_DIR/arch-boxes.pin"
URL="$ARCH_BOXES_MIRROR/v$ARCH_BOXES_BUILD/Arch-Linux-x86_64-cloudimg-$ARCH_BOXES_BUILD.qcow2"
BUILD_DAY="${ARCH_BOXES_BUILD:0:4}-${ARCH_BOXES_BUILD:4:2}-${ARCH_BOXES_BUILD:6:2}"

setup() { setup_fake_curl; }
teardown() { teardown_fake_curl; }

given_mirror_has_pin() {
  serve "$URL" /dev/null
  serve "$URL.sig" /dev/null
}

# Runs the check as if today were $1 days after the pinned build.
check_on_day() {
  CHECK_PIN_TODAY="$(date -u -d "$BUILD_DAY + $1 days" +%F)" \
    run --separate-stderr "$GCP_DIR/check-pin.sh"
}

@test "a fresh pin that is still on the mirror passes without a warning" {
  given_mirror_has_pin

  check_on_day 10

  [ "$status" -eq 0 ]
  [[ "$output" == *"$ARCH_BOXES_BUILD is on the mirror"* ]]
  [[ "$output" != *"::warning"* ]]
}

@test "a pin that has left the mirror warns to bump ARCH_BOXES_BUILD, without failing" {
  check_on_day 10

  [ "$status" -eq 0 ]
  [[ "$output" == *"::warning"*"$ARCH_BOXES_BUILD is no longer on the mirror"* ]]
  [[ "$output" == *"bump ARCH_BOXES_BUILD"* ]]
}

@test "when the mirror can't be reached, says the pin was not checked rather than gone" {
  go_offline

  check_on_day 10

  [ "$status" -eq 0 ]
  [[ "$output" == *"::warning"*"could not reach"* ]]
  [[ "$output" != *"no longer on the mirror"* ]]
  [[ "$output" != *"is on the mirror"* ]]
}

@test "a pin over 75 days old warns early, while it is still on the mirror" {
  given_mirror_has_pin

  check_on_day 76

  [ "$status" -eq 0 ]
  [[ "$output" == *"::warning"*"76 days old"* ]]
  [[ "$output" == *"bump ARCH_BOXES_BUILD"* ]]
}

@test "a pin exactly 75 days old does not warn yet" {
  given_mirror_has_pin

  check_on_day 75

  [ "$status" -eq 0 ]
  [[ "$output" != *"::warning"* ]]
}

@test "the committed arch-boxes.asc is the pinned key, with the signing subkey expiring 2027-05-28" {
  export GNUPGHOME="$BATS_TEST_TMPDIR/gnupg"
  mkdir -m 700 "$GNUPGHOME"
  gpg -q --batch --import "$GCP_DIR/arch-boxes.asc"

  run gpg --batch --with-colons --list-keys

  [ "$(awk -F: '/^fpr/ {print $10; exit}' <<<"$output")" = "$ARCH_BOXES_FINGERPRINT" ]
  [ "$ARCH_BOXES_FINGERPRINT" = 1B9A16984A4E8CB448712D2AE0B78BF4326C6F8F ]
  [ "$(awk -F: '/^sub/ && $12 ~ /s/ {print $7}' <<<"$output" | xargs -I{} date -u -d @{} +%F)" = 2027-05-28 ]
}
