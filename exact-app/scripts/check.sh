#!/usr/bin/env bash
# The exact-app check (#87; Q2 on #83): Exact at exact.pin, the lean setup
# (#84 Q3), the Linux build, then the smoke test (app.test.contract) against the
# real Writer on fixtures. Arch only, networked. The exact-app CI job runs it in
# an archlinux:latest container, and an agent runs it in the Arch root that
# sandbox-root.sh makes. Settings, all optional:
#   EXACT_DIR       Exact's checkout (default ~/exact; made if missing)
#   WRITER_TIMEOUT  seconds to wait for the Writer's /kpi (default 120)
set -euo pipefail

APP="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO="$(dirname "$APP")"
EXACT_DIR="${EXACT_DIR:-$HOME/exact}"
WRITER_TIMEOUT="${WRITER_TIMEOUT:-120}"
KPI_URL=http://127.0.0.1:8787/kpi
# Exact's build tools on Arch (docs/research/exact-linux-setup.md § Arch packages),
# plus uv for the Writer and curl to wait for it.
PACKAGES=(base-devel clang lld git bun rustup uv curl pkgconf libinput libdrm mesa
  systemd-libs libxkbcommon fontconfig freetype2 wayland)

# shellcheck source=/dev/null # exact.pin: EXACT_REPO, EXACT_SHA, EXACT_CHECKED
source "$APP/exact.pin"

step() { printf '\n== %s\n' "$*"; }

step "Arch packages"
pacman -Syu --needed --noconfirm "${PACKAGES[@]}"
export PATH="$HOME/.cargo/bin:$PATH"

step "Exact at $EXACT_SHA"
mkdir -p "$EXACT_DIR"
EXACT_DIR="$(cd "$EXACT_DIR" && pwd)"
if [[ ! -d $EXACT_DIR/.git ]]; then
  (cd "$EXACT_DIR" && git init -q)
  git -C "$EXACT_DIR" remote add origin "$EXACT_REPO"
fi
git -C "$EXACT_DIR" fetch --depth 1 origin "$EXACT_SHA"
git -C "$EXACT_DIR" checkout -q --detach FETCH_HEAD
head="$(git -C "$EXACT_DIR" rev-parse HEAD)"
if [[ $head != "$EXACT_SHA" ]]; then
  printf 'check: %s is at %s, not at exact.pin (%s)\n' "$EXACT_DIR" "$head" "$EXACT_SHA" >&2
  exit 1
fi
# A detached checkout keeps local edits, so the SHA alone doesn't prove the
# files. Assigned first, so a failing `git status` stops the script.
changes="$(git -C "$EXACT_DIR" status --porcelain --untracked-files=no)"
if [[ -n $changes ]]; then
  printf 'check: %s has local changes to Exact'"'"'s files; the check builds only the pin as it is\n' "$EXACT_DIR" >&2
  git -C "$EXACT_DIR" status --short --untracked-files=no >&2
  exit 1
fi

step "Lean setup"
(
  cd "$EXACT_DIR"
  rustup toolchain install
  bun install --frozen-lockfile
  cargo run --locked --manifest-path vendor/ibex/crates/hermes-lean-sys-installer/Cargo.toml \
    -- --target x86_64-unknown-linux-gnu
  cargo fetch --locked
  bun scripts/exact.mjs setup --check --platform linux
)

step "Build"
cd "$APP"
export EXACT="$EXACT_DIR"
bun exact.mjs feedback never
bun exact.mjs linux

step "Writer on fixtures"
# Anything but a refused connection (curl's exit 7) means the port is taken:
# another Writer, some other server, or a listener that never answers.
probe=0
curl -sS --max-time 5 -o /dev/null "$KPI_URL" 2>/dev/null || probe=$?
if ((probe != 7)); then
  printf 'check: something already answers on %s; stop it so the test reads a Writer on fixtures\n' "$KPI_URL" >&2
  exit 1
fi
# The Writer's venv and data go in a temporary folder, so the run leaves
# analytics/.venv as it was.
WRITER_DIR="$(mktemp -d)"
WRITER_PID=""
# shellcheck disable=SC2329 # the EXIT trap below runs it
stop_writer() {
  if [[ -n $WRITER_PID ]]; then
    kill "$WRITER_PID" 2>/dev/null || true
    wait "$WRITER_PID" 2>/dev/null || true
  fi
  rm -rf "$WRITER_DIR"
}
trap stop_writer EXIT
export UV_PROJECT_ENVIRONMENT="$WRITER_DIR/venv"
(cd "$REPO/analytics" && uv sync --locked)
(cd "$REPO/analytics" && exec uv run --locked python -m analytics.poller --serve --fixtures \
  --data-dir "$WRITER_DIR/data") > "$WRITER_DIR/writer.log" 2>&1 &
WRITER_PID=$!
# /kpi answers as soon as the API is up, which can be before the first fixture
# capture lands, so wait for a captured_at.
deadline=$((SECONDS + WRITER_TIMEOUT))
answered=""
until [[ $answered =~ \"captured_at\":[[:space:]]*\" ]]; do
  alive=yes
  kill -0 "$WRITER_PID" 2>/dev/null || alive=""
  if [[ -z $alive ]] || ((SECONDS >= deadline)); then
    if [[ -z $alive ]]; then
      printf 'check: the Writer stopped before it answered on /kpi; its log:\n' >&2
    elif [[ -n $answered ]]; then
      printf 'check: the Writer had no Pulse Snapshot on /kpi after %s s; its log:\n' "$WRITER_TIMEOUT" >&2
    else
      printf 'check: the Writer gave no answer on /kpi after %s s; its log:\n' "$WRITER_TIMEOUT" >&2
    fi
    cat "$WRITER_DIR/writer.log" >&2
    exit 1
  fi
  sleep 1
  # Each try may take at most what is left of WRITER_TIMEOUT (and 5 s); with
  # nothing left, go back to the top, which reports the timeout.
  left=$((deadline - SECONDS))
  ((left < 1)) && continue
  ((left > 5)) && left=5
  answered="$(curl -fsS --max-time "$left" "$KPI_URL" 2>/dev/null)" || answered=""
done

step "Smoke test"
status=0
bun exact.mjs test linux || status=$?
if ((status != 0)); then
  printf 'check: the smoke test failed (exit %s); the Writer'"'"'s log:\n' "$status" >&2
  cat "$WRITER_DIR/writer.log" >&2
fi
exit "$status"
