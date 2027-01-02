#!/usr/bin/env bash
# vnc.sh: the owner runs this at the start of each session, signed in with
# `gcloud auth login`, to open an IAP tunnel from this machine to the VNC
# server on the omarchy-exact-poc VM (127.0.0.1:5900 there), plus the
# Workbench (127.0.0.1:2718) with --workbench. With --restore-test it opens it
# to omarchy-restore-test instead. The tunnel stays open in the foreground
# until Ctrl-C.
# Background: issues #30, #33, #47, #187.
set -euo pipefail

PROJECT=uncharted-xo
ZONE=us-central1-a
VM=omarchy-exact-poc
ROLE=roles/iap.tunnelResourceAccessor
USAGE="Usage: vnc.sh [--workbench] [--restore-test]"
RERUN=vnc.sh

P=(--project="$PROJECT")
PZ=(--project="$PROJECT" --zone="$ZONE")

say() { printf '  %s\n' "$1"; }
# fail "..." prints why the run stopped and exits non-zero.
fail() { printf '  ✗ %s\n' "$1" >&2; exit 1; }

START=infra/gcp/up.sh
CREATE=infra/gcp/up.sh
# Bound to loopback, so a GatewayPorts setting in ~/.ssh/config never exposes
# them to the local network.
forwards=(-L 127.0.0.1:5900:127.0.0.1:5900)
for arg in "$@"; do
  case "$arg" in
    --workbench) forwards+=(-L 127.0.0.1:2718:127.0.0.1:2718) ;;
    --restore-test)
      VM=omarchy-restore-test
      RERUN="vnc.sh --restore-test"
      # up.sh starts only the kept VM.
      START="gcloud compute instances start $VM ${PZ[*]}"
      CREATE="infra/gcp/up.sh --restore-test"
      ;;
    *) fail "$USAGE" ;;
  esac
done

status=$(gcloud compute instances list "${P[@]}" --zones="$ZONE" \
  --filter=name="$VM" --format='value(status)')
case "$status" in
  RUNNING) ;;
  "") fail "$VM doesn't exist. Create it with $CREATE, then rerun $RERUN." ;;
  TERMINATED) fail "$VM is TERMINATED, not RUNNING. Start it with $START, then rerun $RERUN." ;;
  SUSPENDED) fail "$VM is SUSPENDED, not RUNNING. Resume it with: gcloud compute instances resume $VM ${PZ[*]}" ;;
  *) fail "$VM is $status, not RUNNING. Wait a minute for it to settle, then rerun $RERUN." ;;
esac

say "Point your VNC client at 127.0.0.1:5900."
if (( ${#forwards[@]} > 2 )); then
  say "Open the Workbench at http://localhost:2718."
fi
say "Ctrl-C closes the tunnel."

# Ctrl-C is how the owner closes the tunnel, so it ends the run cleanly
# instead of reading as a failed connection. tee -i keeps gcloud's last lines.
closed=no
trap 'closed=yes' INT # shell-lint: allowed, notes a Ctrl-C and cleans nothing up
errlog=$(mktemp)
trap 'rm -f "$errlog"' EXIT

# tunnel runs the tunnel in the foreground, showing gcloud's errors as they come
# and keeping a copy in $errlog so a refusal can be recognised afterwards.
tunnel() {
  { gcloud compute ssh "arch@$VM" "${PZ[@]}" --tunnel-through-iap -- \
      -N -o ExitOnForwardFailure=yes "${forwards[@]}" 2>&1 >&3 | tee -i "$errlog" >&2; } 3>&1
}
# refused: IAP answers 4033 'not authorized' when the account lacks the tunnel
# role, which roles/owner may not cover (#33).
refused() { grep -qw 4033 "$errlog"; }
# closed_by_owner exits 0 when the tunnel ended with Ctrl-C.
closed_by_owner() {
  if [[ "$closed" == yes ]]; then say "Tunnel closed."; exit 0; fi
}

tunnel && exit 0
closed_by_owner
refused || exit 1

account=$(gcloud config get-value account)
[[ -n "$account" ]] || fail "IAP refused the tunnel and gcloud has no signed-in account. Run gcloud auth login, then rerun $RERUN."
grant=(gcloud projects add-iam-policy-binding "$PROJECT" --member="user:$account"
  --role="$ROLE" --condition=None --format=none)
say "IAP refused the tunnel: $account needs $ROLE on $PROJECT."
printf '  Grant it now? [y/N] '
# Only a whole line counts.
if ! read -r reply || [[ "$reply" != [yY]* ]]; then
  fail "Nothing was granted. To grant it yourself, run:$(printf ' %q' "${grant[@]}")"
fi
"${grant[@]}"
say "Granted. IAM can take a minute to spread."
printf '  Press Enter to retry. '
read -r _ || fail "Not retried. The role is granted: rerun $RERUN in a minute."

tunnel && exit 0
closed_by_owner
if refused; then
  fail "IAP still refused the tunnel. The grant may still be spreading: wait a minute and rerun $RERUN."
fi
exit 1
