#!/usr/bin/env bash
# Runs the offline omarchy tests. Needs bats-core; nothing touches the network.
set -euo pipefail
cd "$(dirname "$0")"
exec bats "$@" .
