#!/usr/bin/env bash
# Boot the spike guest under QEMU TCG (no KVM). Serial console to serial.log.
cd /opt/spike-vm
exec qemu-system-x86_64 -machine q35 -accel tcg,thread=multi -cpu max -smp 4 -m 8G \
  -kernel vmlinuz-linux -initrd initramfs-linux.img \
  -append "root=/dev/vda rw console=ttyS0 loglevel=4" \
  -drive file=disk.img,format=raw,if=virtio,cache=unsafe \
  -netdev user,id=n0,hostfwd=tcp:127.0.0.1:2222-:22,hostfwd=tcp:127.0.0.1:5900-:5900 \
  -device virtio-net-pci,netdev=n0 \
  -vga none -display none -serial file:serial.log -monitor unix:monitor.sock,server,nowait \
  -pidfile qemu.pid -daemonize
