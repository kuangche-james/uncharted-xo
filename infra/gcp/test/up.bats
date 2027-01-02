#!/usr/bin/env bats
# up.sh: creates or starts the Spot VM and hands it a commit (#43; #29, #30, #38).

bats_require_minimum_version 1.5.0
load helpers

P=--project=uncharted-xo
Z=--zone=us-central1-a
VM=omarchy-exact-poc
NUMBER=123456789012

STATUS=(compute instances list "$P" --zones=us-central1-a "--filter=name=$VM" "--format=value(status)")
FW_LIST=(compute firewall-rules list "$P" --filter=name=exact-poc-allow-iap-ssh
  "--format=value(network.basename(),direction,disabled,sourceRanges.list(),sourceTags.list(),sourceServiceAccounts.list(),allowed[].map().firewall_rule().list(),targetTags.list())")
# What FW_CREATE makes: network, direction, disabled, source ranges, source
# tags, source service accounts, allowed, target tags.
fw_rule() { local IFS=$'\t'; printf '%s' "$*"; }
FW_AS_MADE="$(fw_rule default INGRESS False 35.235.240.0/20 "" "" tcp:22 exact-poc)"
FW_CREATE=(compute firewall-rules create exact-poc-allow-iap-ssh "$P" --network=default
  --direction=INGRESS --action=ALLOW --rules=tcp:22 --source-ranges=35.235.240.0/20
  --target-tags=exact-poc)
DEFAULTS_LIST=(compute firewall-rules list "$P" "--filter=name~^default-allow-(ssh|rdp)\$" "--format=value(name)")
SSH_DELETE=(compute firewall-rules delete default-allow-ssh "$P" --quiet)
RDP_DELETE=(compute firewall-rules delete default-allow-rdp "$P" --quiet)
NUMBER_GET=(projects describe uncharted-xo "--format=value(projectNumber)")
AGENT_GRANT=(projects add-iam-policy-binding uncharted-xo
  "--member=serviceAccount:service-$NUMBER@compute-system.iam.gserviceaccount.com"
  --role=roles/compute.instanceAdmin.v1 --condition=None --format=none)
SCHEDULE_LIST=(compute resource-policies list "$P" --filter=name=exact-poc-nightly-stop "--format=value(name)")
SCHEDULE_CREATE=(compute resource-policies create instance-schedule exact-poc-nightly-stop "$P"
  --region=us-central1 "--vm-stop-schedule=0 2 * * *" --timezone=Asia/Taipei
  "--description=Stops $VM nightly at 02:00 Asia/Taipei. Stop only: it never starts the VM.")
VM_CREATE=(compute instances create "$VM" "$P" "$Z"
  --machine-type=e2-standard-4 --provisioning-model=SPOT --instance-termination-action=STOP
  --image=arch-base-xo --boot-disk-size=30GB --boot-disk-type=pd-standard
  --tags=exact-poc --resource-policies=exact-poc-nightly-stop
  --no-service-account --no-scopes
  --metadata=block-project-ssh-keys=TRUE --metadata-from-file=ssh-keys=@,user-data=@)
VM_START=(compute instances start "$VM" "$P" "$Z")

GITHUB_URL=https://github.com/kuangche-james/uncharted-xo.git

# A throwaway checkout of this repo, holding up.sh and omarchy/setup.sh, and a HOME with the
# owner's gcloud SSH key. Its origin is the GitHub URL, which git rewrites to
# a local bare repo (url.insteadOf), so nothing reaches the network. Sets REPO
# and HEAD_SHA.
given_repo() {
  local origin="$BATS_TEST_TMPDIR/origin.git"
  export HOME="$BATS_TEST_TMPDIR/home"
  export XDG_CONFIG_HOME="$HOME/.config" # else `git config --global` could write to the caller's
  mkdir -p "$HOME/.ssh"
  printf 'ssh-ed25519 AAAAC3Nza owner@laptop\n' > "$HOME/.ssh/google_compute_engine.pub"
  git config --global "url.$origin.insteadOf" "$GITHUB_URL"
  REPO="$BATS_TEST_TMPDIR/checkout"
  git init --quiet --bare -b main "$origin"
  git init --quiet -b main "$REPO"
  git -C "$REPO" remote add origin "$GITHUB_URL"
  mkdir -p "$REPO/infra/gcp" "$REPO/omarchy"
  cp "$GCP_DIR/up.sh" "$REPO/infra/gcp/up.sh"
  printf '#!/bin/bash\n' > "$REPO/omarchy/setup.sh" # stands in for #45's script
  git -C "$REPO" add .
  commit_in_repo "up.sh"
  git -C "$REPO" push --quiet origin main
  HEAD_SHA="$(git -C "$REPO" rev-parse HEAD)"
}

