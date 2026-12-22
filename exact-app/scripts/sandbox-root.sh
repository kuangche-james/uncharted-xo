#!/usr/bin/env bash
# Makes an Arch Linux root for running check.sh inside an agent's sandbox, which
# is not Arch and has no Docker (#87, Q2 on #83). Run it as root on the sandbox
# host. With no arguments it makes the root and mounts this repository at /src
# inside it; with arguments it then runs them there, as root, from /src:
#
#   sudo exact-app/scripts/sandbox-root.sh exact-app/scripts/check.sh
#
# It makes the root once and reuses it, mounts and all (Exact's checkout and
# toolchains stay inside it between runs). The root holds bind mounts of /dev
# and of this repo, so never delete it while mounted: run
# `sandbox-root.sh --unmount` first. Settings, all optional:
#   ARCH_ROOT   where the root goes (default /opt/arch-exact/root.x86_64)
#   ARCH_MIRROR the Arch mirror (default https://geo.mirror.pkgbuild.com)
#   SANDBOX_CA  a CA bundle the root must trust, for a sandbox whose proxy
#               re-signs TLS (default ~/.ccr/ca-bundle.crt when it exists)
# HTTPS_PROXY/https_proxy and NO_PROXY/no_proxy are passed through, and tools
# that bring their own CA list (uv, Bun) are pointed at the root's system one.
#
# The bootstrap tarball is checked against the mirror's sha256sums.txt, fetched
# over HTTPS from the same mirror; pacman then checks every package it installs
# against the Arch keyring that the tarball carries. Use it only for throwaway
# sandboxes, not to make a machine anyone keeps.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ARCH_ROOT="${ARCH_ROOT:-/opt/arch-exact/root.x86_64}"
ARCH_MIRROR="${ARCH_MIRROR:-https://geo.mirror.pkgbuild.com}"
# Under sudo, HOME is usually root's: look in the calling user's home first.
caller_home="$HOME"
if [[ -n ${SUDO_USER:-} ]]; then
  caller_home="$(getent passwd "$SUDO_USER" | cut -d: -f6)"
fi
if [[ -z ${SANDBOX_CA:-} && -f "$caller_home/.ccr/ca-bundle.crt" ]]; then
  SANDBOX_CA="$caller_home/.ccr/ca-bundle.crt"
fi
TARBALL=archlinux-bootstrap-x86_64.tar.zst

die() { printf 'sandbox-root: %s\n' "$*" >&2; exit 1; }

[[ $(id -u) -eq 0 ]] || die "run it as root (it uses chroot and mount)"

if [[ ${1:-} == --unmount ]]; then
  # Lazy: a busy /dev inside is detached now and let go once nothing uses it.
  if mountpoint -q "$ARCH_ROOT"; then umount -R --lazy "$ARCH_ROOT"; fi
  # Read findmnt first: piped into grep -q, its SIGPIPE under pipefail would
  # turn a match into a pass, and a failed findmnt must not read as "nothing".
  mounts="$(findmnt -rn -o TARGET)" || die "findmnt failed; cannot tell whether $ARCH_ROOT is unmounted"
  if grep -q "^$ARCH_ROOT" <<< "$mounts"; then
    die "something under $ARCH_ROOT is still mounted (findmnt); do not delete it"
  fi
  printf 'sandbox-root: %s unmounted; it is now safe to delete\n' "$ARCH_ROOT"
  exit 0
fi
command -v zstd >/dev/null || die "needs zstd on the host to unpack the Arch tarball"

