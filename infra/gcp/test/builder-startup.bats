#!/usr/bin/env bats
# builder-startup.sh: on the builder, checks the pinned arch-boxes image and
# writes it raw onto the target disk (#36, #42). Runs here with real gpg,
# sha256sum and qemu-img; only curl (the mirror and the metadata server) is
# faked. The image is a tiny qcow2 signed by a throwaway key made per file.

bats_require_minimum_version 1.5.0
load curl-helpers

MD=http://metadata.google.internal/computeMetadata/v1
MIRROR=https://mirror.test/images
BUILD=20990101.1
NAME="Arch-Linux-x86_64-cloudimg-$BUILD.qcow2"
RESULT_URL="$MD/instance/guest-attributes/xo/result"

# Makes, once per file: a 2 MiB raw image (1 MiB random, 1 MiB zeros) and its qcow2, an
# arch-boxes-like key (certify-only primary, signing subkey) and an impostor
# key, and signatures of the qcow2 by each.
setup_file() {
  FIXTURE="$(mktemp -d)"
  export FIXTURE
  { head -c 1048576 /dev/urandom; head -c 1048576 /dev/zero; } > "$FIXTURE/image.raw"
  qemu-img convert -q -f raw -O qcow2 "$FIXTURE/image.raw" "$FIXTURE/image.qcow2"
  export GNUPGHOME="$FIXTURE/gnupg"
  mkdir -m 700 "$GNUPGHOME"
  gpg -q --batch --passphrase '' --quick-gen-key 'arch-boxes test <boxes@test>' ed25519 cert never
  PRIMARY_FPR="$(gpg --batch --with-colons --list-keys boxes@test | awk -F: '/^fpr/ {print $10; exit}')"
  export PRIMARY_FPR
  gpg -q --batch --passphrase '' --quick-add-key "$PRIMARY_FPR" ed25519 sign never
  gpg -q --batch --armor --export boxes@test > "$FIXTURE/keyring.asc"
  gpg -q --batch --detach-sign -u "boxes@test" -o "$FIXTURE/image.qcow2.sig" "$FIXTURE/image.qcow2"
  gpg -q --batch --detach-sign -u "boxes@test" -o "$FIXTURE/other-file.sig" "$FIXTURE/image.raw"
  gpg -q --batch --passphrase '' --quick-gen-key 'impostor <impostor@test>' ed25519 sign never
  gpg -q --batch --detach-sign -u "impostor@test" -o "$FIXTURE/impostor.sig" "$FIXTURE/image.qcow2"
  gpg -q --batch --armor --export boxes@test impostor@test > "$FIXTURE/both-keys.asc"
  SHA256="$(sha256sum "$FIXTURE/image.qcow2" | cut -d' ' -f1)"
  export SHA256
}

teardown_file() { rm -rf "$FIXTURE"; }

setup() {
  setup_fake_curl
  unset GNUPGHOME
  TARGET="$(mktemp)"
  truncate -s 4M "$TARGET"
  given_metadata arch-boxes-mirror "$MIRROR"
  given_metadata arch-boxes-build "$BUILD"
  given_metadata arch-boxes-sha256 "$SHA256"
  given_metadata arch-boxes-fingerprint "$PRIMARY_FPR"
  serve "$MD/instance/attributes/arch-boxes-keyring" "$FIXTURE/keyring.asc"
}

teardown() {
  rm -f "$TARGET"
  teardown_fake_curl
}

# The builder's metadata attribute $1 has value $2.
given_metadata() {
  local f
  f="$(mktemp)"
  printf '%s' "$2" > "$f"
  serve "$MD/instance/attributes/$1" "$f"
  rm -f "$f"
}

# The mirror serves the pinned image with signature file $1.
given_mirror_has() {
  serve "$MIRROR/v$BUILD/$NAME" "$FIXTURE/image.qcow2"
  serve "$MIRROR/v$BUILD/$NAME.sig" "$1"
}

run_builder() {
  XO_WORK_PARENT="$BATS_TEST_TMPDIR" XO_TARGET_DEVICE="$TARGET" run --separate-stderr "$GCP_DIR/builder-startup.sh"
}

# The target disk starts with exactly the raw image.
target_holds_image() {
  cmp -n 2097152 "$TARGET" "$FIXTURE/image.raw"
}

target_is_blank() {
  cmp -s "$TARGET" <(head -c 4194304 /dev/zero)
}

@test "a good signature and SHA256 write the raw image to the target disk and report ok" {
  given_mirror_has "$FIXTURE/image.qcow2.sig"

  run_builder

  [ "$status" -eq 0 ]
  target_holds_image
  [ "$(put_body "$RESULT_URL")" = "ok $SHA256" ]
}

@test "a SHA256 that differs from the pin reports bad-checksum and leaves the disk blank" {
  given_mirror_has "$FIXTURE/image.qcow2.sig"
  given_metadata arch-boxes-sha256 0000000000000000000000000000000000000000000000000000000000000000

  run_builder

  [ "$(put_body "$RESULT_URL")" = bad-checksum ]
  target_is_blank
}

@test "a signature from a key other than the pinned one reports bad-signature, even if that key is in the keyring" {
  given_mirror_has "$FIXTURE/impostor.sig"
  serve "$MD/instance/attributes/arch-boxes-keyring" "$FIXTURE/both-keys.asc"

  run_builder

  [ "$(put_body "$RESULT_URL")" = bad-signature ]
  target_is_blank
}

@test "a signature by the pinned key over other bytes reports bad-signature" {
  given_mirror_has "$FIXTURE/other-file.sig"

  run_builder

  [ "$(put_body "$RESULT_URL")" = bad-signature ]
  target_is_blank
}

@test "when the mirror no longer has the pinned build, reports pin-gone" {
  run_builder

  [ "$(put_body "$RESULT_URL")" = pin-gone ]
  target_is_blank
}

@test "any other failure reports failed, so build-image.sh stops waiting" {
  given_mirror_has "$FIXTURE/image.qcow2.sig"

  XO_WORK_PARENT="$BATS_TEST_TMPDIR" XO_TARGET_DEVICE=/nonexistent/target run --separate-stderr "$GCP_DIR/builder-startup.sh"

  [ "$status" -ne 0 ]
  [ "$(put_body "$RESULT_URL")" = failed ]
}

@test "a target disk that was not blank reports bad-disk" {
  given_mirror_has "$FIXTURE/image.qcow2.sig"
  head -c 4194304 /dev/urandom > "$TARGET"

  run_builder

  [ "$(put_body "$RESULT_URL")" = bad-disk ]
}