commit_in_repo() {
  git -C "$REPO" -c user.name=t -c user.email=t@example.com -c commit.gpgsign=false \
    commit --quiet --allow-empty -m "$1"
}

# The firewall rule, default rules, schedule and grant all need creating or
# deleting, as on a fresh project.
given_fresh_guardrails() {
  expect_gcloud -- "${FW_LIST[@]}"
  expect_gcloud -- "${FW_CREATE[@]}"
  expect_gcloud --stdout $'default-allow-ssh\ndefault-allow-rdp' -- "${DEFAULTS_LIST[@]}"
  expect_gcloud -- "${SSH_DELETE[@]}"
  expect_gcloud -- "${RDP_DELETE[@]}"
  expect_gcloud --stdout "$NUMBER" -- "${NUMBER_GET[@]}"
  expect_gcloud -- "${AGENT_GRANT[@]}"
  expect_gcloud -- "${SCHEDULE_LIST[@]}"
  expect_gcloud -- "${SCHEDULE_CREATE[@]}"
}

# The VM's status: empty when it doesn't exist.
given_vm() {
  expect_gcloud --stdout "$1" -- "${STATUS[@]}"
}

run_up() {
  run --separate-stderr "$REPO/infra/gcp/up.sh" "$@"
}

# A fresh project where up.sh gets as far as creating the VM.
given_fresh_project() {
  given_repo
  given_vm ""
  given_fresh_guardrails
  expect_gcloud -- "${VM_CREATE[@]}"
}

# user_data EXPR prints the Python expression EXPR evaluated on the parsed
# user-data the VM was given, as `d`.
user_data() {
  python3 -c 'import sys, yaml
d = yaml.safe_load(open(sys.argv[1]))
v = eval(sys.argv[2])
print(v if isinstance(v, str) else repr(v))' "$(metadata_file user-data)" "$1"
}

# The firewall rule and schedule exist and the default rules are gone, as
# after an earlier run. The grant is idempotent, so it is always sent.
given_existing_guardrails() {
  expect_gcloud --stdout "$FW_AS_MADE" -- "${FW_LIST[@]}"
  expect_gcloud -- "${DEFAULTS_LIST[@]}"
  expect_gcloud --stdout "$NUMBER" -- "${NUMBER_GET[@]}"
  expect_gcloud -- "${AGENT_GRANT[@]}"
  expect_gcloud --stdout exact-poc-nightly-stop -- "${SCHEDULE_LIST[@]}"
}

@test "on a fresh project, sets up the guardrails, creates the VM and prints how to watch it" {
  given_fresh_project

  run_up

  [ "$status" -eq 0 ]
  calls_in_order STATUS FW_LIST FW_CREATE DEFAULTS_LIST SSH_DELETE RDP_DELETE \
    NUMBER_GET AGENT_GRANT SCHEDULE_LIST SCHEDULE_CREATE VM_CREATE
  # Keeps polling the serial log until a READY or FAILED line appears.
  [[ "$output" == *"until gcloud compute instances get-serial-port-output $VM $P $Z | grep -E 'OMARCHY-LITE (READY|FAILED)'; do sleep 30; done"* ]]
}


