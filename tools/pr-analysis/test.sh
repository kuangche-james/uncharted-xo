#!/usr/bin/env bash
# Runs the tests of tools/pr-analysis with their pinned tools. Linux x86-64; needs uv and curl.
set -euo pipefail
cd "$(dirname "$0")/../.."
bin="$(mktemp -d)"
trap 'rm -rf "$bin"' EXIT

# The same Groma as in .github/workflows/analytics-ci.yml.
curl -fsSL --retry 2 --max-time 45 -o "$bin/groma.tar.gz" \
  https://github.com/CramBL/groma/releases/download/v0.8.0/groma-x86_64-unknown-linux-gnu.tar.gz
echo "65ec8eb770a8d509c4938cfe942498976f8704f353468ead49bfb54ab6dbbce8  $bin/groma.tar.gz" | sha256sum -c --quiet -
tar -xzf "$bin/groma.tar.gz" -C "$bin" groma

uv venv -q --python 3.12 "$bin/venv"
export VIRTUAL_ENV="$bin/venv" PATH="$bin/venv/bin:$bin:$PATH"
uv pip install -q --no-deps --require-hashes --only-binary :all: \
  -r tools/pr-analysis/requirements.txt -r tools/pr-analysis/coverage.lock
uv pip check
uv pip install -q pytest==9.2.0 PyYAML==6.0.3
python -B -m unittest discover tools/pr-analysis
