#!/usr/bin/env bash
# delete-restore-test.sh: the owner runs this after a restore test, signed in
# with `gcloud auth login`, to delete the VM that `up.sh --restore-test` made
# and its disk. It then prints its own proof that both are gone and that the
# kept VM, omarchy-exact-poc, and its disk are still there.
# Background: issue #187.
set -euo pipefail

PROJECT=uncharted-xo
ZONE=us-central1-a
VM=omarchy-restore-test
KEPT_VM=omarchy-exact-poc # only ever looked up here

P=(--project="$PROJECT")
PZ=(--project="$PROJECT" --zone="$ZONE")

say() { printf '  %s\n' "$1"; }
# fail "..." prints why the script stopped, then exits non-zero.
fail() { printf '  ✗ %s\n' "$1" >&2; exit 1; }
# bad "..." prints a failed check; the run still finishes, then exits non-zero.
bad() { printf '  ✗ %s\n' "$1" >&2; proved=no; }

(( $# == 0 )) || fail "Usage: delete-restore-test.sh (no arguments: it deletes only $VM)"

say "This deletes $VM and its disk, with any gate report you haven't copied off it. It leaves $KEPT_VM alone."
printf '  Type %s to delete it: ' "$VM"
# Only a whole line counts: input that ends mid-line is not an answer.
answer=""
if ! read -r answer || [[ "$answer" != "$VM" ]]; then
  fail "Nothing was deleted."
fi

# Callers assign each lookup first, so a failed one stops the run instead of
# reading as "gone".
status_of() {
  gcloud compute instances list "${P[@]}" --zones="$ZONE" --filter=name="$1" --format='value(status)'
}
disk_of() {
  gcloud compute disks list "${P[@]}" --zones="$ZONE" --filter=name="$1" --format='value(name)'
}

status=$(status_of "$VM")
if [[ -n "$status" ]]; then
  say "Deleting $VM."
  gcloud compute instances delete "$VM" "${PZ[@]}" --quiet
else
  say "$VM is already gone."
fi
# The boot disk auto-deletes with the VM; this catches one that didn't.
disk=$(disk_of "$VM")
if [[ -n "$disk" ]]; then
  say "Deleting disk $VM."
  gcloud compute disks delete "$VM" "${PZ[@]}" --quiet
fi

# The proof. Every lookup runs before any check prints.
status=$(status_of "$VM")
disk=$(disk_of "$VM")
kept_status=$(status_of "$KEPT_VM")
kept_disk=$(disk_of "$KEPT_VM")

proved=yes
if [[ -z "$status" ]]; then say "✓ $VM is gone."; else bad "$VM still exists ($status). Rerun delete-restore-test.sh in a minute."; fi
if [[ -z "$disk" ]]; then say "✓ Disk $VM is gone."; else bad "Disk $VM still exists, and bills. Rerun delete-restore-test.sh in a minute."; fi
if [[ -n "$kept_status" ]]; then say "✓ $KEPT_VM is still there ($kept_status)."; else bad "$KEPT_VM doesn't exist."; fi
if [[ -n "$kept_disk" ]]; then say "✓ Disk $KEPT_VM is still there."; else bad "Disk $KEPT_VM doesn't exist."; fi
[[ "$proved" == yes ]]