@test "gives arch the owner's gcloud SSH key, the one gcloud compute ssh offers" {
  given_fresh_project

  run_up

  [ "$status" -eq 0 ]
  [ "$(cat "$(metadata_file ssh-keys)")" = "arch:ssh-ed25519 AAAAC3Nza owner@laptop" ]
}

@test "without a gcloud SSH key, says how to make one and changes nothing" {
  given_repo
  rm "$HOME/.ssh/google_compute_engine.pub"

  run_up

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"ssh-keygen -t ed25519 -f ~/.ssh/google_compute_engine"* ]]
  [ -z "$(gcloud_calls)" ]
}


@test "user-data installs git, clones the repo as arch at the exact commit, then runs setup.sh as root" {
  given_fresh_project

  run_up

  [ "$status" -eq 0 ]
  [ "$(head -n1 "$(metadata_file user-data)")" = "#cloud-config" ]
  [ "$(user_data "d['packages']")" = "['git']" ]
  # -Syu, not -Sy: installing git alone on a stale image is a partial upgrade.
  [ "$(user_data "(d['package_update'], d['package_upgrade'])")" = "(True, True)" ]
  [ "$(user_data "sorted(d)")" = "['package_update', 'package_upgrade', 'packages', 'runcmd']" ]
  [ "$(user_data "len(d['runcmd'])")" = 1 ]
  [ "$(user_data "d['runcmd'][0][:2]")" = "['sh', '-c']" ]
  script="$(user_data "d['runcmd'][0][2]")"
  [[ "$script" == *"set -eu"* ]]
  # A step that fails before setup.sh takes over still ends the serial log.
  [[ "$script" == *'fail() { echo "OMARCHY-LITE FAILED $1"; exit 1; }'* ]]
  [[ "$script" == *"test -f /home/arch/uncharted-xo/omarchy/setup.sh || fail setup-missing"* ]]
  [[ "$script" == *"runuser -u arch -- git clone https://github.com/kuangche-james/uncharted-xo.git /home/arch/uncharted-xo || fail clone"* ]]
  [[ "$script" == *"runuser -u arch -- git -C /home/arch/uncharted-xo checkout --detach $HEAD_SHA || fail checkout"* ]]
  [[ "$script" == *$'\n'"bash /home/arch/uncharted-xo/omarchy/setup.sh"* ]]
}

@test "refuses a HEAD that isn't pushed, before changing anything" {
  given_repo
  given_vm ""
  commit_in_repo "local only"

  run_up

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"$(git -C "$REPO" rev-parse HEAD) isn't on origin"* ]]
  [[ "$stderr" == *"git push"* ]]
  [ "$(gcloud_calls)" = "${STATUS[*]}" ]
}

@test "refuses a commit whose only branch was deleted from origin" {
  given_repo
  given_vm ""
  git -C "$REPO" checkout --quiet -b gone
  commit_in_repo "pushed, then the branch was deleted"
  git -C "$REPO" push --quiet origin gone
  git -C "$REPO" fetch --quiet origin
  git -C "$REPO" push --quiet origin --delete gone 2>/dev/null
  git -C "$REPO" update-ref refs/remotes/origin/gone HEAD # a stale tracking ref

  run_up

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"isn't on origin"* ]]
}

@test "--commit hands the VM another pushed commit" {
  given_fresh_project
  git -C "$REPO" checkout --quiet -b fix
  commit_in_repo "an agent's fix"
  git -C "$REPO" push --quiet origin fix
  fix_sha="$(git -C "$REPO" rev-parse HEAD)"
  git -C "$REPO" checkout --quiet main

  run_up --commit fix

  [ "$status" -eq 0 ]
  [[ "$(user_data "d['runcmd'][0][2]")" == *"checkout --detach $fix_sha "* ]]
  [[ "$output" == *"$fix_sha"* ]]
}

@test "refuses an unknown argument before calling gcloud" {
  given_repo

  run_up --comit main

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"Usage: up.sh [--commit <ref>]"* ]]
  [ -z "$(gcloud_calls)" ]
}

