#!/usr/bin/env bats
# build-image.sh: builds arch-base-xo on a throwaway Spot builder (#36, #42).

bats_require_minimum_version 1.5.0
load helpers

# The pinned build, read from the same file the script reads.
# shellcheck source=../arch-boxes.pin
source "$GCP_DIR/arch-boxes.pin"

P=--project=uncharted-xo
Z=--zone=us-central1-a
BUILDER=arch-base-xo-builder
DISK=arch-base-xo-target

DISK_CREATE=(compute disks create "$DISK" "$P" "$Z" --size=10GB --type=pd-balanced)
BUILDER_CREATE=(compute instances create "$BUILDER" "$P" "$Z"
  --machine-type=e2-small --provisioning-model=SPOT
  --instance-termination-action=DELETE --max-run-duration=30m
  --no-service-account --no-scopes
  --image-family=debian-13 --image-project=debian-cloud
  --boot-disk-size=10GB --boot-disk-type=pd-balanced --boot-disk-auto-delete
  "--disk=name=$DISK,device-name=target,auto-delete=yes"
  "--metadata=enable-guest-attributes=TRUE,block-project-ssh-keys=TRUE,arch-boxes-mirror=$ARCH_BOXES_MIRROR,arch-boxes-build=$ARCH_BOXES_BUILD,arch-boxes-sha256=$ARCH_BOXES_SHA256,arch-boxes-fingerprint=$ARCH_BOXES_FINGERPRINT"
  "--metadata-from-file=startup-script=$GCP_DIR/builder-startup.sh,arch-boxes-keyring=$GCP_DIR/arch-boxes.asc")
RESULT=(compute instances get-guest-attributes "$BUILDER" "$P" "$Z"
  --query-path=xo/result "--format=value(value)")
STATUS=(compute instances describe "$BUILDER" "$P" "$Z" "--format=value(status)")
DETACH=(compute instances detach-disk "$BUILDER" "$P" "$Z" "--disk=$DISK")
BUILDER_DELETE=(compute instances delete "$BUILDER" "$P" "$Z" --quiet)
DISK_DELETE=(compute disks delete "$DISK" "$P" "$Z" --quiet)
IMAGE_LIST=(compute images list "$P" --filter=name=arch-base-xo "--format=value(name)")
LEFTOVERS=(compute disks list "$P" --zones=us-central1-a "--filter=name~^($BUILDER|$DISK)\$" "--format=value(name)")
IMAGE_DELETE=(compute images delete arch-base-xo "$P" --quiet)
IMAGE_CREATE=(compute images create arch-base-xo "$P"
  "--source-disk=$DISK" --source-disk-zone=us-central1-a
  --storage-location=us-central1 --architecture=X86_64
  "--labels=arch-boxes-build=${ARCH_BOXES_BUILD//./-},arch-boxes-sha256-a=${ARCH_BOXES_SHA256:0:32},arch-boxes-sha256-b=${ARCH_BOXES_SHA256:32}"
  "--description=arch-boxes Arch-Linux-x86_64-cloudimg-$ARCH_BOXES_BUILD.qcow2 sha256 $ARCH_BOXES_SHA256")

# arch-base-xo exists (yes) or not (no).
given_image() {
  if [[ "$1" == yes ]]; then
    expect_gcloud --stdout arch-base-xo -- "${IMAGE_LIST[@]}"
  else
    expect_gcloud -- "${IMAGE_LIST[@]}"
  fi
}

# The builder starts and reports $1 in its xo/result guest attribute.
given_builder_reports() {
  expect_gcloud -- "${LEFTOVERS[@]}"
  expect_gcloud -- "${DISK_CREATE[@]}"
  expect_gcloud -- "${BUILDER_CREATE[@]}"
  expect_gcloud --stdout "$1" -- "${RESULT[@]}"
}

run_script() {
  BUILD_IMAGE_POLL_SECONDS=0 BUILD_IMAGE_MAX_POLLS=3 \
    run --separate-stderr "$GCP_DIR/build-image.sh" "$@"
}

# calls_in_order ARRAY_NAME... checks each command was called, in that order.
calls_in_order() {
  local name calls line want
  calls="$(gcloud_calls)"
  for name in "$@"; do
    local -n cmd="$name"
    want="${cmd[*]}"
    line="$(grep -nxF -- "$want" <<<"$calls" | head -n1 | cut -d: -f1)"
    [[ -n "$line" ]] || { printf 'not called: %s\n' "$want" >&2; return 1; }
    calls="$(tail -n +"$((line + 1))" <<<"$calls")"
  done
}

