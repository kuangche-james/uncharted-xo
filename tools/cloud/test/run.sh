#!/usr/bin/env bash
# Runs the offline tools/cloud tests. Needs bats-core and git.
set -euo pipefail
cd "$(dirname "$0")"
exec bats "$@" .