@test "refuses a --commit that names no commit here or on origin" {
  given_repo
  given_vm ""

  run_up --commit no-such-branch

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"no-such-branch is not a commit"* ]]
  [ "$(gcloud_calls)" = "${STATUS[*]}" ]
}

@test "--commit takes an origin branch this checkout has never fetched, such as an agent's fix" {
  given_fresh_project
  git clone --quiet "$BATS_TEST_TMPDIR/origin.git" "$BATS_TEST_TMPDIR/agent"
  git -C "$BATS_TEST_TMPDIR/agent" checkout --quiet -b agent-fix
  git -C "$BATS_TEST_TMPDIR/agent" -c user.name=a -c user.email=a@example.com \
    -c commit.gpgsign=false commit --quiet --allow-empty -m "the agent's fix"
  git -C "$BATS_TEST_TMPDIR/agent" push --quiet origin agent-fix
  fix_sha="$(git -C "$BATS_TEST_TMPDIR/agent" rev-parse HEAD)"

  run_up --commit agent-fix

  [ "$status" -eq 0 ]
  [[ "$(user_data "d['runcmd'][0][2]")" == *"checkout --detach $fix_sha "* ]]
}


@test "starts a stopped VM instead of creating one, even with an unpushed HEAD" {
  given_repo
  commit_in_repo "local only: a stopped VM keeps its own checkout"
  given_vm TERMINATED
  given_existing_guardrails
  expect_gcloud -- "${VM_START[@]}"

  run_up

  [ "$status" -eq 0 ]
  calls_in_order STATUS VM_START
  [[ "$(gcloud_calls)" != *"instances create"* ]]
  [[ "$output" == *"git fetch"* ]] # says how to move the VM to new code
  [[ "$output" == *"get-serial-port-output"* ]]
}

@test "a rerun with everything in place and the VM running creates, deletes and starts nothing" {
  given_repo
  given_vm RUNNING
  given_existing_guardrails

  run_up

  [ "$status" -eq 0 ]
  [[ "$output" == *"$VM is already running"* ]]
  [ -z "$(grep -E ' (create|delete|start) ' <(gcloud_calls))" ]
}

@test "stops without changing the VM while it is stopping, and says to rerun" {
  given_repo
  given_vm STOPPING

  run_up

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"$VM is STOPPING"* ]]
  [[ "$stderr" == *"rerun"* ]]
  [ "$(gcloud_calls)" = "${STATUS[*]}" ]
}

@test "says how to resume a suspended VM instead of asking to wait" {
  given_repo
  given_vm SUSPENDED

  run_up

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"gcloud compute instances resume $VM $P $Z"* ]]
  [ "$(gcloud_calls)" = "${STATUS[*]}" ]
}

@test "when creating the VM fails, says a fresh service-agent grant may need a minute, then rerun" {
  given_repo
  given_vm ""
  given_fresh_guardrails
  expect_gcloud --exit 1 --stderr "ERROR: System service account needs compute.instances.start" -- "${VM_CREATE[@]}"

  run_up

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"System service account needs"* ]]
  [[ "$stderr" == *"wait a minute and rerun up.sh"* ]]
}

# up.sh refuses the existing exact-poc-allow-iap-ssh described by its
# arguments (fw_rule fields), before creating anything.
refuses_fw_rule() {
  given_repo
  given_vm ""
  expect_gcloud --stdout "$(fw_rule "$@")" -- "${FW_LIST[@]}"

  run_up

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"Firewall rule exact-poc-allow-iap-ssh is not IAP-only SSH"* ]]
  [[ "$stderr" == *"gcloud compute firewall-rules delete exact-poc-allow-iap-ssh $P"* ]]
  [ -z "$(grep -E ' (create|delete|start) ' <(gcloud_calls))" ]
}

@test "refuses a firewall rule of the same name that lets in more than IAP" {
  refuses_fw_rule default INGRESS False 0.0.0.0/0 "" "" tcp:22 exact-poc
  [[ "$stderr" == *"0.0.0.0/0"* ]]
}

@test "refuses a firewall rule of the same name that also admits source tags" {
  refuses_fw_rule default INGRESS False 35.235.240.0/20 peer "" tcp:22 exact-poc
}

