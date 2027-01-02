#!/usr/bin/env bats
# vnc.sh: opens the IAP tunnel to the VM's VNC server, and optionally the
# Workbench (#47; #30, #33).

bats_require_minimum_version 1.5.0
load helpers

P=--project=uncharted-xo
Z=--zone=us-central1-a
VM=omarchy-exact-poc

STATUS=(compute instances list "$P" --zones=us-central1-a "--filter=name=$VM" "--format=value(status)")
TUNNEL=(compute ssh "arch@$VM" "$P" "$Z" --tunnel-through-iap --
  -N -o ExitOnForwardFailure=yes -L 127.0.0.1:5900:127.0.0.1:5900)

run_vnc() {
  run --separate-stderr "$GCP_DIR/vnc.sh" "$@"
}

@test "tunnels 5900 to a running VM and says where to point the VNC client" {
  expect_gcloud --stdout RUNNING -- "${STATUS[@]}"
  expect_gcloud -- "${TUNNEL[@]}"

  run_vnc

  [ "$status" -eq 0 ]
  calls_in_order STATUS TUNNEL
  [[ "$output" == *"Point your VNC client at 127.0.0.1:5900"* ]]
  [[ "$output" == *"Ctrl-C closes the tunnel"* ]]
  [[ "$output" != *"2718"* ]]
}

@test "refuses a stopped VM, opens no tunnel and points to up.sh" {
  expect_gcloud --stdout TERMINATED -- "${STATUS[@]}"

  run_vnc

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"$VM is TERMINATED, not RUNNING"* ]]
  [[ "$stderr" == *"infra/gcp/up.sh"* ]]
  [[ "$(gcloud_calls)" != *"compute ssh"* ]]
}

@test "refuses a suspended VM and gives the resume command, since up.sh won't start it" {
  expect_gcloud --stdout SUSPENDED -- "${STATUS[@]}"

  run_vnc

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"gcloud compute instances resume $VM $P $Z"* ]]
  [[ "$(gcloud_calls)" != *"compute ssh"* ]]
}

@test "refuses a VM that is still starting or stopping and asks for a rerun" {
  expect_gcloud --stdout STAGING -- "${STATUS[@]}"

  run_vnc

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"$VM is STAGING"* ]]
  [[ "$stderr" == *"rerun vnc.sh"* ]]
  [[ "$stderr" != *"up.sh"* ]]
}

@test "refuses when the VM doesn't exist and points to up.sh" {
  expect_gcloud -- "${STATUS[@]}"

  run_vnc

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"$VM doesn't exist"* ]]
  [[ "$stderr" == *"infra/gcp/up.sh"* ]]
  [[ "$(gcloud_calls)" != *"compute ssh"* ]]
}

@test "--workbench also tunnels 2718 and says where to open the Workbench" {
  expect_gcloud --stdout RUNNING -- "${STATUS[@]}"
  expect_gcloud -- "${TUNNEL[@]}" -L 127.0.0.1:2718:127.0.0.1:2718

  run_vnc --workbench

  [ "$status" -eq 0 ]
  [[ "$output" == *"Point your VNC client at 127.0.0.1:5900"* ]]
  [[ "$output" == *"Open the Workbench at http://localhost:2718"* ]]
}

@test "refuses an unknown argument before calling gcloud" {
  run_vnc --wrokbench

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"Usage: vnc.sh [--workbench]"* ]]
  [ "$(gcloud_calls)" = "" ]
}

ACCOUNT=(config get-value account)
GRANT=(projects add-iam-policy-binding uncharted-xo --member=user:owner@example.com
  --role=roles/iap.tunnelResourceAccessor --condition=None "--format=none")
DENIED="ERROR: (gcloud.compute.start-iap-tunnel) Error while connecting [4033: 'not authorized']."

@test "when IAP says 4033 not authorized, offers the tunnel role, grants it on yes and retries" {
  expect_gcloud --stdout RUNNING -- "${STATUS[@]}"
  expect_gcloud --once --exit 255 --stderr "$DENIED" -- "${TUNNEL[@]}"
  expect_gcloud --stdout owner@example.com -- "${ACCOUNT[@]}"
  expect_gcloud -- "${GRANT[@]}"
  expect_gcloud -- "${TUNNEL[@]}"

  run_vnc <<< $'y\n\n'

  [ "$status" -eq 0 ]
  calls_in_order STATUS TUNNEL ACCOUNT GRANT TUNNEL
  [[ "$output" == *"roles/iap.tunnelResourceAccessor"* ]]
  [[ "$output" == *"owner@example.com"* ]]
}

