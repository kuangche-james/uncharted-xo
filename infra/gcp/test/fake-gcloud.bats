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