@test "refuses a firewall rule of the same name that is disabled" {
  refuses_fw_rule default INGRESS True 35.235.240.0/20 "" "" tcp:22 exact-poc
}

@test "refuses a firewall rule of the same name on another network" {
  refuses_fw_rule other-vpc INGRESS False 35.235.240.0/20 "" "" tcp:22 exact-poc
}

@test "accepts the rule as made when gcloud prints an unset disabled as empty" {
  given_repo
  given_vm RUNNING
  expect_gcloud --stdout "$(fw_rule default INGRESS "" 35.235.240.0/20 "" "" tcp:22 exact-poc)" -- "${FW_LIST[@]}"
  expect_gcloud -- "${DEFAULTS_LIST[@]}"
  expect_gcloud --stdout "$NUMBER" -- "${NUMBER_GET[@]}"
  expect_gcloud -- "${AGENT_GRANT[@]}"
  expect_gcloud --stdout exact-poc-nightly-stop -- "${SCHEDULE_LIST[@]}"

  run_up

  [ "$status" -eq 0 ]
}

@test "stops before touching the VM when listing the default firewall rules fails" {
  given_repo
  given_vm ""
  expect_gcloud --stdout "$FW_AS_MADE" -- "${FW_LIST[@]}"
  expect_gcloud --exit 1 --stderr "ERROR: permission denied" -- "${DEFAULTS_LIST[@]}"

  run_up

  [ "$status" -ne 0 ]
  [ -z "$(grep -E ' (create|delete|start) ' <(gcloud_calls))" ]
}

@test "stops before touching the VM when listing the schedule fails" {
  given_repo
  given_vm ""
  expect_gcloud --stdout "$FW_AS_MADE" -- "${FW_LIST[@]}"
  expect_gcloud -- "${DEFAULTS_LIST[@]}"
  expect_gcloud --stdout "$NUMBER" -- "${NUMBER_GET[@]}"
  expect_gcloud -- "${AGENT_GRANT[@]}"
  expect_gcloud --exit 1 --stderr "ERROR: permission denied" -- "${SCHEDULE_LIST[@]}"

  run_up

  [ "$status" -ne 0 ]
  [ -z "$(grep -E ' (create|delete|start) ' <(gcloud_calls))" ]
}

@test "refuses when origin is not the GitHub repo the VM clones, such as a fork" {
  given_repo
  given_vm ""
  git -C "$REPO" remote set-url origin https://github.com/someone/uncharted-xo.git

  run_up

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"origin is https://github.com/someone/uncharted-xo.git"* ]]
  [[ "$stderr" == *"$GITHUB_URL"* ]]
  [ "$(gcloud_calls)" = "${STATUS[*]}" ]
}

@test "accepts an SSH origin for the same GitHub repo" {
  given_fresh_project
  git config --global "url.$BATS_TEST_TMPDIR/origin.git.insteadOf" git@github.com:kuangche-james/uncharted-xo.git
  git -C "$REPO" remote set-url origin git@github.com:kuangche-james/uncharted-xo.git

  run_up

  [ "$status" -eq 0 ]
}

@test "refuses a commit without omarchy/setup.sh before changing anything" {
  given_repo
  given_vm ""
  git -C "$REPO" rm --quiet omarchy/setup.sh
  commit_in_repo "no setup.sh"
  git -C "$REPO" push --quiet origin main

  run_up

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"has no omarchy/setup.sh"* ]]
  [ "$(gcloud_calls)" = "${STATUS[*]}" ]
}

# --restore-test (#187): a second VM, made from arch-base-xo beside the kept one.
TEST_VM=omarchy-restore-test
TEST_STATUS=("${STATUS[@]/$VM/$TEST_VM}")
TEST_CREATE=("${VM_CREATE[@]/$VM/$TEST_VM}")

