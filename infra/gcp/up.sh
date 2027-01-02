#!/usr/bin/env bash
# up.sh: the owner runs this from their own checkout, signed in with
# `gcloud auth login`, to create or start the omarchy-exact-poc Spot VM. With
# --restore-test it creates a second VM, omarchy-restore-test, from the same
# image to prove a clean restore, and leaves omarchy-exact-poc alone.
# Background: issues #29, #30, #38, #43, #187.
set -euo pipefail

PROJECT=uncharted-xo
REGION=us-central1
ZONE=us-central1-a
KEPT_VM=omarchy-exact-poc
RESTORE_TEST_VM=omarchy-restore-test # delete-restore-test.sh deletes it
TAG=exact-poc
IMAGE=arch-base-xo
FIREWALL=exact-poc-allow-iap-ssh
SCHEDULE=exact-poc-nightly-stop
IAP_RANGE=35.235.240.0/20
REPO_URL=https://github.com/kuangche-james/uncharted-xo.git
CHECKOUT=/home/arch/uncharted-xo

P=(--project="$PROJECT")
PZ=(--project="$PROJECT" --zone="$ZONE")

say() { printf '  %s\n' "$1"; }
# fail "..." prints why the script stopped, then exits non-zero.
fail() { printf '  ✗ %s\n' "$1" >&2; exit 1; }

USAGE="Usage: up.sh [--commit <ref>] [--restore-test]"
ref=HEAD
VM=$KEPT_VM
RERUN=up.sh # a plain rerun of --restore-test would start the kept VM
while (( $# )); do
  case "$1" in
    --commit)
      # An option read as the ref would be lost, --restore-test included.
      [[ $# -ge 2 && "$2" != -* ]] || fail "--commit needs a ref. $USAGE"
      ref=$2
      shift 2
      ;;
    --restore-test)
      VM=$RESTORE_TEST_VM
      RERUN="up.sh --restore-test"
      shift
      ;;
    *) fail "Unexpected arguments: $*. $USAGE" ;;
  esac
done
[[ "$ref" == HEAD ]] || RERUN+=" --commit $ref"
GCP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# The key `gcloud compute ssh` offers. With it already in the VM's ssh-keys,
# connecting adds nothing to project metadata (no OS Login on Arch, #29).
SSH_KEY="$HOME/.ssh/google_compute_engine.pub"
if [[ ! -s "$SSH_KEY" ]]; then
  fail "No gcloud SSH key at $SSH_KEY. Make one with: ssh-keygen -t ed25519 -f ~/.ssh/google_compute_engine -C arch"
fi

status=$(gcloud compute instances list "${P[@]}" --zones="$ZONE" \
  --filter=name="$VM" --format='value(status)')

# Only a disk made by this run proves anything.
if [[ "$VM" == "$RESTORE_TEST_VM" && -n "$status" ]]; then
  fail "$VM already exists ($status), and an old test VM proves no restore. Delete it with infra/gcp/delete-restore-test.sh, then rerun $RERUN."
fi
case "$status" in
  "" | TERMINATED | RUNNING) ;;
  SUSPENDED) fail "$VM is SUSPENDED. Resume it with: gcloud compute instances resume $VM ${PZ[*]}" ;;
  *) fail "$VM is $status. Wait a minute for it to settle, then rerun up.sh." ;;
esac
if [[ -n "$status" && "$ref" != HEAD ]]; then
  say "$VM already exists, so --commit $ref is not applied; see below to move it to new code."
fi

