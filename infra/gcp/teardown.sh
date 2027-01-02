#!/usr/bin/env bash
# teardown.sh: deletes everything up.sh and build-image.sh made. Run it only
# with the owner's explicit approval, after a clean restore is proven, signed
# in with `gcloud auth login`. The NTD 100 budget is kept.
# Background: issues #30, #44, #114.
set -euo pipefail

PROJECT=uncharted-xo
REGION=us-central1
ZONE=us-central1-a
VM=omarchy-exact-poc
RESTORE_TEST_VM=omarchy-restore-test
IMAGE=arch-base-xo
FIREWALL=exact-poc-allow-iap-ssh
SCHEDULE=exact-poc-nightly-stop

P=(--project="$PROJECT")
PZ=(--project="$PROJECT" --zone="$ZONE")

say() { printf '  %s\n' "$1"; }
# fail "..." prints why the script stopped, then exits non-zero.
fail() { printf '  ✗ %s\n' "$1" >&2; exit 1; }

say "This deletes the VM and its disk, the nightly schedule, the IAP firewall rule and the arch-base-xo image."
printf '  Type %s to delete them: ' "$PROJECT"
# Only a whole line counts: input that ends mid-line is not an answer.
answer=""
if ! read -r answer || [[ "$answer" != "$PROJECT" ]]; then
  fail "Nothing was deleted."
fi

# A restore test's VM (#187) uses the schedule too, so that couldn't be deleted,
# and the VM or its disk would stay behind, billing.
test_status=$(gcloud compute instances list "${P[@]}" --zones="$ZONE" \
  --filter=name="$RESTORE_TEST_VM" --format='value(status)')
test_disk=$(gcloud compute disks list "${P[@]}" --zones="$ZONE" \
  --filter=name="$RESTORE_TEST_VM" --format='value(name)')
if [[ -n "$test_status$test_disk" ]]; then
  fail "Nothing was deleted: the restore test's VM or disk, $RESTORE_TEST_VM, still exists. Delete it with infra/gcp/delete-restore-test.sh, then rerun teardown.sh."
fi

# delete_if_listed WHAT LISTED DELETE_ARGS... runs `gcloud DELETE_ARGS...`
# when the listing found WHAT, and reports it as already gone otherwise.
# Callers assign each listing first, so a failed one stops the run instead of
# reading as "already gone".
delete_if_listed() {
  local what=$1 listed=$2
  shift 2
  if [[ -n "$listed" ]]; then
    say "Deleting $what."
    gcloud "$@" --quiet
  else
    say "$what is already gone."
  fi
}

# The VM goes first: a schedule can't be deleted while a VM still uses it (#30).
status=$(gcloud compute instances list "${P[@]}" --zones="$ZONE" \
  --filter=name="$VM" --format='value(status)')
delete_if_listed "$VM" "$status" compute instances delete "$VM" "${PZ[@]}"
# The boot disk auto-deletes with the VM; this catches one that didn't. Its
# absence is the normal case, so it isn't reported as already gone.
disk=$(gcloud compute disks list "${P[@]}" --zones="$ZONE" --filter=name="$VM" --format='value(name)')
[[ -z "$disk" ]] || delete_if_listed "disk $VM" "$disk" compute disks delete "$VM" "${PZ[@]}"

schedule=$(gcloud compute resource-policies list "${P[@]}" --filter=name="$SCHEDULE" --format='value(name)')
delete_if_listed "$SCHEDULE" "$schedule" compute resource-policies delete "$SCHEDULE" "${P[@]}" --region="$REGION"

fw=$(gcloud compute firewall-rules list "${P[@]}" --filter=name="$FIREWALL" --format='value(name)')
delete_if_listed "$FIREWALL" "$fw" compute firewall-rules delete "$FIREWALL" "${P[@]}"

image=$(gcloud compute images list "${P[@]}" --filter=name="$IMAGE" --format='value(name)')
delete_if_listed "$IMAGE" "$image" compute images delete "$IMAGE" "${P[@]}"

say "Done. The NTD 100 budget is kept."
