#!/usr/bin/env bats
# The fake gcloud: tests declare the commands they expect; anything else fails.

bats_require_minimum_version 1.5.0
load helpers

@test "a declared command gets its canned output and exit code, and is logged" {
  expect_gcloud --exit 3 --stdout "TWD" --stderr "warning: hi" -- \
    billing accounts describe 0X0X0X-0X0X0X-0X0X0X "--format=value(currencyCode)"

  run --separate-stderr gcloud billing accounts describe 0X0X0X-0X0X0X-0X0X0X "--format=value(currencyCode)"

  [ "$status" -eq 3 ]
  [ "$output" = "TWD" ]
  [ "$stderr" = "warning: hi" ]
  [ "$(gcloud_calls)" = "billing accounts describe 0X0X0X-0X0X0X-0X0X0X --format=value(currencyCode)" ]
}

@test "an undeclared command fails loudly and is logged as unexpected" {
  run --separate-stderr gcloud services enable storage.googleapis.com

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"unexpected command: services enable storage.googleapis.com"* ]]
  [ "$(gcloud_unexpected)" = "services enable storage.googleapis.com" ]
  # Don't let the shared teardown fail this test for the call it provoked.
  : > "$FAKE_GCLOUD_DIR/unexpected.log"
}

@test "declaring the same command twice is refused, so answers are never picked by chance" {
  expect_gcloud --stdout "TWD" -- billing accounts describe X
  run expect_gcloud --stdout "USD" -- billing accounts describe X

  [ "$status" -ne 0 ]
  [[ "$output" == *"already declared: billing accounts describe X"* ]]
}

@test "a --once declaration after a plain one of the same command is refused, since it could never answer" {
  expect_gcloud -- compute ssh vm
  run expect_gcloud --once --exit 255 -- compute ssh vm

  [ "$status" -ne 0 ]
  [[ "$output" == *"already declared: compute ssh vm"* ]]
}

@test "--metadata-from-file files are kept for the test, and match a declaration that writes each path as @" {
  printf 'arch:ssh-ed25519 AAAA me\n' > "$BATS_TEST_TMPDIR/keys"
  printf '#cloud-config\n' > "$BATS_TEST_TMPDIR/ud"
  expect_gcloud -- compute instances create vm --metadata-from-file=ssh-keys=@,user-data=@

  run gcloud compute instances create vm \
    "--metadata-from-file=ssh-keys=$BATS_TEST_TMPDIR/keys,user-data=$BATS_TEST_TMPDIR/ud"
  rm "$BATS_TEST_TMPDIR/keys" "$BATS_TEST_TMPDIR/ud" # the script deletes its temp files

  [ "$status" -eq 0 ]
  [ "$(cat "$(metadata_file ssh-keys)")" = "arch:ssh-ed25519 AAAA me" ]
  [ "$(cat "$(metadata_file user-data)")" = "#cloud-config" ]
}

@test "a declaration with the real --metadata-from-file paths still matches" {
  printf 'x\n' > "$BATS_TEST_TMPDIR/s"
  expect_gcloud -- compute instances create vm "--metadata-from-file=startup-script=$BATS_TEST_TMPDIR/s"

  run gcloud compute instances create vm "--metadata-from-file=startup-script=$BATS_TEST_TMPDIR/s"

  [ "$status" -eq 0 ]
}

@test "metadata_file fails for a key no command passed" {
  run --separate-stderr metadata_file user-data

  [ "$status" -ne 0 ]
  [[ "$stderr" == *"no --metadata-from-file key user-data"* ]]
}

@test "calls_in_order fails when the commands came in another order" {
  expect_gcloud -- a
  expect_gcloud -- b
  gcloud b
  gcloud a
  A=(a)
  B=(b)

  calls_in_order B A
  run calls_in_order A B

  [ "$status" -ne 0 ]
  [[ "$output" == *"not called (in order): b"* ]]
}

@test "an undeclared command naming a missing metadata file is still logged as unexpected" {
  run --separate-stderr gcloud compute instances create vm "--metadata-from-file=user-data=$BATS_TEST_TMPDIR/gone"

  [ "$status" -eq 97 ]
  [[ "$(gcloud_unexpected)" == *"compute instances create vm"* ]]
  : > "$FAKE_GCLOUD_DIR/unexpected.log"
}

@test "a --once declaration answers one call, then the next declaration of the same command answers" {
  expect_gcloud --once --exit 255 --stderr "4033: 'not authorized'" -- compute ssh vm
  expect_gcloud -- compute ssh vm

  run --separate-stderr gcloud compute ssh vm
  [ "$status" -eq 255 ]
  [[ "$stderr" == *"4033"* ]]

  run --separate-stderr gcloud compute ssh vm
  [ "$status" -eq 0 ]
  [ "$stderr" = "" ]
}
