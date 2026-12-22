#!/usr/bin/env bash
# Packs M4's evidence into ~/m4-evidence.tar.gz for docs/evidence/m4/ (#138,
# decided in #124 and #125). Run it on the VM as `arch`, after gate-report.sh:
#
#   capture-evidence.sh [--no-walkthrough] [--skip-cold-start] [--skip-steady-state] [--skip-painter-bench]
#
# What needs no walkthrough is captured before it, and stops the run if it
# fails. A failure after it still packs what there is and exits non-zero, so
# the walkthrough isn't lost and the owner can defer the failure (#126 Q5).
set -uo pipefail

OMARCHY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$OMARCHY_DIR")"
# shellcheck source=/dev/null # cleanup_on_exit
source "$REPO_DIR/tools/shell/cleanup.sh" || exit 1
PYTHON="$REPO_DIR/analytics/.venv/bin/python"
PULSE_ENV=/etc/uncharted-xo/pulse.env
if [ -z "${TAIPEI_PULSE_DATA_DIR:-}" ] && [ -r "$PULSE_ENV" ]; then
  # shellcheck source=/dev/null
  . "$PULSE_ENV"
fi
DATA="${TAIPEI_PULSE_DATA_DIR:-$REPO_DIR/data}"
WRITER=http://127.0.0.1:8787
# SSH gives a shell no XDG_RUNTIME_DIR.
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
# The tests put their own in place of these two.
M4_BENCH="${OMARCHY_M4_BENCH:-$OMARCHY_DIR/bin/m4-bench}"
LAST_RUN="${OMARCHY_LAST_RUN:-/var/lib/omarchy-setup/last-run.json}"

STAGE="$HOME/m4-stage"       # what gate-report.sh left
EVIDENCE="$HOME/m4-evidence" # what goes in the tarball
INPUTS="$EVIDENCE/inputs"    # the session windows and probes, for analytics.evidence
TARBALL="$HOME/m4-evidence.tar.gz"
LAST_TARBALL="$HOME/m4-evidence.last.tar.gz"

WALKTHROUGH=yes
PROBES=(cold-start steady-state painter-bench)
SKIPPED=' '
FAILED=''

say() { echo "capture-evidence: $1"; }

fail() {
  say "$1" >&2
  exit 1
}

usage() {
  echo "usage: capture-evidence.sh [--no-walkthrough]$(printf ' [--skip-%s]' "${PROBES[@]}")" >&2
  exit 2
}

# clean_up STATUS: a tarball is there whole or not at all. m4-bench starts the
# Console's HUD again itself.
clean_up() {
  rm -f "${TARBALL:?}.part"
  [ "$1" -lt 129 ] || [ -e "$TARBALL" ] || say "cancelled, so there is no tarball" >&2
}

# copy FILE... TO: cp, or the end of the run.
copy() { cp "$@" || fail "can't copy to ${!#}"; }

# copy_stage: the gate's files (STAGED in gate-report.sh), under the names
# analytics.evidence wants. gate.md comes last, so the gate was done.
copy_stage() {
  local file missing=''
  local -a shots=(screenshots/console-{baseline-tokyo-night,filtered-district,theme-switched}.png
    e2e-district.png e2e-layer-Parking.png)
  for file in gate.md e2e-summary.json scripted-window.json "${shots[@]}"; do
    [ -s "$STAGE/$file" ] || missing+=" $file"
  done
  [ -z "$missing" ] || fail "missing or empty in $STAGE:$missing. Run omarchy/gate-report.sh first."
  copy "$STAGE/gate.md" "$STAGE/e2e-summary.json" "$EVIDENCE/"
  copy "$STAGE/scripted-window.json" "$INPUTS/"
  copy "${shots[@]/#/$STAGE/}" "$EVIDENCE/screenshots/"
}

# writer PATH: the Writer's answer to GET PATH.
writer() {
  curl -fsS --max-time 10 "$WRITER$1" || fail "the Writer didn't answer GET $1 on $WRITER"
}

