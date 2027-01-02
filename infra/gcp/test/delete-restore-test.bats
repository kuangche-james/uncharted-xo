#!/usr/bin/env bats
# delete-restore-test.sh: deletes the VM `up.sh --restore-test` made, and never
# the kept one (#187).

bats_require_minimum_version 1.5.0
load helpers

P=--project=uncharted-xo
Z=--zone=us-central1-a
KEPT=omarchy-exact-poc
VM=omarchy-restore-test

status_of() { printf '%s\n' compute instances list "$P" --zones=us-central1-a "--filter=name=$1" "--format=value(status)"; }
disk_of() { printf '%s\n' compute disks list "$P" --zones=us-central1-a "--filter=name=$1" "--format=value(name)"; }
mapfile -t STATUS < <(status_of "$VM")
mapfile -t DISK < <(disk_of "$VM")
mapfile -t KEPT_STATUS < <(status_of "$KEPT")
mapfile -t KEPT_DISK < <(disk_of "$KEPT")
VM_DELETE=(compute instances delete "$VM" "$P" "$Z" --quiet)
DISK_DELETE=(compute disks delete "$VM" "$P" "$Z" --quiet)

# No command that changes a VM or a disk may name the kept one.
teardown() {
  local touched
  touched="$(grep -E "compute (instances|disks) " "$FAKE_GCLOUD_DIR/calls.log" |
    grep -vE "compute (instances|disks) list " | grep -F "$KEPT" || true)"
  teardown_fake_gcloud
  [ -z "$touched" ] || { printf 'touched the kept VM:\n%s\n' "$touched" >&2; return 1; }
}

run_delete() {
  run --separate-stderr "$GCP_DIR/delete-restore-test.sh" "$@"
}

@test "deletes only the test VM, then proves it is gone and the kept one is there" {
  expect_gcloud --once --stdout RUNNING -- "${STATUS[@]}"
  expect_gcloud -- "${VM_DELETE[@]}"
  expect_gcloud -- "${DISK[@]}"
  expect_gcloud -- "${STATUS[@]}"
  expect_gcloud --stdout TERMINATED -- "${KEPT_STATUS[@]}"
  expect_gcloud --stdout "$KEPT" -- "${KEPT_DISK[@]}"

  run_delete <<< "$VM"

  [ "$status" -eq 0 ]
  calls_in_order STATUS VM_DELETE DISK STATUS DISK KEPT_STATUS KEPT_DISK
  [ "$(gcloud_calls | grep -c ' delete ')" -eq 1 ]
  [[ "$output" == *"✓ $VM is gone"* ]]
  [[ "$output" == *"✓ Disk $VM is gone"* ]]
  [[ "$output" == *"✓ $KEPT is still there (TERMINATED)"* ]]
  [[ "$output" == *"✓ Disk $KEPT is still there"* ]]
}

@test "deletes a test disk left behind without its VM" {
  expect_gcloud -- "${STATUS[@]}"
  expect_gcloud --once --stdout "$VM" -- "${DISK[@]}"
  expect_gcloud -- "${DISK_DELETE[@]}"
  expect_gcloud -- "${DISK[@]}"
  expect_gcloud --stdout TERMINATED -- "${KEPT_STATUS[@]}"
  expect_gcloud --stdout "$KEPT" -- "${KEPT_DISK[@]}"

  run_delete <<< "$VM"

  [ "$status" -eq 0 ]
  calls_in_order STATUS DISK DISK_DELETE STATUS DISK
}

@test "deletes nothing unless the owner types the test VM's name" {
  local answer
  for answer in "$KEPT" uncharted-xo yes; do
    run_delete <<< "$answer"
    [ "$status" -ne 0 ]
    [[ "$stderr" == *"Nothing was deleted"* ]]
  done
  run_delete < <(printf '%s' "$VM") # closes mid-line
  [ "$status" -ne 0 ]
  [ -z "$(gcloud_calls)" ]
}

@test "takes no arguments, so it can't be pointed at the kept VM" {
  run_delete "$KEPT" <<< "$VM"

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"Usage: delete-restore-test.sh"* ]]
  [ -z "$(gcloud_calls)" ]
}

@test "fails its proof when the kept VM or disk is missing, or the test one is still there" {
  expect_gcloud --stdout STOPPING -- "${STATUS[@]}"
  expect_gcloud -- "${VM_DELETE[@]}"
  expect_gcloud --once -- "${DISK[@]}"
  expect_gcloud --stdout "$VM" -- "${DISK[@]}"
  expect_gcloud -- "${KEPT_STATUS[@]}"
  expect_gcloud -- "${KEPT_DISK[@]}"

  run_delete <<< "$VM"

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"✗ $VM still exists"* ]]
  [[ "$stderr" == *"✗ Disk $VM still exists"* ]]
  [[ "$stderr" == *"✗ $KEPT doesn't exist"* ]]
  [[ "$stderr" == *"✗ Disk $KEPT doesn't exist"* ]]
}

@test "prints no proof when a lookup fails" {
  expect_gcloud -- "${STATUS[@]}"
  expect_gcloud -- "${DISK[@]}"
  expect_gcloud --exit 1 --stderr "ERROR: permission denied" -- "${KEPT_STATUS[@]}"

  run_delete <<< "$VM"

  [ "$status" -ne 0 ]
  [[ "$output" != *"✓"* ]]
}