# A new VM clones the repo from GitHub at first boot and checks out this
# commit, so origin must have it on a branch: a plain clone fetches branches
# only. Fetching first lets --commit name an origin branch never checked out
# here (an agent's fix); --prune drops tracking refs of deleted branches.
commit=""
if [[ -z "$status" ]]; then
  # The check is only as good as origin being the repo the VM clones.
  origin_url=$(git -C "$GCP_DIR" config --get remote.origin.url || true)
  if [[ ! "$origin_url" =~ ^(https://github\.com/|git@github\.com:|ssh://git@github\.com/)kuangche-james/uncharted-xo(\.git)?/?$ ]]; then
    fail "origin is ${origin_url:-unset}, but the VM clones $REPO_URL, so a commit pushed only to origin could not be checked out. Run $RERUN from a checkout whose origin is that repo."
  fi
  git -C "$GCP_DIR" fetch --quiet --prune origin
  commit=$(git -C "$GCP_DIR" rev-parse --verify --quiet "$ref^{commit}" \
    || git -C "$GCP_DIR" rev-parse --verify --quiet "origin/$ref^{commit}") \
    || fail "$ref is not a commit here or on origin."
  on_origin=$(git -C "$GCP_DIR" for-each-ref --contains "$commit" refs/remotes/origin) \
    || fail "git couldn't tell whether commit $commit is on origin."
  if [[ -z "$on_origin" ]]; then
    fail "Commit $commit isn't on origin, so the VM couldn't check it out. git push it first, or pick a pushed one with --commit."
  fi
  # First boot runs it; without it the VM would only end in setup-missing.
  git -C "$GCP_DIR" cat-file -e "$commit:omarchy/setup.sh" 2>/dev/null \
    || fail "Commit $commit has no omarchy/setup.sh (#45), so first boot couldn't set up the VM. Pick a pushed commit that has it with --commit."
fi

# Guardrails (#30). Each step checks first (the IAM grant is idempotent
# itself), so a rerun changes nothing.
# An existing rule must be exactly what create makes: a same-named rule open
# to more than IAP would leave port 22 public (#30).
# Fields: network, direction, disabled, source ranges, source tags, source
# service accounts (tags and accounts admit sources besides the ranges),
# allowed, target tags. An enabled rule may print disabled as False or empty.
fw_fields() { local IFS=$'\t'; printf '%s' "$*"; }
fw=$(gcloud compute firewall-rules list "${P[@]}" --filter=name="$FIREWALL" \
  --format='value(network.basename(),direction,disabled,sourceRanges.list(),sourceTags.list(),sourceServiceAccounts.list(),allowed[].map().firewall_rule().list(),targetTags.list())')
if [[ -z "$fw" ]]; then
  say "Allowing SSH only from IAP ($IAP_RANGE) to tag $TAG."
  gcloud compute firewall-rules create "$FIREWALL" "${P[@]}" --network=default \
    --direction=INGRESS --action=ALLOW --rules=tcp:22 --source-ranges="$IAP_RANGE" \
    --target-tags="$TAG"
elif [[ "$fw" != "$(fw_fields default INGRESS False "$IAP_RANGE" "" "" tcp:22 "$TAG")" \
  && "$fw" != "$(fw_fields default INGRESS "" "$IAP_RANGE" "" "" tcp:22 "$TAG")" ]]; then
  fail "Firewall rule $FIREWALL is not IAP-only SSH: it has '${fw//$'\t'/ | }' (network | direction | disabled | source ranges | source tags | source service accounts | allowed | target tags). Delete it with: gcloud compute firewall-rules delete $FIREWALL ${P[*]}, then rerun $RERUN to recreate it."
fi
# Assigned first: a failed listing must stop the run, not read as "none".
open_rules=$(gcloud compute firewall-rules list "${P[@]}" \
  --filter='name~^default-allow-(ssh|rdp)$' --format='value(name)')
for rule in $open_rules; do
  say "Deleting $rule, which opens its port to the whole internet."
  gcloud compute firewall-rules delete "$rule" "${P[@]}" --quiet
done

project_number=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
gcloud projects add-iam-policy-binding "$PROJECT" \
  --member="serviceAccount:service-$project_number@compute-system.iam.gserviceaccount.com" \
  --role=roles/compute.instanceAdmin.v1 --condition=None --format=none

schedule=$(gcloud compute resource-policies list "${P[@]}" --filter=name="$SCHEDULE" --format='value(name)')
if [[ -z "$schedule" ]]; then
  say "Creating $SCHEDULE: stops $KEPT_VM nightly at 02:00 Asia/Taipei."
  gcloud compute resource-policies create instance-schedule "$SCHEDULE" "${P[@]}" \
    --region="$REGION" --vm-stop-schedule='0 2 * * *' --timezone=Asia/Taipei \
    --description="Stops $KEPT_VM nightly at 02:00 Asia/Taipei. Stop only: it never starts the VM."
fi

leftover=""
if [[ "$VM" == "$RESTORE_TEST_VM" ]]; then
  leftover=" If it says $VM already exists, run infra/gcp/delete-restore-test.sh first: it also deletes a disk left behind."
fi

# create_vm creates the VM, handing it the owner's SSH key and a first-boot
# user-data that checks out $commit.
create_vm() {
  tmp=$(mktemp -d) # global: the EXIT trap runs after create_vm returns
  trap 'rm -rf "$tmp"' EXIT
  printf 'arch:%s\n' "$(head -n1 "$SSH_KEY")" > "$tmp/ssh-keys"
  # cloud-init runs runcmd once per instance, as root, after installing
  # packages. All other setup lives in omarchy/setup.sh (#38), which prints
  # its own OMARCHY-LITE READY/FAILED line.
  cat > "$tmp/user-data" <<EOF
#cloud-config
package_update: true
package_upgrade: true
packages:
  - git
runcmd:
  - - sh
    - -c
    - |
      set -eu
      fail() { echo "OMARCHY-LITE FAILED \$1"; exit 1; }
      runuser -u arch -- git clone $REPO_URL $CHECKOUT || fail clone
      runuser -u arch -- git -C $CHECKOUT checkout --detach $commit || fail checkout
      test -f $CHECKOUT/omarchy/setup.sh || fail setup-missing
      bash $CHECKOUT/omarchy/setup.sh
EOF
  say "Creating $VM; first boot checks out $commit."
  # A grant made seconds ago may not have reached Compute yet, and attaching
  # the schedule needs it.
  gcloud compute instances create "$VM" "${PZ[@]}" \
    --machine-type=e2-standard-4 --provisioning-model=SPOT --instance-termination-action=STOP \
    --image="$IMAGE" --boot-disk-size=30GB --boot-disk-type=pd-standard \
    --tags="$TAG" --resource-policies="$SCHEDULE" \
    --no-service-account --no-scopes \
    --metadata=block-project-ssh-keys=TRUE \
    --metadata-from-file="ssh-keys=$tmp/ssh-keys,user-data=$tmp/user-data" \
    || fail "Creating $VM failed (see gcloud's error above). If it says the service account needs permissions, the grant above is still spreading: wait a minute and rerun $RERUN.$leftover"
}

case "$status" in
  "") create_vm ;;
  TERMINATED)
    say "Starting $VM. It keeps the checkout it has; to move it to new code, over SSH run:"
    say "  cd ~/uncharted-xo && git fetch && git checkout --detach <commit> && sudo bash omarchy/setup.sh"
    gcloud compute instances start "$VM" "${PZ[@]}"
    ;;
  RUNNING) say "$VM is already running." ;;
esac

say "Watch first boot until OMARCHY-LITE READY or FAILED appears:"
say "  until gcloud compute instances get-serial-port-output $VM ${PZ[*]} | grep -E 'OMARCHY-LITE (READY|FAILED)'; do sleep 30; done"
say "Then connect over IAP:"
say "  gcloud compute ssh arch@$VM ${PZ[*]} --tunnel-through-iap"
if [[ "$VM" == "$RESTORE_TEST_VM" ]]; then
  say "What to check next: infra/gcp/README.md, Proving a clean restore. It bills until you delete it with:"
  say "  infra/gcp/delete-restore-test.sh"
fi
