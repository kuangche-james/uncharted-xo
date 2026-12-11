#!/usr/bin/env bash
# check-pin.sh: checks that the arch-boxes build pinned in arch-boxes.pin is
# still on the mirror (#36, #42). It never fails: it prints GitHub Actions
# ::warning:: lines, so the weekly Infra CI run shows them without going red.
set -euo pipefail

GCP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null # arch-boxes.pin: four ARCH_BOXES_* variables
source "$GCP_DIR/arch-boxes.pin"

url="$ARCH_BOXES_MIRROR/v$ARCH_BOXES_BUILD/Arch-Linux-x86_64-cloudimg-$ARCH_BOXES_BUILD.qcow2"

warn() { printf '::warning title=arch-boxes pin::%s\n' "$1"; }

for u in "$url" "$url.sig"; do
  code=$(curl -sS -I -L --max-time 60 -o /dev/null -w '%{http_code}' "$u" || true)
  if [[ "$code" == 404 ]]; then
    warn "arch-boxes build $ARCH_BOXES_BUILD is no longer on the mirror ($u). build-image.sh will fail until you bump ARCH_BOXES_BUILD and ARCH_BOXES_SHA256 in infra/gcp/arch-boxes.pin."
    exit 0
  fi
  if [[ "$code" != 200 ]]; then
    warn "could not reach $u (HTTP ${code:-none}), so the pin was not checked this time."
    exit 0
  fi
done
echo "arch-boxes build $ARCH_BOXES_BUILD is on the mirror."

# Arch deletes builds after about 90 days; warn two weeks ahead.
build_day="${ARCH_BOXES_BUILD:0:4}-${ARCH_BOXES_BUILD:4:2}-${ARCH_BOXES_BUILD:6:2}"
today="${CHECK_PIN_TODAY:-$(date -u +%F)}"
# GNU date (Linux, CI, Git Bash), else BSD date (macOS).
to_epoch() { date -u -d "$1" +%s 2>/dev/null || date -u -j -f '%Y-%m-%d' "$1" +%s; }
age=$(( ($(to_epoch "$today") - $(to_epoch "$build_day")) / 86400 ))
if (( age > 75 )); then
  warn "arch-boxes build $ARCH_BOXES_BUILD is $age days old; Arch deletes builds after about 90 days. Soon, bump ARCH_BOXES_BUILD and ARCH_BOXES_SHA256 in infra/gcp/arch-boxes.pin."
fi