# capture_expected: what a rebuilt Console should answer, on tokyo-night and
# YouBike / All Taipei. It only reads, so it can't put the Console there.
capture_expected() {
  local kpi theme state shown
  theme="$(writer /theme)" || exit 1
  shown="$(jq -r '.name + if .is_fallback then " (the fallback)" else "" end' <<< "$theme")"
  [ "$shown" = tokyo-night ] ||
    fail "the Writer's theme is ${shown:-unreadable}. Run omarchy-theme-set tokyo-night, then this again."
  kpi="$(writer /kpi)" || exit 1
  shown="$(jq -r '.state | "\(.district // "All Taipei") / \(.layer)"' <<< "$kpi")"
  [ "$shown" = "All Taipei / YouBike" ] ||
    fail "the Console shows ${shown:-no readable state}. Pick All Taipei and YouBike on the HUD, then run this again."
  state="$(cat "$DATA/surface_state.json")" || fail "can't read the Writer's surface_state.json in $DATA"
  jq -en --argjson kpi "$kpi" --argjson state "$state" '$kpi.state == $state' > /dev/null ||
    fail "$DATA/surface_state.json isn't the state GET /kpi answered with; run this again"
  { echo "$theme" > "$EVIDENCE/expected/theme.json" && echo "$kpi" > "$EVIDENCE/expected/kpi.json" &&
    echo "$state" > "$EVIDENCE/expected/surface_state.json"; } || fail "can't write in $EVIDENCE"
}

# rust_version TOOL: the version of the toolchain Exact was built with, which
# rustup picks by folder.
rust_version() {
  local out
  out="$(cd "$HOME/exact" && timeout 60 "$1" --version)" || fail "$1 --version failed in ~/exact"
  cut -d ' ' -f 2 <<< "$out"
}

# capture_baseline: every installed package, and the versions, pins and disk
# that make up the reference baseline.
capture_baseline() {
  local packages kernel rustc cargo python commit exact arch_boxes omarchy lock disk
  packages="$(pacman -Q)" || fail "pacman -Q failed"
  LC_ALL=C sort <<< "$packages" > "$EVIDENCE/packages-pacman.txt" || fail "can't write in $EVIDENCE"
  kernel="$(uname -r)" || fail "uname -r failed"
  rustc="$(rust_version rustc)" || exit 1
  cargo="$(rust_version cargo)" || exit 1
  python="$("$PYTHON" -c '
import json, platform
from importlib.metadata import version
libraries = {name: version(name) for name in ("polars", "marimo", "altair")}
print(json.dumps({"python": platform.python_version()} | libraries))')" || fail "$PYTHON can't name its versions"
  commit="$(git -C "$REPO_DIR" rev-parse HEAD)" || fail "can't read the commit of $REPO_DIR"
  [ "$(jq -r .commit "$EVIDENCE/rebuild.json")" = "$commit" ] ||
    say "WARNING: setup.sh last ran on another commit than $commit" >&2
  grep -qF "Commit \`$commit\`" "$EVIDENCE/gate.md" ||
    say "WARNING: gate-report.sh last ran on another commit than $commit" >&2
  # shellcheck source=/dev/null
  exact="$(. "$REPO_DIR/exact-app/exact.pin" && echo "$EXACT_SHA")" || fail "can't read exact.pin"
  # shellcheck source=/dev/null
  arch_boxes="$(. "$REPO_DIR/infra/gcp/arch-boxes.pin" && echo "$ARCH_BOXES_BUILD $ARCH_BOXES_SHA256")" ||
    fail "can't read arch-boxes.pin"
  omarchy="$(cat "$REPO_DIR/omarchy/vendor/SOURCE")" || fail "can't read omarchy/vendor/SOURCE"
  lock="$(sha256sum < "$REPO_DIR/analytics/uv.lock")" || fail "can't read analytics/uv.lock"
  disk="$(df --output=size,avail -B1M "$HOME" | tail -n 1)" || fail "df failed"
  jq -n --arg packages "$packages" --arg kernel "$kernel" --arg rustc "$rustc" --arg cargo "$cargo" \
    --argjson python "$python" --arg commit "$commit" --arg exact "$exact" --arg arch_boxes "$arch_boxes" \
    --arg omarchy "$omarchy" --arg lock "${lock%% *}" --arg disk "$disk" '
    ($packages | split("\n") | map(split(" ") | {(.[0]): .[1]}) | add) as $installed
    | ($arch_boxes | split(" ")) as [$build, $sha256]
    | ($disk | [scan("[0-9]+") | tonumber]) as [$size, $free]
    | {
        versions: ({kernel: $kernel}
          + (["hyprland", "mesa", "vulkan-swrast", "chromium", "wayvnc", "seatd", "bun", "uv"]
            | map({(.): ($installed[.] // error("pacman has no \(.)"))}) | add)
          + {rustc: $rustc, cargo: $cargo} + $python),
        commit: $commit,
        pins: {exact: $exact, arch_boxes: {build: $build, sha256: $sha256}, omarchy: $omarchy, uv_lock_sha256: $lock},
        disk: {size_mib: $size, free_mib: ($free // error("df gave no sizes"))}
      }' > "$EVIDENCE/baseline.json" || fail "can't make baseline.json"
}

# probe NAME: m4-bench NAME's JSON, for the assembler, unless it is skipped.
probe() {
  local json
  [[ $SKIPPED != *" $1 "* ]] || return 0
  say "measuring $1"
  if ! json="$("$M4_BENCH" "$1")"; then
    FAILED+=" $1"
    # Else the tarball looks the same as with this probe skipped.
    echo "m4-bench $1 failed" > "$INPUTS/$1.failed" || fail "can't write in $INPUTS"
    return 1
  fi
  echo "$json" > "$INPUTS/$1.json" || fail "can't write in $INPUTS"
}

# The same as gate-report.sh's, which says why it cuts %N.
utc_now() {
  local now
  now="$(date -u +%Y-%m-%dT%H:%M:%S.%N)" && echo "${now:0:23}Z"
}

# press_enter PROMPT SECONDS: returns once the owner presses Enter, but not for
# one from before the prompt or less than SECONDS after another.
press_enter() {
  while read -rs -t "$2"; do :; done
  printf '\n%s ' "$1"
  read -r || fail "the walkthrough was cut short; run this again"
}

# walk_through: the owner-operated session, which the owner brackets.
walk_through() {
  local started_at ended_at
  press_enter "Your walkthrough, in noVNC: click Districts and Layers on the HUD and brush the Workbench's map. Press Enter to start it." 0.1
  started_at="$(utc_now)" || fail "date failed"
  # A second, as a double Enter would end it at once.
  press_enter "Started. Press Enter to end it." 1
  ended_at="$(utc_now)" || fail "date failed"
  jq -n --arg started_at "$started_at" --arg ended_at "$ended_at" '{started_at: $started_at, ended_at: $ended_at}' \
    > "$INPUTS/owner-window.json" || fail "can't write in $INPUTS"
  # The last commit's verdict is due 5 s after it (ADR-0006), and the Console
  # has to be idle for steady-state.
  say "waiting 6 s for the last Commit Verdict"
  sleep 6
}

# assemble: analytics.evidence on what is captured so far. It writes the
# manifest last, and none when it can't use a file.
assemble() {
  local input
  local -a inputs=()
  for input in scripted-window owner-window "${PROBES[@]}"; do
    [ ! -e "$INPUTS/$input.json" ] || inputs+=("--$input" "$INPUTS/$input.json")
  done
  "$PYTHON" -m analytics.evidence "$EVIDENCE" "${inputs[@]}"
}

for flag in "$@"; do
  case "$flag" in
    --no-walkthrough) WALKTHROUGH='' ;;
    --skip-cold-start | --skip-steady-state | --skip-painter-bench) SKIPPED+="${flag#--skip-} " ;;
    *) usage ;;
  esac
done
[ -z "$WALKTHROUGH" ] || [ -t 0 ] || fail "the walkthrough needs a terminal; --no-walkthrough goes without"

exec 9> "$XDG_RUNTIME_DIR/capture-evidence.lock" || fail "can't write in $XDG_RUNTIME_DIR"
flock -n 9 || fail "another capture-evidence.sh is running"
cleanup_on_exit clean_up

# An earlier run's evidence never passes for this one's.
# The last tarball may hold a walkthrough, so it is only set aside.
[ ! -e "$TARBALL" ] || mv -f "$TARBALL" "$LAST_TARBALL" || fail "can't move $TARBALL aside"
rm -rf "${EVIDENCE:?}" || fail "can't clear $EVIDENCE"
mkdir -p "$INPUTS" "$EVIDENCE"/{expected,screenshots} || fail "can't write in $HOME"
copy_stage
jq -e 'type == "object"' "$LAST_RUN" > /dev/null ||
  fail "no usable $LAST_RUN. sudo omarchy/setup.sh writes it when it ends."
copy "$LAST_RUN" "$EVIDENCE/rebuild.json"
capture_expected
capture_baseline
copy "$DATA/surface_log.jsonl" "$EVIDENCE/"
# Everything but the windows and probes is here, so a file it can't use shows
# now. Whether the evidence passes is for the end.
problems="$(assemble 2>&1)" || [ -s "$EVIDENCE/manifest.json" ] || fail "analytics.evidence can't use these files:
$problems"
# The last run of it has to write its own.
rm -f "${EVIDENCE:?}/manifest.json" || fail "can't clear $EVIDENCE"
probe cold-start ||
  fail "cold-start failed, as said above. sudo reboot and run this again, or go without it: --skip-cold-start"
[ -z "$WALKTHROUGH" ] || walk_through
probe steady-state
copy "$DATA/surface_log.jsonl" "$EVIDENCE/"
# Last: it stops the Console's HUD while it measures.
probe painter-bench

assemble || FAILED+=" analytics.evidence"
[ -s "$EVIDENCE/manifest.json" ] || fail "nothing packed: analytics.evidence can't use what is in $EVIDENCE"
{ tar -C "$EVIDENCE" -czf "$TARBALL.part" . && sync "$TARBALL.part" && mv "$TARBALL.part" "$TARBALL" &&
  sync "$HOME"; } || fail "can't write $TARBALL"
say "packed $TARBALL"
[ -z "$FAILED" ] || fail "but these failed, as said above:$FAILED"
