#!/usr/bin/env bash
# build-image.sh [--replace]: the owner runs this from their own machine,
# signed in with `gcloud auth login`, to build the arch-base-xo image from the
# arch-boxes build pinned in arch-boxes.pin. Background: issues #29, #36, #42.
#
# A throwaway Debian Spot builder, with no service account, downloads the
# pinned image, checks its signature and SHA256, writes it raw onto a blank
# 10 GB target disk, and reports through its xo/result guest attribute (see
# builder-startup.sh). This script then registers arch-base-xo from that disk
# with `images create --source-disk` and deletes the builder and the disk.
set -euo pipefail

GCP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null # arch-boxes.pin: four ARCH_BOXES_* variables
source "$GCP_DIR/arch-boxes.pin"
# shellcheck source=/dev/null # cleanup_on_exit
source "$GCP_DIR/../../tools/shell/cleanup.sh"

PROJECT=uncharted-xo
ZONE=us-central1-a
REGION=us-central1
IMAGE=arch-base-xo
BUILDER=arch-base-xo-builder
DISK=arch-base-xo-target
POLL_SECONDS="${BUILD_IMAGE_POLL_SECONDS:-15}"
WAIT_SECONDS="${BUILD_IMAGE_WAIT_SECONDS:-1800}" # the builder's max run
CALL_SECONDS="${BUILD_IMAGE_CALL_SECONDS:-600}" # any other gcloud call
PROBE_SECONDS=$((WAIT_SECONDS < 30 ? WAIT_SECONDS : 30)) # one gcloud answer

P=(--project="$PROJECT")
PZ=(--project="$PROJECT" --zone="$ZONE")

say() { printf '  %s\n' "$1"; }
warn() { printf '  ⚠ %s\n' "$1" >&2; }
# fail "..." prints why the script stopped, then exits non-zero.
fail() { printf '  ✗ %s\n' "$1" >&2; exit 1; }

# Every gcloud call but probe's goes through here, so a hung one can't leave the builder
# billing. Ctrl-C takes effect once the running call ends, and cleanup follows.
gcloud() {
  local status=0
  # Not --foreground: gcloud is a wrapper, and its Python must be stopped too.
  timeout -k 5 "$CALL_SECONDS" gcloud "$@" || status=$?
  case "$status" in
    124 | 137) warn "gcloud $1 $2 $3 didn't finish in $CALL_SECONDS seconds." ;;
  esac
  return "$status"
}

replace=no
case "${1:-}" in
  "") ;;
  --replace) replace=yes ;;
  *) fail "Unknown argument $1. Usage: build-image.sh [--replace]" ;;
esac

# gcloud() and probe() need it. macOS has none of its own.
command -v timeout >/dev/null || fail "This needs timeout, from GNU coreutils (brew install coreutils on macOS)."

say "Building $IMAGE from arch-boxes build $ARCH_BOXES_BUILD."
existing=$(gcloud compute images list "${P[@]}" --filter=name="$IMAGE" --format='value(name)')
if [[ -n "$existing" && "$replace" == no ]]; then
  fail "$IMAGE already exists. Rerun with --replace to rebuild it; the old image is deleted only after the new disk is verified."
fi

# Label values allow at most 63 characters, so the 64-character SHA256 is
# split over two labels; the description holds it whole.
IMAGE_CREATE=(compute images create "$IMAGE" "${P[@]}"
  --source-disk="$DISK" --source-disk-zone="$ZONE"
  --storage-location="$REGION" --architecture=X86_64
  "--labels=arch-boxes-build=${ARCH_BOXES_BUILD//./-},arch-boxes-sha256-a=${ARCH_BOXES_SHA256:0:32},arch-boxes-sha256-b=${ARCH_BOXES_SHA256:32}"
  --description="arch-boxes Arch-Linux-x86_64-cloudimg-$ARCH_BOXES_BUILD.qcow2 sha256 $ARCH_BOXES_SHA256")

# What exists right now, for cleanup.
disk_up=no     # the target disk exists
builder_up=no  # the builder exists, with the target disk attached (auto-delete)
keep_disk=no   # the disk holds a verified image: keep it for a retry
detaching=no   # a detach was tried, so the disk may no longer go with the builder
old_image=no   # with --replace: the old image still exists
unread=""      # set when a warning that something may still bill had no reader

