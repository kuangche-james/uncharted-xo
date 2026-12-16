#!/usr/bin/env bash
# SPIKE (#119), throwaway: how the QEMU guest for the M4 spike was made, in the order it
# was run on 2026-12-16 (Ubuntu 24.04 sandbox, 4 vCPU, 15 GB, no KVM). Run as root from
# the repo root. Not idempotent and not for main; kept so the VM check (#120) and a later
# rig can repeat it. Paths are the sandbox's.
set -euo pipefail
M4=docs/research/m4-spike

# 0. Host tools.
apt-get install -y qemu-system-x86 qemu-utils zstd openssh-client

# 1. A: the build root (exact-app/scripts/sandbox-root.sh), then check.sh (Exact at the
#    pin, lean setup, dev build, smoke test against the Writer on fixtures), then the
#    production build for the guest. The dev build is rebuilt last: the agent drive
#    needs it, and a production build ignores EXACT_AGENT.
exact-app/scripts/sandbox-root.sh exact-app/scripts/check.sh
exact-app/scripts/sandbox-root.sh /bin/bash -c 'export PATH=/root/.cargo/bin:$PATH EXACT=/root/exact
  cd exact-app && EXACT_UPDATE_TRUST=production bun exact.mjs linux \
  && cp target/host-dev/exact-app-linux /src/.hud-prod && bun exact.mjs linux'

# 2. B: a second Arch root that becomes the guest's disk.
ARCH_ROOT=/opt/arch-guest/root.x86_64 exact-app/scripts/sandbox-root.sh
"$M4/in-guest-root.sh" 'pacman -S --needed --noconfirm linux mkinitcpio openssh sudo e2fsprogs iproute2 python git
  sed -i "s/^MODULES=.*/MODULES=(virtio_blk virtio_pci virtio_net ext4 vkms)/; s/ autodetect//" /etc/mkinitcpio.conf
  mkinitcpio -P
  useradd -m -G wheel -s /bin/bash arch
  echo "arch ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/arch
  printf "[Match]\nName=en*\n[Network]\nDHCP=yes\n" > /etc/systemd/network/20-wired.network
  systemctl enable systemd-networkd systemd-resolved sshd
  ln -sf /usr/share/zoneinfo/Asia/Taipei /etc/localtime
  git clone -q /src /home/arch/uncharted-xo && chown -R arch:arch /home/arch/uncharted-xo
  cd /home/arch/uncharted-xo && OMARCHY_CONTAINER=1 bash omarchy/setup.sh'
# (plus ~/.ssh/authorized_keys for arch, from ~/.ssh/spike.pub)

# 3. What container mode skips, done by hand: arch's four always-on units, linger, seatd.
#    The Writer runs on fixtures (the guest has no route to Taipei's APIs). No idle timer.
G=/opt/arch-guest/root.x86_64/home/arch/.config/systemd/user
mkdir -p "$G/default.target.wants" "$G/hyprland-headless.service.wants" "$G/writer.service.d"
for u in writer hyprland-headless wayvnc workbench; do ln -sf ../$u.service "$G/default.target.wants/$u.service"; done
ln -sf ../wayvnc.service "$G/hyprland-headless.service.wants/wayvnc.service"
printf '[Service]\nExecStart=\nExecStart=/home/arch/uncharted-xo/analytics/.venv/bin/python -m analytics.poller --serve --fixtures\n' \
  > "$G/writer.service.d/spike-fixtures.conf"
mkdir -p /opt/arch-guest/root.x86_64/var/lib/systemd/linger && touch /opt/arch-guest/root.x86_64/var/lib/systemd/linger/arch
"$M4/in-guest-root.sh" 'systemctl enable seatd; chown -R arch:arch /home/arch/.config'

# 4. The spike's own files in the guest (after boot they were copied with scp):
#    ~/.config/omarchy/hooks/theme-set        <- theme-set-hook
#    ~/.config/hypr/hyprland.lua               += ecosystem no_donation_nag + console-layout.lua
#                                                 + hl.workspace_rule({ workspace = "1", layout = "lua:console" })
#    ~/.local/lib/exact-app/exact-app          <- the production build from step 1
#    ~/console-launch.sh, ~/start-probe.sh, ~/warm.sh, ~/wait-class.sh, spike-boot.service
#    analytics/src/analytics/{engine,workbench}.py <- ack-prototype.patch applied
#    ~/.config/systemd/user/workbench.service.d/spike-hashseed.conf: Environment=PYTHONHASHSEED=0

# 5. Disk image and boot. No VGA device: QEMU's default one adds a bochs DRM card, a
#    second Hyprland monitor (Virtual-2), and grim then hangs.
ARCH_ROOT=/opt/arch-guest/root.x86_64 exact-app/scripts/sandbox-root.sh --unmount
mkdir -p /opt/spike-vm
cp /opt/arch-guest/root.x86_64/boot/{vmlinuz-linux,initramfs-linux.img} /opt/spike-vm/
truncate -s 24G /opt/spike-vm/disk.img
mkfs.ext4 -q -L root -d /opt/arch-guest/root.x86_64 /opt/spike-vm/disk.img
cp "$M4/qemu-boot.sh" /opt/spike-vm/boot.sh && /opt/spike-vm/boot.sh

# 6. The driver runs in A and reaches the guest's loopback-only Writer through SSH.
ssh -f -N -i ~/.ssh/spike -p 2222 -L 127.0.0.1:8787:127.0.0.1:8787 arch@127.0.0.1
