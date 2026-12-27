#!/usr/bin/env bash
# Runs the tests of tools/pr-analysis with their pinned tools. Linux x86-64; needs uv and Git.
set -euo pipefail
cd "$(dirname "$0")/../.."
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

uv venv -q --python 3.12 "$tmp/venv"
export VIRTUAL_ENV="$tmp/venv" PATH="$tmp/venv/bin:$PATH"
uv pip install -q --no-deps --require-hashes --only-binary :all: \
  -r tools/pr-analysis/requirements.txt -r tools/pr-analysis/coverage.lock
uv pip check
uv pip install -q pytest==9.2.0 PyYAML==6.0.3
python -B -m unittest discover tools/pr-analysis