if [[ ! -x "$ARCH_ROOT/usr/bin/pacman" ]]; then
  download="$(dirname "$ARCH_ROOT")/download"
  mkdir -p "$download"
  # --max-time bounds each of the up to four tries.
  curl -fsSL --retry 3 --max-time 60 -o "$download/sha256sums.txt" "$ARCH_MIRROR/iso/latest/sha256sums.txt"
  curl -fSL --retry 3 --max-time 900 -o "$download/$TARBALL" "$ARCH_MIRROR/iso/latest/$TARBALL"
  (cd "$download" && grep " $TARBALL\$" sha256sums.txt | sha256sum -c -) \
    || die "$TARBALL does not match the mirror's sha256sums.txt"
  # The tarball's top directory is root.x86_64; unpack it beside ARCH_ROOT and
  # move it into place, so ARCH_ROOT can have any name.
  staging="$(mktemp -d "$(dirname "$ARCH_ROOT")/unpack.XXXXXX")"
  trap 'rm -rf -- "$staging"' EXIT
  tar -C "$staging" --zstd -xf "$download/$TARBALL" --numeric-owner
  [[ -x "$staging/root.x86_64/usr/bin/pacman" ]] || die "the tarball has no root.x86_64 with pacman"
  rmdir "$ARCH_ROOT" 2>/dev/null || true
  [[ ! -e $ARCH_ROOT ]] || die "$ARCH_ROOT exists and is not an Arch root; move it away first"
  mv "$staging/root.x86_64" "$ARCH_ROOT"
  rm -rf "$staging"
  trap - EXIT
fi

# pacman needs / to be a mount point; the rest is what a booted Arch has.
# rslave: an unmount inside the root never reaches the host's own mounts.
mountpoint -q "$ARCH_ROOT" || mount --bind "$ARCH_ROOT" "$ARCH_ROOT"
for d in proc sys dev; do
  mountpoint -q "$ARCH_ROOT/$d" || mount --rbind --make-rslave "/$d" "$ARCH_ROOT/$d"
done
mkdir -p "$ARCH_ROOT/src"
# Mount this checkout at /src every time, in case the last run came from another.
if mountpoint -q "$ARCH_ROOT/src"; then umount "$ARCH_ROOT/src"; fi
mount --bind "$REPO" "$ARCH_ROOT/src"
cp /etc/resolv.conf "$ARCH_ROOT/etc/resolv.conf"

in_root() {
  chroot "$ARCH_ROOT" /usr/bin/env -i \
    HOME=/root PATH=/root/.cargo/bin:/usr/local/sbin:/usr/local/bin:/usr/bin \
    TERM="${TERM:-dumb}" LANG=C.UTF-8 \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    NODE_EXTRA_CA_CERTS=/etc/ssl/certs/ca-certificates.crt \
    HTTPS_PROXY="${HTTPS_PROXY:-}" https_proxy="${https_proxy:-}" \
    NO_PROXY="${NO_PROXY:-}" no_proxy="${no_proxy:-}" \
    "$@"
}

# The sandbox's CA, on every run, so a new or rotated one reaches the root.
# update-ca-trust runs every time too (about a second): a run stopped between
# the copy and the update would otherwise leave the old bundle in place.
if [[ -n ${SANDBOX_CA:-} ]]; then
  cp "$SANDBOX_CA" "$ARCH_ROOT/etc/ca-certificates/trust-source/anchors/sandbox-ca.crt"
  in_root update-ca-trust
fi

if [[ ! -f "$ARCH_ROOT/etc/arch-exact-root" ]]; then
  # shellcheck disable=SC2016 # $repo and $arch are pacman's own variables
  printf 'Server = %s/$repo/os/$arch\n' "$ARCH_MIRROR" > "$ARCH_ROOT/etc/pacman.d/mirrorlist"
  # A chroot has no Landlock sandbox for pacman's download user, and the bind
  # mount confuses its free-space check.
  sed -i 's/^DownloadUser/#DownloadUser/; s/^#*CheckSpace/#CheckSpace/' "$ARCH_ROOT/etc/pacman.conf"
  in_root pacman-key --init
  in_root pacman-key --populate archlinux
  in_root pacman -Syu --noconfirm
  touch "$ARCH_ROOT/etc/arch-exact-root"
fi

if [[ $# -eq 0 ]]; then
  printf 'sandbox-root: Arch root ready at %s, this repo at /src inside it\n' "$ARCH_ROOT"
  exit 0
fi
in_root /bin/sh -c 'cd /src && exec "$@"' sh "$@"