@test "builds arch-base-xo from a verified disk, then deletes the builder and disk" {
  given_image no
  given_builder_reports "ok $ARCH_BOXES_SHA256"
  expect_gcloud -- "${DETACH[@]}"
  expect_gcloud -- "${BUILDER_DELETE[@]}"
  expect_gcloud -- "${IMAGE_CREATE[@]}"
  expect_gcloud -- "${DISK_DELETE[@]}"

  run_script

  [ "$status" -eq 0 ]
  calls_in_order IMAGE_LIST DISK_CREATE BUILDER_CREATE RESULT DETACH \
    BUILDER_DELETE IMAGE_CREATE DISK_DELETE
  [[ "$(gcloud_calls)" != *"images import"* ]]
  [[ "$output" == *"arch-base-xo is ready"* ]]
}

@test "refuses when arch-base-xo exists and --replace was not passed, creating nothing" {
  given_image yes

  run_script

  [ "$status" -ne 0 ]
  [[ "$output$stderr" == *"arch-base-xo already exists"* ]]
  [[ "$output$stderr" == *"--replace"* ]]
  [ "$(gcloud_calls)" = "${IMAGE_LIST[*]}" ]
}

@test "with --replace, deletes the old image only after the builder verified the new disk" {
  given_image yes
  given_builder_reports "ok $ARCH_BOXES_SHA256"
  expect_gcloud -- "${DETACH[@]}"
  expect_gcloud -- "${BUILDER_DELETE[@]}"
  expect_gcloud -- "${IMAGE_DELETE[@]}"
  expect_gcloud -- "${IMAGE_CREATE[@]}"
  expect_gcloud -- "${DISK_DELETE[@]}"

  run_script --replace

  [ "$status" -eq 0 ]
  calls_in_order IMAGE_LIST BUILDER_CREATE RESULT DETACH \
    BUILDER_DELETE IMAGE_DELETE IMAGE_CREATE DISK_DELETE
}

@test "when the pinned build is gone from the mirror, says to bump ARCH_BOXES_BUILD and cleans up" {
  given_image yes
  given_builder_reports pin-gone
  # Deleting the builder also deletes the attached target disk (auto-delete=yes).
  expect_gcloud -- "${BUILDER_DELETE[@]}"

  run_script --replace

  [ "$status" -ne 0 ]
  [[ "$output$stderr" == *"bump ARCH_BOXES_BUILD"* ]]
  [[ "$output$stderr" == *"infra/gcp/arch-boxes.pin"* ]]
  calls_in_order RESULT BUILDER_DELETE
  [[ "$(gcloud_calls)" != *"images delete"* ]]
  [[ "$(gcloud_calls)" != *"images create"* ]]
}

@test "when the builder reports a bad signature, keeps the old image and deletes the builder" {
  given_image yes
  given_builder_reports bad-signature
  expect_gcloud -- "${BUILDER_DELETE[@]}"

  run_script --replace

  [ "$status" -ne 0 ]
  [[ "$output$stderr" == *"bad-signature"* ]]
  [[ "$(gcloud_calls)" != *"images delete"* ]]
  [[ "$(gcloud_calls)" != *"images create"* ]]
  [[ "$(gcloud_calls)" != *"detach-disk"* ]]
}

@test "when the builder verified a different SHA256 than the pin, refuses to use the disk" {
  given_image no
  given_builder_reports "ok 0000000000000000000000000000000000000000000000000000000000000000"
  expect_gcloud -- "${BUILDER_DELETE[@]}"

  run_script

  [ "$status" -ne 0 ]
  [[ "$output$stderr" == *"does not match the pinned SHA256"* ]]
  [[ "$(gcloud_calls)" != *"images create"* ]]
}

@test "when the builder never reports, gives up after the last poll and deletes it" {
  given_image no
  given_builder_reports ""
  expect_gcloud --stdout RUNNING -- "${STATUS[@]}"
  expect_gcloud -- "${BUILDER_DELETE[@]}"

  run_script

  [ "$status" -ne 0 ]
  [[ "$output$stderr" == *"No result from the builder"* ]]
  [ "$(grep -cxF -- "${RESULT[*]}" <(gcloud_calls))" -eq 3 ]
  [[ "$(gcloud_calls)" != *"images create"* ]]
}

@test "when only images create fails, keeps the verified disk and prints the retry command" {
  given_image no
  given_builder_reports "ok $ARCH_BOXES_SHA256"
  expect_gcloud -- "${DETACH[@]}"
  expect_gcloud -- "${BUILDER_DELETE[@]}"
  expect_gcloud --exit 1 --stderr "ERROR: (gcloud.compute.images.create) quota exceeded" \
    -- "${IMAGE_CREATE[@]}"

  run_script

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"quota exceeded"* ]]
  [[ "$output$stderr" == *"Kept the verified disk $DISK"* ]]
  [[ "$stderr" == *"gcloud compute images create arch-base-xo"*"--labels=arch-boxes-build="* ]]
  [[ "$(gcloud_calls)" != *"disks delete"* ]]
  [ "$(grep -cxF -- "${BUILDER_DELETE[*]}" <(gcloud_calls))" -eq 1 ]
}