# delete KIND NAME: deletes NAME, or says it may still be there.
# It returns 0 outright: in a trap, a bare return gives the status from before it.
# shellcheck disable=SC2329 # run by cleanup
delete() {
  gcloud compute "$1" delete "$2" "${PZ[@]}" --quiet && return 0
  warn "Couldn't confirm that $2 was deleted. If it still exists, it bills. Delete it with:"$'\n'"    gcloud compute $1 delete $2 ${PZ[*]}" || unread=yes
  return 1
}

# cleanup runs on every exit and deletes what this run created and still has:
# after a success only the target disk; after a failure, Ctrl-C, a dropped
# session or a closed output pipe everything but a verified target disk, which it
# keeps for a retry. Ctrl-C can't stop it, so each delete is bounded. A detach
# cut short counts as failed, so that disk goes too, and so does a verified one
# when nobody can read that it was kept, even if the old image is already gone:
# rebuilding it costs a few minutes, and a disk nobody knows about keeps billing.
# shellcheck disable=SC2329 # run by cleanup_on_exit
cleanup() {
  rm -f "$probe_err"
  if [[ "$builder_up" == yes ]]; then
    say "Deleting the builder $BUILDER and its disks."
    # The attached target disk goes with it (auto-delete=yes). If there is no
    # builder to delete, the disk is still there: delete it below.
    if delete instances "$BUILDER" && [[ "$detaching" == no ]]; then
      disk_up=no
    fi
  fi
  local kept="Kept the verified disk $DISK in $ZONE. To retry, run these, skipping any that gcloud says is already done:"
  [[ "$old_image" == yes ]] && kept+=$'\n'"    gcloud compute images delete $IMAGE ${P[*]}"
  kept+=$'\n'"    gcloud$(printf ' %q' "${IMAGE_CREATE[@]}")"
  kept+=$'\n'"    then delete the disk: gcloud compute disks delete $DISK ${PZ[*]}"
  # One warn, which fails when any line of it can't be written.
  if [[ "$disk_up" == yes ]] && ! { [[ "$keep_disk" == yes ]] && warn "$kept"; }; then
    say "Deleting the target disk $DISK."
    delete disks "$DISK"
  fi
  # A run that made the image still fails if nobody could read how this went.
  (( $1 != 0 )) || { say "Cleanup is done." && [[ -z "$unread" ]]; } || exit 141
}
probe_err=$(mktemp)
cleanup_on_exit cleanup

# Disks left by an earlier run (the target, or the builder's boot disk) would
# make the creates below fail. Refuse up front, so that from here on this run
# owns both names and cleanup may delete them even after an ambiguous create.
leftovers=$(gcloud compute disks list "${P[@]}" --zones="$ZONE" \
  --filter="name~^($BUILDER|$DISK)\$" --format='value(name)')
if [[ -n "$leftovers" ]]; then
  for d in $leftovers; do
    warn "Disk $d in $ZONE is left over from an earlier run. Delete it with:"
    warn "  gcloud compute disks delete $d ${PZ[*]}"
  done
  warn "If the builder VM still exists, delete it first: gcloud compute instances delete $BUILDER ${PZ[*]}"
  warn "If $DISK is a kept verified disk, you can instead finish that run with the retry commands it printed."
  exit 1
fi

disk_up=yes # set before the call: create can fail after the disk exists
gcloud compute disks create "$DISK" "${PZ[@]}" --size=10GB --type=pd-balanced
# Set before the call: create can fail (a timeout, say) after the VM exists.
builder_up=yes
gcloud compute instances create "$BUILDER" "${PZ[@]}" \
  --machine-type=e2-small --provisioning-model=SPOT \
  --instance-termination-action=DELETE --max-run-duration=30m \
  --no-service-account --no-scopes \
  --image-family=debian-13 --image-project=debian-cloud \
  --boot-disk-size=10GB --boot-disk-type=pd-balanced --boot-disk-auto-delete \
  "--disk=name=$DISK,device-name=target,auto-delete=yes" \
  "--metadata=enable-guest-attributes=TRUE,block-project-ssh-keys=TRUE,arch-boxes-mirror=$ARCH_BOXES_MIRROR,arch-boxes-build=$ARCH_BOXES_BUILD,arch-boxes-sha256=$ARCH_BOXES_SHA256,arch-boxes-fingerprint=$ARCH_BOXES_FINGERPRINT" \
  "--metadata-from-file=startup-script=$GCP_DIR/builder-startup.sh,arch-boxes-keyring=$GCP_DIR/arch-boxes.asc"

