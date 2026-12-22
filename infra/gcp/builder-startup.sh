#!/usr/bin/env bash
# builder-startup.sh: the startup script of the throwaway arch-base-xo builder
# that build-image.sh creates (#36, #42). It needs no GCP credentials.
#
# Reads the pin from the builder's metadata, downloads the pinned arch-boxes
# cloud image, checks its signature against the pinned primary key and its
# SHA256, writes it raw onto the blank target disk, checks the disk against the
# image, and reports one line in the xo/result guest attribute:
#   ok <sha256>    the disk holds the verified image
#   pin-gone       the mirror no longer has the pinned build
#   bad-signature  no good signature from the pinned key
#   bad-checksum   the SHA256 differs from the pin
#   bad-disk       the disk differs from the image after writing
#   failed         anything else (see the serial console)
set -euo pipefail

MD="http://metadata.google.internal/computeMetadata/v1"
TARGET="${XO_TARGET_DEVICE:-/dev/disk/by-id/google-target}"
# Not /tmp: Debian 13 mounts it as a small tmpfs, too small on e2-small.
WORK="$(mktemp -d -p "${XO_WORK_PARENT:-/var/tmp}")"

metadata() { curl -fsS --max-time 10 -H 'Metadata-Flavor: Google' "$MD/instance/attributes/$1"; }

reported=no
report() {
  echo "arch-base-xo builder: $1"
  curl -fsS --max-time 10 -X PUT --data "$1" -H 'Metadata-Flavor: Google' \
    "$MD/instance/guest-attributes/xo/result"
  reported=yes
}

# on_exit reports failed for any error not already reported, so build-image.sh
# stops waiting at once instead of timing out.
on_exit() {
  local status=$?
  rm -rf "$WORK"
  if (( status != 0 )) && [[ "$reported" == no ]]; then
    report failed || true
  fi
}
trap on_exit EXIT

# Debian's cloud image may lack these; the builder reaches Debian's mirrors
# through its ephemeral external IP.
missing=()
command -v qemu-img >/dev/null || missing+=(qemu-utils)
command -v gpg >/dev/null || missing+=(gnupg)
if (( ${#missing[@]} )); then
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${missing[@]}"
fi

mirror=$(metadata arch-boxes-mirror)
build=$(metadata arch-boxes-build)
sha256=$(metadata arch-boxes-sha256)
fingerprint=$(metadata arch-boxes-fingerprint)
name="Arch-Linux-x86_64-cloudimg-$build.qcow2"

# At most 20 minutes for the image (its signature is tiny), to leave time to
# report within the builder's 30-minute run.
for file in "$name" "$name.sig"; do
  code=$(curl -sS -L --connect-timeout 30 --max-time 1200 -o "$WORK/$file" -w '%{http_code}' "$mirror/v$build/$file")
  if [[ "$code" == 404 ]]; then
    report pin-gone
    exit 1
  fi
  if [[ "$code" != 200 ]]; then
    echo "arch-base-xo builder: HTTP $code for $mirror/v$build/$file" >&2
    exit 1
  fi
done

# gpg --verify accepts a good signature from any key in the keyring, so the
# primary key fingerprint on its VALIDSIG line must also equal the pin.
export GNUPGHOME="$WORK/gnupg"
mkdir -m 700 "$GNUPGHOME"
metadata arch-boxes-keyring | gpg -q --batch --import
signer=$(gpg --batch --status-fd 1 --verify "$WORK/$name.sig" "$WORK/$name" 2>/dev/null \
  | awk '$2 == "VALIDSIG" {print $NF}' || true)
if [[ "${signer^^}" != "${fingerprint^^}" ]]; then
  report bad-signature
  exit 1
fi

actual=$(sha256sum "$WORK/$name" | cut -d' ' -f1)
if [[ "$actual" != "$sha256" ]]; then
  report bad-checksum
  exit 1
fi

# A new disk reads as zeros, so --target-is-zero skips writing the image's
# zero areas. The compare covers only the image's virtual size, not the whole
# 10 GB disk; a disk that wasn't blank fails it in the skipped zero areas.
qemu-img convert -n --target-is-zero -f qcow2 -O raw "$WORK/$name" "$TARGET"
sync
size=$(qemu-img info -f qcow2 "$WORK/$name" | sed -n 's/^virtual size: .*(\([0-9]*\) bytes)$/\1/p')
driver="file"
[[ -b "$TARGET" ]] && driver="host_device"
if ! qemu-img compare -q -f qcow2 "$WORK/$name" \
  "json:{\"driver\":\"raw\",\"size\":$size,\"file\":{\"driver\":\"$driver\",\"filename\":\"$TARGET\"}}"; then
  report bad-disk
  exit 1
fi
report "ok $sha256"
