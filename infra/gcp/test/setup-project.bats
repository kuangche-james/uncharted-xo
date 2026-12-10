#!/usr/bin/env bats
# setup-project.sh: enables the project's APIs and creates the NTD 100 budget.

bats_require_minimum_version 1.5.0
load helpers

ACCOUNT=0X0X0X-0X0X0X-0X0X0X
BUDGET_CREATE=(billing budgets create "--billing-account=$ACCOUNT"
  --display-name=uncharted-xo-ntd-100 --calendar-period=month
  --filter-projects=projects/uncharted-xo --budget-amount=100TWD
  --threshold-rule=percent=0.5 --threshold-rule=percent=0.9
  --threshold-rule=percent=1.0 --credit-types-treatment=exclude-all-credits
  --billing-project=uncharted-xo)

# The project bills to $ACCOUNT, whose currency is $1.
given_billing_currency() {
  expect_gcloud --stdout "billingAccounts/$ACCOUNT" -- \
    billing projects describe uncharted-xo "--format=value(billingAccountName)"
  expect_gcloud --stdout "$1" -- \
    billing accounts describe "$ACCOUNT" "--format=value(currencyCode)"
}

# These APIs (one argument each, maybe none) are already enabled.
given_enabled_apis() {
  local IFS=$'\n'
  expect_gcloud --stdout "$*" -- \
    services list --enabled --project=uncharted-xo "--format=value(config.name)"
}

# These budget display names (maybe none) already exist on the account.
given_budgets() {
  local IFS=$'\n'
  expect_gcloud --stdout "$*" -- \
    billing budgets list "--billing-account=$ACCOUNT" \
    "--format=value(displayName)" --billing-project=uncharted-xo
}

# Runs the wizard, pressing Enter at every pause.
run_wizard() {
  run --separate-stderr bash -c 'yes "" | "$1"' _ "$GCP_DIR/setup-project.sh"
}

called() {
  local want="$*"
  grep -qxF -- "$want" <(gcloud_calls)
}

@test "on a TWD account, enables the three APIs and creates the 100TWD budget" {
  given_billing_currency TWD
  given_enabled_apis
  expect_gcloud -- services enable compute.googleapis.com iap.googleapis.com \
    billingbudgets.googleapis.com --project=uncharted-xo
  given_budgets
  expect_gcloud -- "${BUDGET_CREATE[@]}"

  run_wizard

  [ "$status" -eq 0 ]
  called services enable compute.googleapis.com iap.googleapis.com \
    billingbudgets.googleapis.com --project=uncharted-xo
  called "${BUDGET_CREATE[@]}"
  [[ "$(gcloud_calls)" != *storage* ]]
}

@test "on a non-TWD account, stops before changing anything and prints the USD rule" {
  given_billing_currency USD

  run_wizard

  [ "$status" -ne 0 ]
  [[ "$output" == *"USD equivalent of NTD 100, rounded down"* ]]
  [[ "$output" == *"about 3USD"* ]]
  [[ "$output" == *"docs/research/gcp-runtime.md"* ]]
  [[ "$(gcloud_calls)" != *"services enable"* ]]
  [[ "$(gcloud_calls)" != *"budgets"* ]]
}

@test "on a rerun, reports enabled APIs and the existing budget without creating them" {
  given_billing_currency TWD
  given_enabled_apis compute.googleapis.com oslogin.googleapis.com \
    iap.googleapis.com billingbudgets.googleapis.com
  given_budgets "Some other budget" uncharted-xo-ntd-100

  run_wizard

  [ "$status" -eq 0 ]
  [[ "$output" == *"compute.googleapis.com is already enabled"* ]]
  [[ "$output" == *"billingbudgets.googleapis.com is already enabled"* ]]
  [[ "$output" == *"Budget uncharted-xo-ntd-100 already exists"* ]]
  [[ "$(gcloud_calls)" != *"services enable"* ]]
  [[ "$(gcloud_calls)" != *"budgets create"* ]]
}

@test "enables only the APIs that are still off" {
  given_billing_currency TWD
  given_enabled_apis iap.googleapis.com
  expect_gcloud -- services enable compute.googleapis.com \
    billingbudgets.googleapis.com --project=uncharted-xo
  given_budgets uncharted-xo-ntd-100

  run_wizard

  [ "$status" -eq 0 ]
  called services enable compute.googleapis.com billingbudgets.googleapis.com \
    --project=uncharted-xo
}

@test "when creating the budget is denied, names the billing-account roles and shows gcloud's error" {
  given_billing_currency TWD
  given_enabled_apis compute.googleapis.com iap.googleapis.com \
    billingbudgets.googleapis.com
  given_budgets
  expect_gcloud --exit 1 \
    --stderr "ERROR: (gcloud.billing.budgets.create) PERMISSION_DENIED: The caller does not have permission" \
    -- "${BUDGET_CREATE[@]}"

  run_wizard

  [ "$status" -ne 0 ]
  [[ "$output$stderr" == *"PERMISSION_DENIED: The caller does not have permission"* ]]
  [[ "$output$stderr" == *"Billing Account Administrator or Billing Account Costs Manager"* ]]
  [[ "$output$stderr" == *"on billing account $ACCOUNT"* ]]
}

@test "on a EUR account, asks for the EUR equivalent, not USD" {
  given_billing_currency EUR

  run_wizard

  [ "$status" -ne 0 ]
  [[ "$output" == *"EUR equivalent of NTD 100, rounded down"* ]]
  [[ "$(gcloud_calls)" != *"services enable"* ]]
}

@test "when the project has no billing account, says to link one and changes nothing" {
  expect_gcloud --stdout "" -- \
    billing projects describe uncharted-xo "--format=value(billingAccountName)"

  run_wizard

  [ "$status" -ne 0 ]
  [[ "$output" == *"has no billing account linked"* ]]
  [[ "$(gcloud_calls)" == "billing projects describe uncharted-xo --format=value(billingAccountName)" ]]
}

@test "when listing budgets is denied, still names the billing-account roles" {
  given_billing_currency TWD
  given_enabled_apis compute.googleapis.com iap.googleapis.com \
    billingbudgets.googleapis.com
  expect_gcloud --exit 1 \
    --stderr "ERROR: (gcloud.billing.budgets.list) PERMISSION_DENIED: The caller does not have permission" \
    -- billing budgets list "--billing-account=$ACCOUNT" \
    "--format=value(displayName)" --billing-project=uncharted-xo

  run_wizard

  [ "$status" -ne 0 ]
  [[ "$output$stderr" == *"PERMISSION_DENIED"* ]]
  [[ "$output$stderr" == *"Billing Account Administrator or Billing Account Costs Manager"* ]]
  [[ "$(gcloud_calls)" != *"budgets create"* ]]
}