@test "on no, grants nothing and prints the command to grant the role by hand" {
  expect_gcloud --stdout RUNNING -- "${STATUS[@]}"
  expect_gcloud --exit 255 --stderr "$DENIED" -- "${TUNNEL[@]}"
  expect_gcloud --stdout owner@example.com -- "${ACCOUNT[@]}"

  run_vnc <<< $'n\n'

  [ "$status" -ne 0 ]
  [[ "$(gcloud_calls)" != *"add-iam-policy-binding"* ]]
  [[ "$stderr" == *"gcloud projects add-iam-policy-binding uncharted-xo --member=user:owner@example.com --role=roles/iap.tunnelResourceAccessor"* ]]
}

@test "any other tunnel failure shows gcloud's error and offers no grant" {
  expect_gcloud --stdout RUNNING -- "${STATUS[@]}"
  expect_gcloud --exit 255 --stderr "bind [127.0.0.1]:5900: Address already in use" -- "${TUNNEL[@]}"

  run_vnc < /dev/null

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"Address already in use"* ]]
  [[ "$output" != *"tunnelResourceAccessor"* ]]
  [[ "$(gcloud_calls)" != *"get-value account"* ]]
}

@test "when the retry is still refused, says the grant may still be spreading" {
  expect_gcloud --stdout RUNNING -- "${STATUS[@]}"
  expect_gcloud --exit 255 --stderr "$DENIED" -- "${TUNNEL[@]}"
  expect_gcloud --stdout owner@example.com -- "${ACCOUNT[@]}"
  expect_gcloud -- "${GRANT[@]}"

  run_vnc <<< $'y\n\n'

  [ "$status" -ne 0 ]
  [ "$(gcloud_calls | grep -c 'compute ssh')" -eq 2 ]
  [[ "$stderr" == *"still refused"* ]]
  [[ "$stderr" == *"rerun vnc.sh"* ]]
}

@test "offers no grant when no account is signed in, and says to sign in" {
  expect_gcloud --stdout RUNNING -- "${STATUS[@]}"
  expect_gcloud --exit 255 --stderr "$DENIED" -- "${TUNNEL[@]}"
  expect_gcloud -- "${ACCOUNT[@]}"

  run_vnc <<< $'y\n\n'

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"gcloud auth login"* ]]
  [[ "$(gcloud_calls)" != *"add-iam-policy-binding"* ]]
}

@test "a yes without a newline grants nothing: only a whole line counts" {
  expect_gcloud --stdout RUNNING -- "${STATUS[@]}"
  expect_gcloud --exit 255 --stderr "$DENIED" -- "${TUNNEL[@]}"
  expect_gcloud --stdout owner@example.com -- "${ACCOUNT[@]}"

  run_vnc < <(printf y)

  [ "$status" -ne 0 ]
  [[ "$(gcloud_calls)" != *"add-iam-policy-binding"* ]]
}

@test "a 4033 that is part of another number offers no grant" {
  expect_gcloud --stdout RUNNING -- "${STATUS[@]}"
  expect_gcloud --exit 255 --stderr "ssh: connect to host port 40330: Connection refused" -- "${TUNNEL[@]}"

  run_vnc < /dev/null

  [ "$status" -ne 0 ]
  [[ "$(gcloud_calls)" != *"get-value account"* ]]
}

# --restore-test (#187): the VM up.sh --restore-test made.
TEST_VM=omarchy-restore-test
TEST_STATUS=("${STATUS[@]/$VM/$TEST_VM}")
TEST_TUNNEL=("${TUNNEL[@]/$VM/$TEST_VM}")

@test "--restore-test tunnels to the test VM, with or without --workbench" {
  expect_gcloud --stdout RUNNING -- "${TEST_STATUS[@]}"
  expect_gcloud -- "${TEST_TUNNEL[@]}"
  expect_gcloud -- "${TEST_TUNNEL[@]}" -L 127.0.0.1:2718:127.0.0.1:2718

  run_vnc --restore-test
  [ "$status" -eq 0 ]
  [[ "$output" != *2718* ]]
  run_vnc --workbench --restore-test
  [ "$status" -eq 0 ]
  [[ "$output" == *"http://localhost:2718"* ]]
}

@test "--restore-test never sends the owner to plain up.sh, which starts the kept VM" {
  expect_gcloud --once --stdout TERMINATED -- "${TEST_STATUS[@]}"
  expect_gcloud -- "${TEST_STATUS[@]}"

  run_vnc --restore-test
  [ "$status" -ne 0 ]
  [[ "$stderr" == *"gcloud compute instances start $TEST_VM $P $Z"* ]]
  [[ "$stderr" == *"--restore-test"* ]]
  run_vnc --restore-test
  [ "$status" -ne 0 ]
  [[ "$stderr" == *"up.sh --restore-test"* ]]
}
