#!/usr/bin/env bash
# Runs the offline tools/shell tests. Needs bats-core and python3.
set -euo pipefail
cd "$(dirname "$0")"
exec bats "$@" .