@test "when the build fails before the builder exists, deletes the target disk" {
  given_image no
  expect_gcloud -- "${LEFTOVERS[@]}"
  expect_gcloud -- "${DISK_CREATE[@]}"
  expect_gcloud --exit 1 --stderr "ERROR: (gcloud.compute.instances.create) ZONE_RESOURCE_POOL_EXHAUSTED" \
    -- "${BUILDER_CREATE[@]}"
  expect_gcloud --exit 1 --stderr "ERROR: (gcloud.compute.instances.delete) not found" \
    -- "${BUILDER_DELETE[@]}"
  expect_gcloud -- "${DISK_DELETE[@]}"

  run_script

  [ "$status" -ne 0 ]
  calls_in_order DISK_CREATE BUILDER_CREATE BUILDER_DELETE DISK_DELETE
}

@test "when the builder disappears while waiting (preempted), stops at once and keeps the old image" {
  given_image yes
  given_builder_reports ""
  expect_gcloud --exit 1 --stderr "ERROR: (gcloud.compute.instances.describe) Could not fetch resource: not found" \
    -- "${STATUS[@]}"
  expect_gcloud --exit 1 -- "${BUILDER_DELETE[@]}"
  expect_gcloud -- "${DISK_DELETE[@]}"

  run_script --replace

  [ "$status" -ne 0 ]
  [[ "$output$stderr" == *"builder $BUILDER is gone"* ]]
  [ "$(grep -cxF -- "${RESULT[*]}" <(gcloud_calls))" -eq 1 ]
  [[ "$(gcloud_calls)" != *"images delete"* ]]
}

@test "with --replace, when deleting the old image fails, the retry steps start with that delete" {
  given_image yes
  given_builder_reports "ok $ARCH_BOXES_SHA256"
  expect_gcloud -- "${DETACH[@]}"
  expect_gcloud -- "${BUILDER_DELETE[@]}"
  expect_gcloud --exit 1 --stderr "ERROR: (gcloud.compute.images.delete) PERMISSION_DENIED" \
    -- "${IMAGE_DELETE[@]}"

  run_script --replace

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"Kept the verified disk $DISK"* ]]
  [[ "$stderr" == *"gcloud compute images delete arch-base-xo"*"gcloud compute images create arch-base-xo"* ]]
}

@test "when the image is created but deleting the disk fails, reports the image ready and says to delete the disk" {
  given_image no
  given_builder_reports "ok $ARCH_BOXES_SHA256"
  expect_gcloud -- "${DETACH[@]}"
  expect_gcloud -- "${BUILDER_DELETE[@]}"
  expect_gcloud -- "${IMAGE_CREATE[@]}"
  expect_gcloud --exit 1 --stderr "ERROR: (gcloud.compute.disks.delete) backendError" -- "${DISK_DELETE[@]}"

  run_script

  [ "$status" -eq 0 ]
  [[ "$output" == *"arch-base-xo is ready"* ]]
  [[ "$stderr" == *"gcloud compute disks delete $DISK"* ]]
  [[ "$stderr" != *"retry"* ]]
}

@test "when detaching the disk fails, deletes the builder and then the disk explicitly" {
  given_image no
  given_builder_reports "ok $ARCH_BOXES_SHA256"
  expect_gcloud --exit 1 --stderr "ERROR: (gcloud.compute.instances.detach-disk) timeout" -- "${DETACH[@]}"
  expect_gcloud -- "${BUILDER_DELETE[@]}"
  expect_gcloud -- "${DISK_DELETE[@]}"

  run_script

  [ "$status" -ne 0 ]
  calls_in_order DETACH BUILDER_DELETE DISK_DELETE
  [[ "$(gcloud_calls)" != *"images create"* ]]
}

@test "when a disk from an earlier run is left over, stops before creating anything and says how to clear it" {
  given_image no
  expect_gcloud --stdout "$DISK" -- "${LEFTOVERS[@]}"

  run_script

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"$DISK"*"left over"* ]]
  [[ "$stderr" == *"gcloud compute disks delete $DISK"* ]]
  [[ "$(gcloud_calls)" != *"create"* ]]
}

@test "a left-over builder boot disk gets its own delete command" {
  given_image no
  expect_gcloud --stdout "$BUILDER" -- "${LEFTOVERS[@]}"

  run_script

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"gcloud compute disks delete $BUILDER"* ]]
  [[ "$(gcloud_calls)" != *"create"* ]]
  [[ "$(gcloud_calls)" != *"delete"* ]]
}

@test "when creating the target disk fails, still tries to delete it, since this run owns that name" {
  given_image no
  expect_gcloud -- "${LEFTOVERS[@]}"
  expect_gcloud --exit 1 --stderr "ERROR: (gcloud.compute.disks.create) timed out" -- "${DISK_CREATE[@]}"
  expect_gcloud -- "${DISK_DELETE[@]}"

  run_script

  [ "$status" -ne 0 ]
  calls_in_order DISK_CREATE DISK_DELETE
}
