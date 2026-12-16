#!/usr/bin/env bash
# Run a command in the guest as arch over SSH, with Hyprland's env set.
exec ssh -q -i ~/.ssh/spike -p 2222 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=10 arch@127.0.0.1 \
  'export XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1; sig=$(ls -t $XDG_RUNTIME_DIR/hypr 2>/dev/null | head -1); export HYPRLAND_INSTANCE_SIGNATURE=$sig; '"$*"
