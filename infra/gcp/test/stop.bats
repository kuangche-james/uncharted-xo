#!/usr/bin/env bats
# stop.sh: stops the VM after a session and proves it costs nothing (#44; #30, #39).

bats_require_minimum_version 1.5.0
load helpers

P=--project=uncharted-xo
Z=--zone=us-central1-a
VM=omarchy-exact-poc

STATUS=(compute instances list "$P" --zones=us-central1-a "--filter=name=$VM" "--format=value(status)")
VM_STOP=(compute instances stop "$VM" "$P" "$Z")
# Status and external IP after the stop, tab-separated.
PROOF=(compute instances describe "$VM" "$P" "$Z"
  "--format=value(status,networkInterfaces[0].accessConfigs[0].natIP)")
ADDRESSES=(compute addresses list "$P" --filter=addressType=EXTERNAL "--format=value(name,address,region.basename())")

run_stop() {
  run --separate-stderr "$GCP_DIR/stop.sh" "$@"
}

@test "stops a running VM, then proves it is TERMINATED with no external IP and no static addresses" {
  expect_gcloud --stdout RUNNING -- "${STATUS[@]}"
  expect_gcloud -- "${VM_STOP[@]}"
  expect_gcloud --stdout $'TERMINATED\t' -- "${PROOF[@]}"
  expect_gcloud -- "${ADDRESSES[@]}"

  run_stop

  [ "$status" -eq 0 ]
  calls_in_order STATUS VM_STOP PROOF ADDRESSES
  [[ "$output" == *"✓ $VM is TERMINATED"* ]]
  [[ "$output" == *"✓ $VM has no external IP"* ]]
  [[ "$output" == *"✓ The project has no reserved static addresses"* ]]
}

@test "a rerun on a stopped VM says so, stops nothing and still prints the proof" {
  expect_gcloud --stdout TERMINATED -- "${STATUS[@]}"
  expect_gcloud --stdout $'TERMINATED\t' -- "${PROOF[@]}"
  expect_gcloud -- "${ADDRESSES[@]}"

  run_stop

  [ "$status" -eq 0 ]
  [[ "$output" == *"$VM is already stopped"* ]]
  [[ "$(gcloud_calls)" != *"instances stop"* ]]
  [[ "$output" == *"✓ $VM is TERMINATED"* ]]
}

@test "when the VM doesn't exist, says so and still checks for static addresses" {
  expect_gcloud -- "${STATUS[@]}"
  expect_gcloud -- "${ADDRESSES[@]}"

  run_stop

  [ "$status" -eq 0 ]
  [[ "$output" == *"$VM doesn't exist, so there is nothing to stop"* ]]
  [[ "$output" == *"✓ The project has no reserved static addresses"* ]]
  [[ "$(gcloud_calls)" != *"instances stop"* ]]
}

@test "fails the proof when the project still has a reserved static address, and says how to release it" {
  expect_gcloud --stdout TERMINATED -- "${STATUS[@]}"
  expect_gcloud --stdout $'TERMINATED\t' -- "${PROOF[@]}"
  expect_gcloud --stdout $'poc-ip\t34.1.2.3\tus-central1' -- "${ADDRESSES[@]}"

  run_stop

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"✗ The project has reserved static addresses"* ]]
  [[ "$stderr" == *"gcloud compute addresses delete poc-ip $P --region=us-central1"* ]]
}

@test "fails the proof when the stopped VM still has an external IP" {
  expect_gcloud --stdout TERMINATED -- "${STATUS[@]}"
  expect_gcloud --stdout $'TERMINATED\t34.1.2.3' -- "${PROOF[@]}"
  expect_gcloud -- "${ADDRESSES[@]}"

  run_stop

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"✗ $VM still has external IP 34.1.2.3"* ]]
  [[ "$output" == *"✓ The project has no reserved static addresses"* ]]
}

@test "fails the proof when the VM is not TERMINATED after the stop" {
  expect_gcloud --stdout RUNNING -- "${STATUS[@]}"
  expect_gcloud -- "${VM_STOP[@]}"
  expect_gcloud --stdout $'STOPPING\t' -- "${PROOF[@]}"
  expect_gcloud -- "${ADDRESSES[@]}"

  run_stop

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"✗ $VM is STOPPING, not TERMINATED"* ]]
}

@test "fails before printing any check when listing the static addresses fails" {
  expect_gcloud --stdout TERMINATED -- "${STATUS[@]}"
  expect_gcloud --stdout $'TERMINATED\t' -- "${PROOF[@]}"
  expect_gcloud --exit 1 --stderr "ERROR: permission denied" -- "${ADDRESSES[@]}"

  run_stop

  [ "$status" -ne 0 ]
  [[ "$output" != *"✓"* ]]
}

@test "fails instead of printing a proof when gcloud can't describe the VM" {
  expect_gcloud --stdout TERMINATED -- "${STATUS[@]}"
  expect_gcloud --exit 1 --stderr "ERROR: permission denied" -- "${PROOF[@]}"

  run_stop

  [ "$status" -ne 0 ]
  [[ "$output" != *"✓"* ]]
}

@test "says how to release a global static address too" {
  expect_gcloud -- "${STATUS[@]}"
  expect_gcloud --stdout $'poc-global\t34.9.9.9' -- "${ADDRESSES[@]}"

  run_stop

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"gcloud compute addresses delete poc-global $P --global"* ]]
}

@test "a rerun while the VM is still stopping sends no second stop and says to rerun" {
  expect_gcloud --stdout STOPPING -- "${STATUS[@]}"
  expect_gcloud --stdout $'STOPPING\t34.1.2.3' -- "${PROOF[@]}"
  expect_gcloud -- "${ADDRESSES[@]}"

  run_stop

  [ "$status" -ne 0 ]
  [[ "$(gcloud_calls)" != *"instances stop"* ]]
  [[ "$stderr" == *"✗ $VM is STOPPING, not TERMINATED. Rerun stop.sh in a minute"* ]]
  # A stopping VM can still hold its ephemeral IP, so it isn't called static.
  [[ "$stderr" == *"✗ $VM still has external IP 34.1.2.3"* ]]
  [[ "$stderr" != *"static address. Release"* ]]
}

@test "stops a suspended VM" {
  expect_gcloud --stdout SUSPENDED -- "${STATUS[@]}"
  expect_gcloud -- "${VM_STOP[@]}"
  expect_gcloud --stdout $'TERMINATED\t' -- "${PROOF[@]}"
  expect_gcloud -- "${ADDRESSES[@]}"

  run_stop

  [ "$status" -eq 0 ]
  calls_in_order STATUS VM_STOP
}
