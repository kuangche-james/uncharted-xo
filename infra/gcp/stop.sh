#!/usr/bin/env bash
# stop.sh: the owner runs this after each session, signed in with
# `gcloud auth login`, to stop the omarchy-exact-poc Spot VM. It then prints
# its own proof that the VM costs nothing but its disk: TERMINATED, no
# external IP and no reserved static addresses in the project.
# Background: issues #30, #39, #44.
set -euo pipefail

PROJECT=uncharted-xo
ZONE=us-central1-a
VM=omarchy-exact-poc

P=(--project="$PROJECT")
PZ=(--project="$PROJECT" --zone="$ZONE")

say() { printf '  %s\n' "$1"; }
# bad "..." prints a failed check; the run still finishes, then exits non-zero.
bad() { printf '  ✗ %s\n' "$1" >&2; proved=no; }

status=$(gcloud compute instances list "${P[@]}" --zones="$ZONE" \
  --filter=name="$VM" --format='value(status)')
case "$status" in
  "") say "$VM doesn't exist, so there is nothing to stop." ;;
  TERMINATED) say "$VM is already stopped." ;;
  RUNNING | SUSPENDED)
    say "Stopping $VM."
    gcloud compute instances stop "$VM" "${PZ[@]}"
    ;;
  # Starting or stopping already: a stop now would be refused, so let the
  # proof show the state and ask for a rerun.
  *) say "$VM is $status, so no stop is sent now." ;;
esac

# The proof. Every lookup runs before any check prints, and each is assigned
# first, so a failed one stops the run instead of reading as "nothing there".
proof=""
if [[ -n "$status" ]]; then
  proof=$(gcloud compute instances describe "$VM" "${PZ[@]}" \
    --format='value(status,networkInterfaces[0].accessConfigs[0].natIP)')
fi
# Internal addresses cost nothing, so only external ones count.
addresses=$(gcloud compute addresses list "${P[@]}" --filter=addressType=EXTERNAL \
  --format='value(name,address,region.basename())')

proved=yes
if [[ -n "$proof" ]]; then
  IFS=$'\t' read -r status nat_ip <<< "$proof"
  if [[ "$status" == TERMINATED ]]; then
    say "✓ $VM is TERMINATED."
  else
    bad "$VM is $status, not TERMINATED. Rerun stop.sh in a minute."
  fi
  if [[ -z "$nat_ip" ]]; then
    say "✓ $VM has no external IP."
  else
    if [[ "$status" == TERMINATED ]]; then
      # Stopping releases an ephemeral IP, so one that stays is static.
      bad "$VM still has external IP $nat_ip, so it is a static address. Release it as below."
    else
      bad "$VM still has external IP $nat_ip."
    fi
  fi
fi
if [[ -z "$addresses" ]]; then
  say "✓ The project has no reserved static addresses."
else
  bad "The project has reserved static addresses, which bill even while unused. Release each with:"
  while IFS=$'\t' read -r name address region; do
    if [[ -n "$region" ]]; then where="--region=$region"; else where=--global; fi
    printf '      gcloud compute addresses delete %s %s %s   # %s\n' "$name" "${P[*]}" "$where" "$address" >&2
  done <<< "$addresses"
fi
[[ "$proved" == yes ]]
