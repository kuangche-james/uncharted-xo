#!/bin/bash
# Throwaway spike script for #77 (not merged). Ran in the QEMU guest of our image as arch over SSH.
# HUD spike (production build) in Hyprland against the real Writer unit: reach, timer while unfocused/hidden, theme repaint.
export XDG_RUNTIME_DIR=/run/user/$(id -u) WAYLAND_DISPLAY=wayland-1 VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json NODEVICE_SELECT=1
export HYPRLAND_INSTANCE_SIGNATURE=$(ls $XDG_RUNTIME_DIR/hypr | head -1)
out=~/spike/out; mkdir -p $out
d() { hyprctl dispatch "$1" >/dev/null || echo "dispatch failed: $1"; }
gets() { journalctl --user -u writer --since "$1" --no-pager -o cat | grep -c "GET /kpi"; }
pkill -x hudspike-linux; pkill -x canvas-gallery-; sleep 1
export EXACT_PAINTER=${PAINTER:-cpu}
nohup ~/spike/hudspike-linux > $out/hud.log 2>&1 & hud=$!
for i in $(seq 1 120); do hyprctl clients -j | jq -e --argjson p $hud '.[]|select(.pid==$p)' >/dev/null && break; sleep 0.5; done
sleep 8; t=$(date '+%Y-%m-%d %H:%M:%S'); sleep 10; echo "focused: GET /kpi in 10 s = $(gets "$t")"
grim $out/hud-focused.png
(cd ~/spike/apps/canvas-gallery && nohup ~/spike/canvas-gallery-linux > $out/cg2.log 2>&1 &)
sleep 15; hyprctl clients -j | jq -c '.[] | {class,focus:.focusHistoryID,size,at}'
t=$(date '+%Y-%m-%d %H:%M:%S'); sleep 10; echo "unfocused, tiled beside another window: GET /kpi in 10 s = $(gets "$t")"
grim $out/hud-split.png
d 'hl.dsp.focus({ workspace = 2 })'; sleep 2; hyprctl activeworkspace -j | jq -c '{id,windows}'
t=$(date '+%Y-%m-%d %H:%M:%S'); sleep 10; echo "hidden on another workspace: GET /kpi in 10 s = $(gets "$t")"
d 'hl.dsp.focus({ workspace = 1 })'; sleep 2
# theme change through Omarchy's own theme-set, then the Writer's reload (the M4 hook does this POST)
omarchy-theme-set catppuccin > /dev/null 2>&1; echo "theme-set rc=$?"
curl -s -X POST 127.0.0.1:8787/theme/reload | jq -c '.state'
sleep 8; grim $out/hud-after-theme.png
kill -0 $hud && echo "hud alive=yes" || echo "hud alive=NO"
ps -o pcpu=,rss= -p $hud | awk '{print "hud avg_cpu%="$1, "rss_kb="$2}'
echo "--- hud log"; head -5 $out/hud.log
