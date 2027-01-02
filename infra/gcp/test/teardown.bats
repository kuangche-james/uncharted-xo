#!/usr/bin/env bats
# teardown.sh: deletes everything up.sh and build-image.sh made (#44; #30).

bats_require_minimum_version 1.5.0
load helpers

P=--project=uncharted-xo
Z=--zone=us-central1-a
VM=omarchy-exact-poc

STATUS=(compute instances list "$P" --zones=us-central1-a "--filter=name=$VM" "--format=value(status)")
VM_DELETE=(compute instances delete "$VM" "$P" "$Z" --quiet)
DISK_LIST=(compute disks list "$P" --zones=us-central1-a "--filter=name=$VM" "--format=value(name)")
DISK_DELETE=(compute disks delete "$VM" "$P" "$Z" --quiet)
SCHEDULE_LIST=(compute resource-policies list "$P" --filter=name=exact-poc-nightly-stop "--format=value(name)")
SCHEDULE_DELETE=(compute resource-policies delete exact-poc-nightly-stop "$P" --region=us-central1 --quiet)
FW_LIST=(compute firewall-rules list "$P" --filter=name=exact-poc-allow-iap-ssh "--format=value(name)")
FW_DELETE=(compute firewall-rules delete exact-poc-allow-iap-ssh "$P" --quiet)
IMAGE_LIST=(compute images list "$P" --filter=name=arch-base-xo "--format=value(name)")
IMAGE_DELETE=(compute images delete arch-base-xo "$P" --quiet)

# The restore test's VM and disk (#187), which teardown.sh looks for before it
# deletes anything. In every test but the last two there are none.
TEST_VM=omarchy-restore-test
TEST_STATUS=("${STATUS[@]/$VM/$TEST_VM}")
TEST_DISK=("${DISK_LIST[@]/$VM/$TEST_VM}")
setup() {
  setup_fake_gcloud
  expect_gcloud -- "${TEST_STATUS[@]}"
  expect_gcloud -- "${TEST_DISK[@]}"
}

# Everything up.sh and build-image.sh made is there. The boot disk goes with
# the VM (auto-delete), so the disk listing after it is empty.
given_everything() {
  expect_gcloud --stdout TERMINATED -- "${STATUS[@]}"
  expect_gcloud -- "${VM_DELETE[@]}"
  expect_gcloud -- "${DISK_LIST[@]}"
  expect_gcloud --stdout exact-poc-nightly-stop -- "${SCHEDULE_LIST[@]}"
  expect_gcloud -- "${SCHEDULE_DELETE[@]}"
  expect_gcloud --stdout exact-poc-allow-iap-ssh -- "${FW_LIST[@]}"
  expect_gcloud -- "${FW_DELETE[@]}"
  expect_gcloud --stdout arch-base-xo -- "${IMAGE_LIST[@]}"
  expect_gcloud -- "${IMAGE_DELETE[@]}"
}

run_teardown() {
  run --separate-stderr "$GCP_DIR/teardown.sh" "$@"
}

@test "deletes nothing unless the owner types the project name" {
  run_teardown <<< "yes"

  [ "$status" -ne 0 ]
  [[ "$output" == *"Type uncharted-xo to delete"* ]]
  [[ "$stderr" == *"Nothing was deleted"* ]]
  [ -z "$(gcloud_calls)" ]
}

@test "deletes nothing when stdin closes before an answer" {
  run_teardown < /dev/null

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"Nothing was deleted"* ]]
  [ -z "$(gcloud_calls)" ]
}

@test "deletes nothing when stdin closes mid-line, even after the project name" {
  run_teardown < <(printf 'uncharted-xo')

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"Nothing was deleted"* ]]
  [ -z "$(gcloud_calls)" ]
}

@test "deletes the VM first, then the schedule, the firewall rule and the image, and keeps the budget" {
  given_everything

  run_teardown <<< "uncharted-xo"

  [ "$status" -eq 0 ]
  calls_in_order STATUS VM_DELETE DISK_LIST SCHEDULE_LIST SCHEDULE_DELETE \
    FW_LIST FW_DELETE IMAGE_LIST IMAGE_DELETE
  [[ "$(gcloud_calls)" != *budgets* ]]
  [[ "$output" == *"The NTD 100 budget is kept"* ]]
}

@test "a rerun after everything is gone reports each resource as already gone and deletes nothing" {
  expect_gcloud -- "${STATUS[@]}"
  expect_gcloud -- "${DISK_LIST[@]}"
  expect_gcloud -- "${SCHEDULE_LIST[@]}"
  expect_gcloud -- "${FW_LIST[@]}"
  expect_gcloud -- "${IMAGE_LIST[@]}"

  run_teardown <<< "uncharted-xo"

  [ "$status" -eq 0 ]
  [[ "$output" == *"$VM is already gone"* ]]
  [[ "$output" == *"exact-poc-nightly-stop is already gone"* ]]
  [[ "$output" == *"exact-poc-allow-iap-ssh is already gone"* ]]
  [[ "$output" == *"arch-base-xo is already gone"* ]]
  [[ "$(gcloud_calls)" != *" delete "* ]]
}

@test "deletes a boot disk the VM left behind" {
  expect_gcloud -- "${STATUS[@]}"
  expect_gcloud --stdout "$VM" -- "${DISK_LIST[@]}"
  expect_gcloud -- "${DISK_DELETE[@]}"
  expect_gcloud -- "${SCHEDULE_LIST[@]}"
  expect_gcloud -- "${FW_LIST[@]}"
  expect_gcloud -- "${IMAGE_LIST[@]}"

  run_teardown <<< "uncharted-xo"

  [ "$status" -eq 0 ]
  calls_in_order DISK_LIST DISK_DELETE
}

@test "stops before deleting anything further when a listing fails" {
  expect_gcloud -- "${STATUS[@]}"
  expect_gcloud -- "${DISK_LIST[@]}"
  expect_gcloud --exit 1 --stderr "ERROR: permission denied" -- "${SCHEDULE_LIST[@]}"

  run_teardown <<< "uncharted-xo"

  [ "$status" -ne 0 ]
  [[ "$output" != *"exact-poc-nightly-stop is already gone"* ]]
  [[ "$(gcloud_calls)" != *firewall-rules* ]]
}

@test "stops before deleting the schedule when deleting the VM fails" {
  expect_gcloud --stdout RUNNING -- "${STATUS[@]}"
  expect_gcloud --exit 1 --stderr "ERROR: quota" -- "${VM_DELETE[@]}"

  run_teardown <<< "uncharted-xo"

  [ "$status" -ne 0 ]
  [[ "$(gcloud_calls)" != *resource-policies* ]]
}

# teardown.sh asks for the project name, finds the test VM's status $1 and
# disk $2, and must then stop.
teardown_refuses() {
  rm -r "$FAKE_GCLOUD_DIR"/expect/* # the "no test VM" answers from setup
  expect_gcloud --stdout "$1" -- "${TEST_STATUS[@]}"
  expect_gcloud --stdout "$2" -- "${TEST_DISK[@]}"

  run_teardown <<< "uncharted-xo"

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"delete-restore-test.sh"* ]]
  [[ "$stderr" == *"Nothing was deleted"* ]]
  [[ "$(gcloud_calls)" != *" delete "* ]]
}

@test "deletes nothing while the test VM exists" {
  teardown_refuses TERMINATED "$TEST_VM"
}

@test "deletes nothing while the test VM's disk is left behind" {
  teardown_refuses "" "$TEST_VM"
}
