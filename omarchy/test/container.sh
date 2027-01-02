#!/usr/bin/env bash
# Runs omarchy/setup.sh for real in an Arch container, in container mode (#46).
# CI's `omarchy` workflow runs it as:
#
#   docker run --rm -v "$PWD:/src:ro" archlinux:latest bash /src/omarchy/test/container.sh
#
# It fails if a package is missing from Arch's official repos (or only in the
# AUR), if either run fails or leaves no last-run.json (#138), if the second
# run changes anything else (a package version Arch published in between passes,
# #191), if a unit (exact-app.service too, #90) fails `systemd-analyze verify`,
# if the Lavapipe manifest is missing, if Hyprland rejects our config, if sshd
# does not pick up the ClientAlive drop-in, if the theme-set hook (#133) is not
# installed for arch, or if arch is not in the seat and video groups (#65).
# Needs the network (Arch mirrors, and PyPI and GitHub for `uv sync`).
set -euo pipefail

SRC="${1:-/src}"
CHECKOUT=/home/arch/uncharted-xo
LOG=/var/log/omarchy-setup.log

step() { printf '\n== %s\n' "$*"; }
fail() { echo "FAIL: $*" >&2; exit 1; }

step "Every package is in Arch's official repos"
pacman -Sy --noconfirm >/dev/null
missing=()
while IFS= read -r pkg; do
  pacman -Si "$pkg" >/dev/null 2>&1 || missing+=("$pkg")
done < <(grep -vE '^[[:space:]]*(#|$)' "$SRC/omarchy/packages")
[ "${#missing[@]}" -eq 0 ] \
  || fail "not in Arch's official repos (missing, or AUR-only): ${missing[*]}"

step "An arch user with the checkout, as cloud-init leaves it"
# git for setup.sh's commit line; openssh, which arch-base-xo already has, to
# check the sshd drop-in; diffutils for the no-change check below.
pacman -S --needed --noconfirm git openssh diffutils >/dev/null
id arch >/dev/null 2>&1 || useradd -m arch
rm -rf "$CHECKOUT"
cp -a "$SRC" "$CHECKOUT"
chown -R arch:arch "$CHECKOUT"

# run_setup N: runs setup.sh in container mode with no terminal, as cloud-init
# does, and checks it ends READY.
run_setup() {
  step "setup.sh, run $1"
  OMARCHY_CONTAINER=1 bash "$CHECKOUT/omarchy/setup.sh" < /dev/null \
    || fail "run $1 failed: $(tail -n1 "$LOG")"
  grep -qx "OMARCHY-LITE READY $(git -c safe.directory="$CHECKOUT" -C "$CHECKOUT" rev-parse HEAD)" <<< "$(tail -n1 "$LOG")" \
    || fail "run $1 did not end READY: $(tail -n1 "$LOG")"
}

# snapshot DIR: what setup.sh owns, with sizes, modes, times and content hashes,
# in DIR/state, and the installed packages in DIR/packages. Without
# last-run.json, which each run replaces, and so without its folder's own time.
snapshot() {
  local paths=(/etc/uncharted-xo /etc/profile.d/uncharted-xo.sh /etc/ssh/sshd_config.d
    /etc/modules-load.d/vkms.conf /etc/systemd/system /usr/local/bin /home/arch/.config /home/arch/.local/state/omarchy
    /var/lib/omarchy-setup "$CHECKOUT/analytics/.venv")
  mkdir "$1"
  {
    find "${paths[@]}" ! -name last-run.json ! -path /var/lib/omarchy-setup -printf '%p %y %s %m %T@ %l\n' | sort
    find "${paths[@]}" -type f ! -name last-run.json -print0 | sort -z | xargs -0 -r md5sum
    id -nG arch
  } > "$1/state"
  pacman -Q > "$1/packages"
}

# check_record MODE: arch can read the record the last run left (#138).
check_record() {
  runuser -u arch -- cat /var/lib/omarchy-setup/last-run.json | tee /dev/stderr |
    jq -e --arg mode "$1" '.mode == $mode and .result == "READY" and .steps.packages > 0' ||
    fail "last-run.json is not a READY $1"
}

run_setup 1
check_record first_boot
SNAPSHOTS="$(mktemp -d)"
snapshot "$SNAPSHOTS/before"
run_setup 2
check_record rerun
snapshot "$SNAPSHOTS/after"
"$SRC/omarchy/test/rerun-changes.sh" "$SNAPSHOTS/before" "$SNAPSHOTS/after" ||
  fail "the second run changed the files or packages above"

# as_arch CMD...: runs CMD as arch with a runtime folder, which the user units'
# checks and Hyprland need and a container's arch has no login to make.
RUNTIME_DIR=/tmp/arch-runtime
install -d -o arch -g arch -m 700 "$RUNTIME_DIR"
as_arch() { runuser -u arch -- env XDG_RUNTIME_DIR="$RUNTIME_DIR" "$@"; }

step "systemd-analyze verify"
systemd-analyze verify /etc/systemd/system/omarchy-idle.service /etc/systemd/system/omarchy-idle.timer \
  || fail "the idle poweroff units"
# Container mode builds no exact-app (#90), and verify refuses a unit whose
# ExecStart is missing, so a stand-in takes the copied binary's place for this
# check only (after the second run's no-change check above).
exact_bin=/home/arch/.local/lib/exact-app/exact-app
if [ ! -e "$exact_bin" ]; then
  as_arch mkdir -p "$(dirname "$exact_bin")"
  install -o arch -g arch -m 755 /usr/bin/true "$exact_bin"
fi
for unit in /home/arch/.config/systemd/user/*.service; do
  as_arch systemd-analyze verify --user "$unit" || fail "$unit"
done

step "The Lavapipe manifest Hyprland's unit names exists"
icd="$(sed -n 's/^Environment=VK_ICD_FILENAMES=//p' /home/arch/.config/systemd/user/hyprland-headless.service)"
[ -f "$icd" ] || fail "VK_ICD_FILENAMES names $icd, which vulkan-swrast does not install"

step "Hyprland accepts our config"
if ! verified="$(as_arch Hyprland --verify-config -c /home/arch/.config/hypr/hyprland.lua)" \
  || [ "$(tail -n1 <<< "$verified")" != 'config ok' ]; then
  fail "Hyprland rejected hyprland.lua: $(tail -n1 <<< "$verified") (run Hyprland --verify-config)"
fi

step "sshd picks up the ClientAlive drop-in"
ssh-keygen -A >/dev/null
effective="$(sshd -T)"
grep -qix 'clientaliveinterval 60' <<< "$effective" || fail "ClientAliveInterval is not 60"
grep -qix 'clientalivecountmax 3' <<< "$effective" || fail "ClientAliveCountMax is not 3"

step "Hyprland's display: seatd's unit, and arch in the seat and video groups (#65)"
[ -f /usr/lib/systemd/system/seatd.service ] || fail "seatd does not install seatd.service"
for group in seat video; do
  grep -qx "$group" <<< "$(id -nG arch | tr ' ' '\n')" || fail "arch is not in the $group group"
done

step "The theme-set hook is installed for arch (#133)"
hook=/home/arch/.config/omarchy/hooks/theme-set
[ "$(stat -c '%a %U:%G' "$hook")" = '755 arch:arch' ] || fail "$hook is not there with mode 755, owned by arch:arch"

step "The first theme is set"
[ "$(cat /home/arch/.local/state/omarchy/current/theme.name)" = tokyo-night ] \
  || fail "theme.name is not tokyo-night"

echo
echo "Container check passed."
