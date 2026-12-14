#!/usr/bin/env bash
# DRAFT for "Confirm the spike on the VM with one scripted command" (#78).
# Repeats the #77 sandbox spike on the VM and prints PASS/FAIL lines.
# Not run on the VM yet: #78 turns this into the owner's one command.
#
# Prompt: the VM, as arch, over SSH (from Cloud Shell: up.sh's ssh line).
# Needs: this branch's docs/research/exact-spike/ in ~/uncharted-xo, the
# Writer and hyprland-headless units active, and network to github.com,
# static.rust-lang.org, crates.io and the npm registry.
#
# Disk: setup ~5.7 GB plus the spike app's own target/ ~9 GB (sandbox
# numbers). Building a sample (canvas-gallery) too adds ~12.6 GB, which does
# not fit in ~25 GB free; set WITH_SAMPLE=1 only after the disk grows.
set -uo pipefail

PIN=e525fdb8735f6fc44e4e97eb7c538ee1a2301853
SPIKE=~/uncharted-xo/docs/research/exact-spike
EXACT=~/exact
APP=~/hudspike
LOG=~/exact-spike.log
XDG_RUNTIME_DIR=/run/user/$(id -u)
export XDG_RUNTIME_DIR VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json
export CHROME=/usr/bin/chromium   # skips Playwright's Chromium download (setup step 10)

results=()
pass() { results+=("PASS  $*"); echo "PASS  $*"; }
fail() { results+=("FAIL  $*"); echo "FAIL  $*"; }
check() { local what=$1; shift; if "$@" >>"$LOG" 2>&1; then pass "$what"; else fail "$what (see $LOG)"; fi; }
secs() { local s=$SECONDS; "$@"; local rc=$?; echo "$(( SECONDS - s ))s"; return $rc; }
free_gb() { df -BG --output=avail / | tail -1 | tr -dc 0-9; }

: >"$LOG"
echo "free before: $(free_gb) GB"
before=$(free_gb)

# 1. Packages Exact's Linux build adds on top of omarchy/setup.sh
check "pacman base-devel clang lld" sudo pacman -S --needed --noconfirm base-devel clang lld git

# 2. Exact at the pin
if [ ! -d "$EXACT/.git" ]; then
  git init -q "$EXACT" && git -C "$EXACT" remote add origin https://github.com/expo/exact.git
fi
check "clone expo/exact@${PIN:0:9}" bash -c "git -C $EXACT fetch -q --depth 1 origin $PIN && git -C $EXACT checkout -q FETCH_HEAD"

# 3. setup, then the Linux readiness table
t=$(secs bash -c "cd $EXACT && bun scripts/exact.mjs setup >>$LOG 2>&1"); rc=$?
[ $rc -eq 0 ] && pass "exact setup ($t)" || fail "exact setup ($t, see $LOG)"
check "setup --check --platform linux" bash -c "cd $EXACT && bun scripts/exact.mjs setup --check --platform linux"

# 4. The declared-source spike app (no app.ts; an empty Rust data crate)
if [ ! -d "$APP" ]; then
  (cd "$EXACT" && bun scripts/exact.mjs new "$APP" --name "HUD Spike" --bundle-id tw.uncharted.hudspike --with linux) >>"$LOG" 2>&1
fi
rm -f "$APP/app.ts"
cp -r "$SPIKE/hudspike/." "$APP/"
t=$(secs bash -c "cd $APP && bun exact.mjs linux >>$LOG 2>&1"); rc=$?
[ $rc -eq 0 ] && pass "build spike app, development ($t)" || fail "build spike app ($t, see $LOG)"
bin="$APP/target/host-dev/hudspike-linux"
hermes=$(strings "$bin" 2>/dev/null | grep -ci hermes)
[ "$hermes" = 0 ] && pass "no Hermes linked" || fail "Hermes strings in the binary: $hermes"
check "test linux: /kpi, /theme, POST /filter, 400, timer (against the Writer)" bash -c "cd $APP && bun exact.mjs test linux"

# 5. Headless painters (the agent defaults to tiny-skia; EXACT_SMOKE prints the painter line)
for p in cpu gpu; do
  line=$(cd "$APP" && EXACT_PAINTER=$p EXACT_SMOKE=1 timeout 300 "$bin" 2>&1 | grep '^painter:')
  [ -n "$line" ] && pass "headless $p: $line" || fail "headless $p: no painter line"
done

# 6. Mesa's device-select layer under Wayland (segfaulted in the sandbox guest)
if WAYLAND_DISPLAY=wayland-1 vulkaninfo --summary >/dev/null 2>&1; then
  pass "vulkaninfo under WAYLAND_DISPLAY (device-select layer did not crash)"
else
  echo "INFO  vulkaninfo under WAYLAND_DISPLAY crashed; retrying with NODEVICE_SELECT=1"
  WAYLAND_DISPLAY=wayland-1 NODEVICE_SELECT=1 vulkaninfo --summary >/dev/null 2>&1 \
    && pass "vulkaninfo with NODEVICE_SELECT=1" || fail "vulkaninfo even with NODEVICE_SELECT=1"
fi

# 7. Production build in a Hyprland window, both painters, floating + resize burst
t=$(secs bash -c "cd $APP && EXACT_UPDATE_TRUST=production bun exact.mjs linux >>$LOG 2>&1"); rc=$?
[ $rc -eq 0 ] && pass "build spike app, production ($t)" || fail "production build ($t)"
for p in cpu gpu; do
  out=$(NODEVICE_SELECT=1 bash "$SPIKE/window-check.sh" "$p" "$bin" "$APP" hud 2>&1)
  echo "$out" >>"$LOG"
  if echo "$out" | grep -q 'alive_after_resizes=yes' && ! echo "$out" | grep -q 'dispatch failed'; then
    pass "window $p: tiled, floated, 20 resizes, re-tiled; $(echo "$out" | grep -E 'window_ms|avg_cpu' | tr '\n' ' ')"
  else
    fail "window $p (see $LOG)"
  fi
done
# The window run's screenshots are in ~/spike/out/ on the VM. The owner watches it live in noVNC.

if [ "${WITH_SAMPLE:-}" = 1 ]; then
  t=$(secs bash -c "cd $EXACT && bun scripts/build-linux.mjs canvas-gallery >>$LOG 2>&1"); rc=$?
  [ $rc -eq 0 ] && pass "build canvas-gallery: Canvas 2D + Hermes ($t)" || fail "canvas-gallery ($t)"
fi

after=$(free_gb)
echo
echo "== exact spike on the VM at ${PIN:0:9}"
printf '%s\n' "${results[@]}"
echo "free disk: ${before} GB before, ${after} GB after ($(du -sh ~/.rustup ~/.cargo ~/.cache/exact $EXACT $APP/target 2>/dev/null | awk '{print $2"="$1}' | tr '\n' ' '))"
printf '%s\n' "${results[@]}" | grep -q '^FAIL' && { echo "Spike: FAIL"; exit 1; }
echo "Spike: PASS"