# The kept VM is in state $1 (empty: missing). up.sh --restore-test creates
# the test VM all the same, and never asks about the kept one.
creates_beside_kept() {
  given_repo
  expect_gcloud --stdout "$1" -- "${STATUS[@]}"
  expect_gcloud -- "${TEST_STATUS[@]}"
  given_existing_guardrails
  expect_gcloud -- "${TEST_CREATE[@]}"

  run_up --restore-test

  [ "$status" -eq 0 ]
  calls_in_order TEST_STATUS TEST_CREATE
  [[ "$(gcloud_calls)" != *"$VM"* ]]
  [[ "$(cat "$(metadata_file user-data)")" == *"checkout --detach $HEAD_SHA "* ]]
  [[ "$output" == *"get-serial-port-output $TEST_VM $P $Z"* ]]
  [[ "$output" == *"gcloud compute ssh arch@$TEST_VM $P $Z --tunnel-through-iap"* ]]
  [[ "$output" == *"delete-restore-test.sh"* ]]
}

@test "--restore-test creates the test VM while the kept one is stopped" {
  creates_beside_kept TERMINATED
}

@test "--restore-test creates the test VM while the kept one is running" {
  creates_beside_kept RUNNING
}

@test "--restore-test creates the test VM when the kept one is missing" {
  creates_beside_kept ""
}

@test "on a fresh project, --restore-test makes the same guardrails" {
  given_repo
  expect_gcloud -- "${TEST_STATUS[@]}"
  given_fresh_guardrails
  expect_gcloud -- "${TEST_CREATE[@]}"

  run_up --restore-test

  [ "$status" -eq 0 ]
  calls_in_order FW_CREATE SCHEDULE_CREATE TEST_CREATE
}

@test "--restore-test and --commit go together, in either order" {
  local args fix_sha
  given_repo
  git -C "$REPO" checkout --quiet -b fix
  commit_in_repo "an agent's fix"
  git -C "$REPO" push --quiet origin fix
  fix_sha="$(git -C "$REPO" rev-parse HEAD)"
  git -C "$REPO" checkout --quiet main
  expect_gcloud -- "${TEST_STATUS[@]}"
  given_existing_guardrails
  expect_gcloud -- "${TEST_CREATE[@]}"

  for args in "--restore-test --commit fix" "--commit fix --restore-test"; do
    # shellcheck disable=SC2086 # two or three words on purpose
    run_up $args
    [ "$status" -eq 0 ]
    [[ "$output" == *"Creating $TEST_VM; first boot checks out $fix_sha"* ]]
  done
}

@test "refuses --commit without a ref, before calling gcloud" {
  # Read as a ref, --restore-test would leave the run to start the kept VM.
  local args
  given_repo

  for args in "--restore-test --commit" "--commit --restore-test"; do
    # shellcheck disable=SC2086 # two words on purpose
    run_up $args
    [ "$status" -ne 0 ]
    [[ "$stderr" == *"Usage: up.sh"* ]]
  done
  [ -z "$(gcloud_calls)" ]
}

@test "--restore-test refuses a test VM that already exists, whatever its state" {
  local state
  given_repo
  for state in RUNNING TERMINATED SUSPENDED STOPPING; do
    expect_gcloud --once --stdout "$state" -- "${TEST_STATUS[@]}"

    run_up --restore-test

    [ "$status" -ne 0 ]
    [[ "$stderr" == *"$TEST_VM already exists ($state)"* ]]
    [[ "$stderr" == *"delete-restore-test.sh"* ]]
  done
  [ "$(gcloud_calls | sort -u)" = "${TEST_STATUS[*]}" ]
}

@test "when creating the test VM fails, the rerun it names keeps --restore-test and --commit" {
  # A plain up.sh would start the kept VM instead.
  given_repo
  expect_gcloud -- "${TEST_STATUS[@]}"
  given_existing_guardrails
  expect_gcloud --exit 1 -- "${TEST_CREATE[@]}"

  run_up --restore-test --commit main

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"rerun up.sh --restore-test --commit main"* ]]
  # The cause may be a test disk left behind without its VM.
  [[ "$stderr" == *"delete-restore-test.sh"* ]]
}
