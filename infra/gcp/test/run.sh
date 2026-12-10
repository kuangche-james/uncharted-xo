#!/usr/bin/env bash
# Runs the offline infra/gcp tests against the fake gcloud. Needs bats-core.
set -euo pipefail
cd "$(dirname "$0")"
exec bats "$@" .
