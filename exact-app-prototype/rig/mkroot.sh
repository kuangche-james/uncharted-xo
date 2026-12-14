#!/bin/bash
# Throwaway: Arch root for the #80 HUD prototype (Exact at the pin + sway headless for window screenshots).
set -euxo pipefail
R=/opt/arch/root.x86_64
cd /opt/archdl
[ -f archlinux-bootstrap-x86_64.tar.zst ] || curl -sSfO https://geo.mirror.pkgbuild.com/iso/latest/archlinux-bootstrap-x86_64.tar.zst
grep ' archlinux-bootstrap-x86_64.tar.zst$' sha256sums.txt | sha256sum -c -
mkdir -p /opt/arch
[ -d $R ] || tar -C /opt/arch -xf archlinux-bootstrap-x86_64.tar.zst --numeric-owner
mount --bind $R $R 2>/dev/null || true
for d in proc sys dev dev/pts; do mountpoint -q $R/$d || mount --rbind /$d $R/$d; done
cp /root/.ccr/ca-bundle.crt $R/etc/ca-certificates/trust-source/anchors/ccr.crt
cp /etc/resolv.conf $R/etc/resolv.conf
echo 'Server = https://geo.mirror.pkgbuild.com/$repo/os/$arch' > $R/etc/pacman.d/mirrorlist
sed -i 's/^DownloadUser/#DownloadUser/; s/^#*CheckSpace/#CheckSpace/' $R/etc/pacman.conf
ch() { chroot $R env HTTPS_PROXY=$HTTPS_PROXY https_proxy=$HTTPS_PROXY NO_PROXY=$NO_PROXY no_proxy=$NO_PROXY "$@"; }
ch update-ca-trust
ch pacman-key --init
ch pacman-key --populate archlinux
ch pacman -Syu --noconfirm --needed base-devel clang lld git bun rustup chromium which time sudo \
  sway grim jq python uv ttf-dejavu noto-fonts noto-fonts-cjk mesa vulkan-swrast seatd
id -u arch &>/dev/null || ch useradd -m arch
echo DONE
