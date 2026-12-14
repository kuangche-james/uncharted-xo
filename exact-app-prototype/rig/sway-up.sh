#!/bin/bash
export XDG_RUNTIME_DIR=/tmp/xdg-arch WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1
mkdir -p $XDG_RUNTIME_DIR ~/shots; chmod 700 $XDG_RUNTIME_DIR
pkill -x sway; sleep 1
nohup sway > ~/sway.log 2>&1 &
sleep 3
export WAYLAND_DISPLAY=$(ls $XDG_RUNTIME_DIR | grep -m1 '^wayland-[0-9]$')
echo "display=$WAYLAND_DISPLAY"
