#!/bin/bash
# usage: shot.sh <name> [keys...]  (sway must be running)
export XDG_RUNTIME_DIR=/tmp/xdg-arch WAYLAND_DISPLAY=wayland-1 EXACT_PAINTER=cpu
name=$1; shift
for k in "$@"; do wtype -k "$k"; sleep 1.5; done
sleep ${WAIT:-3}
grim ~/shots/$name.png
