#!/usr/bin/env bash
# setup.sh's exact step, run as arch (#90; decided in #81 Q1-Q4): Exact at
# exact-app/exact.pin in ~/exact, `exact setup`, then exact-app's production
# build, copied to ~/.local/lib/exact-app/ for exact-app.service, and its dev
# build, left in exact-app/target/host-dev/. setup.sh puts ~/.cargo/bin on
# PATH first. A rerun rebuilds incrementally.
set -euo pipefail

OMARCHY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP="$(dirname "$OMARCHY_DIR")/exact-app"
EXACT_DIR="$HOME/exact"

# shellcheck source=/dev/null # exact.pin: EXACT_REPO, EXACT_SHA, EXACT_CHECKED
source "$APP/exact.pin"

step() { printf '\n== %s\n' "$*"; }

# Exact at the pin, as exact-app/scripts/check.sh checks it out: fetched by
# SHA, into the checkout that is there if there is one (#81 Q2).
step "Exact at $EXACT_SHA"
mkdir -p "$EXACT_DIR"
# .git is a folder in a clone and a file in a linked worktree.
if [[ ! -e $EXACT_DIR/.git ]]; then
  (cd "$EXACT_DIR" && git init -q)
  git -C "$EXACT_DIR" remote add origin "$EXACT_REPO"
else
  # The spike's checkout may name another remote (an SSH URL needs keys arch
  # may not have under runuser).
  git -C "$EXACT_DIR" remote set-url origin "$EXACT_REPO" 2>/dev/null \
    || git -C "$EXACT_DIR" remote add origin "$EXACT_REPO"
fi
git -C "$EXACT_DIR" fetch --depth 1 origin "$EXACT_SHA"
git -C "$EXACT_DIR" checkout -q --detach FETCH_HEAD
head="$(git -C "$EXACT_DIR" rev-parse HEAD)"
if [[ $head != "$EXACT_SHA" ]]; then
  printf 'exact-build: %s is at %s, not at exact.pin (%s)\n' "$EXACT_DIR" "$head" "$EXACT_SHA" >&2
  exit 1
fi
# A detached checkout keeps local edits, so the SHA alone doesn't prove the
# files. Assigned first, so a failing `git status` stops the script.
changes="$(git -C "$EXACT_DIR" status --porcelain --untracked-files=no)"
if [[ -n $changes ]]; then
  printf 'exact-build: %s has local changes to Exact'"'"'s files; setup.sh builds only the pin as it is\n' "$EXACT_DIR" >&2
  git -C "$EXACT_DIR" status --short --untracked-files=no >&2
  exit 1
fi

# Every platform's tools: at the pin only plain `setup` installs anything
# (`--platform linux` works only with `--check`). It needs ~/.cargo/bin on
# PATH, or it fails after installing wasm-bindgen there (#81 Q3).
step "exact setup"
(cd "$EXACT_DIR" && bun scripts/exact.mjs setup)

# exact-app's production build, for exact-app.service (#81 Q4). At the pin both
# builds land in target/host-dev/ (only the trust differs), so this one is
# copied out before the dev build replaces it. The build prints the binary and
# its desktop entry as its last two lines on stdout: scripts/build-linux.mjs
# at the pin, lines 92-93, which app-cli.mjs runs with stdout inherited and
# prints nothing after.
step "exact-app production build"
LIB_DIR="$HOME/.local/lib/exact-app"
BUILD_OUT="$(mktemp)"
trap 'rm -f "$BUILD_OUT"' EXIT
cd "$APP"
export EXACT="$EXACT_DIR"
bun exact.mjs feedback never
EXACT_UPDATE_TRUST=production bun exact.mjs linux | tee "$BUILD_OUT"
bin="$(tail -n2 "$BUILD_OUT" | head -n1)"
entry="$(tail -n1 "$BUILD_OUT")"
if [[ ! -x $bin || $entry != *.desktop || ! -f $entry ]]; then
  printf 'exact-build: the production build did not end with its binary and desktop entry\n' >&2
  exit 1
fi
# Each copy goes in under a temporary name and is renamed over the old one: a
# running binary can't be overwritten in place. The entry's Exec names the
# copy, not the build, which the dev build below replaces; its Path stays
# exact-app/, where the host reads its assets.
mkdir -p "$LIB_DIR"
entry_name="$(basename "$entry")"
while IFS= read -r line; do
  printf '%s\n' "${line//"$bin"/"$LIB_DIR/exact-app"}"
done < "$entry" > "$LIB_DIR/.$entry_name.new"
# Exact writes Exec= as the bare path unless it needs quoting or file
# arguments; anything else would leave the copy launching the dev build.
if ! grep -qxF "Exec=$LIB_DIR/exact-app" "$LIB_DIR/.$entry_name.new"; then
  rm -f "$LIB_DIR/.$entry_name.new"
  printf 'exact-build: %s has no Exec= line naming %s alone; not copying the production build\n' "$entry" "$bin" >&2
  grep '^Exec=' "$entry" >&2 || true
  exit 1
fi
# A copy already the same is left alone, as setup.sh leaves its own files.
if ! cmp -s "$bin" "$LIB_DIR/exact-app"; then
  install -m 755 "$bin" "$LIB_DIR/.exact-app.new"
  mv -f "$LIB_DIR/.exact-app.new" "$LIB_DIR/exact-app"
fi
if cmp -s "$LIB_DIR/.$entry_name.new" "$LIB_DIR/$entry_name"; then
  rm -f "$LIB_DIR/.$entry_name.new"
else
  mv -f "$LIB_DIR/.$entry_name.new" "$LIB_DIR/$entry_name"
fi

# The dev build, the one `bun exact.mjs test linux` and the agent drive. It
# stays in target/host-dev/ (#81 Q4).
step "exact-app dev build"
bun exact.mjs linux
