#!/usr/bin/env bash
# Runs the offline exact-app tests (check.sh's logic, with fake tools). Needs
# bats-core; nothing builds or touches the network.
set -euo pipefail
cd "$(dirname "$0")"
exec bats "$@" .