# probe ARG...: asks `gcloud compute instances ARG...` and puts the answer in
# ANSWER. Returns 1 when what it asked for was not found and 2 when gcloud gave
# no answer in time, with why in ANSWER. Another failure (sign-in, quota,
# network) counts as no answer once; the second in a row of the same question
# stops the run and shows gcloud's error.
failed="" # the questions whose last try failed (no declare -A: macOS has bash 3)
probe() {
  local status=0 error
  ANSWER=$(timeout -k 5 "$PROBE_SECONDS" gcloud compute instances "$@" 2>"$probe_err") || status=$?
  case "$status" in
    0) failed=${failed/<$1>/}; return 0 ;;
    124 | 137) ANSWER="gcloud didn't answer in $PROBE_SECONDS seconds"; return 2 ;;
  esac
  error=$(<"$probe_err")
  if [[ "$error" == *"was not found"* ]]; then failed=${failed/<$1>/}; return 1; fi
  [[ "$failed" != *"<$1>"* ]] || fail "Couldn't ask about the builder: $error"
  failed+="<$1>"
  ANSWER="gcloud failed: $error"
  return 2
}

# The deadline is read before every question. One already asked still gets its
# PROBE_SECONDS, so a slow answer near the end isn't taken for a missing one.
result="" builder=""
deadline=$((SECONDS + WAIT_SECONDS))
while ((SECONDS < deadline)); do
  status=0
  probe get-guest-attributes "$BUILDER" "${PZ[@]}" \
    --query-path=xo/result --format='value(value)' || status=$?
  if ((status == 2)); then
    seen="$ANSWER"
  else
    # The attribute is not found until the builder reports.
    seen="no result written yet"
    ((status == 0)) && result="$ANSWER"
  fi
  [[ -n "$result" ]] && break
  ((SECONDS < deadline)) || break
  # A preempted builder deletes itself (DELETE): stop waiting at once.
  status=0
  probe describe "$BUILDER" "${PZ[@]}" --format='value(status)' || status=$?
  case "$status" in
    0) builder="; the builder is $ANSWER" ;;
    1) fail "The builder $BUILDER is gone before reporting; Spot may have preempted it, or it reached its 30-minute limit. Rerun later." ;;
    2) builder="; asking about the builder: $ANSWER" ;;
  esac
  left=$((deadline - SECONDS))
  ((left > 0)) || break
  timeout "$left" sleep "$POLL_SECONDS" || true # no pause past the deadline
done

case "$result" in
  "") fail "No result from the builder after $WAIT_SECONDS seconds (last seen: $seen$builder). Its serial console may say why: gcloud compute instances get-serial-port-output $BUILDER ${PZ[*]}" ;;
  "ok $ARCH_BOXES_SHA256") say "✓ The builder verified the signature and SHA256 and wrote the disk." ;;
  pin-gone)
    fail "Build $ARCH_BOXES_BUILD is no longer on $ARCH_BOXES_MIRROR (Arch deletes builds after about 90 days). Pick a newer build and bump ARCH_BOXES_BUILD and ARCH_BOXES_SHA256 in infra/gcp/arch-boxes.pin, then rerun." ;;
  ok\ *) fail "The builder verified SHA256 ${result#ok }, which does not match the pinned SHA256 $ARCH_BOXES_SHA256. Nothing was replaced." ;;
  *) fail "The builder reported '$result' (see builder-startup.sh). Nothing was replaced." ;;
esac

[[ -n "$existing" ]] && old_image=yes
detaching=yes
gcloud compute instances detach-disk "$BUILDER" "${PZ[@]}" --disk="$DISK"
keep_disk=yes
gcloud compute instances delete "$BUILDER" "${PZ[@]}" --quiet
builder_up=no
if [[ -n "$existing" ]]; then
  say "Deleting the old $IMAGE (GCE images can't be renamed)."
  gcloud compute images delete "$IMAGE" "${P[@]}" --quiet
  old_image=no
fi
gcloud "${IMAGE_CREATE[@]}"
keep_disk=no # done with: cleanup deletes the disk, out of reach of a Ctrl-C
say "✓ $IMAGE is ready."
