#!/bin/bash
# Throwaway spike script for #77 (not merged). Ran in the QEMU guest of our image as arch over SSH.
# usage: guest-run.sh <painter> <binary> <appdir> <tag> : launch a Wayland window in Hyprland, screenshot, exercise tiling
export XDG_RUNTIME_DIR=/run/user/$(id -u) WAYLAND_DISPLAY=wayland-1
export VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json
export HYPRLAND_INSTANCE_SIGNATURE=$(ls $XDG_RUNTIME_DIR/hypr | head -1)
p=$1; bin=$2; dir=$3; tag=$4; out=~/spike/out; mkdir -p $out
pkill -x "$(basename "$bin" | cut -c1-15)" 2>/dev/null; sleep 1
cd "$dir"
if [ "$p" = auto ]; then unset EXACT_PAINTER; else export EXACT_PAINTER=$p; fi
t0=$(date +%s%N)
nohup "$bin" > $out/$tag-$p.log 2>&1 &
pid=$!
# wait for a client window
for i in $(seq 1 120); do hyprctl clients -j | jq -e --argjson pid $pid '.[] | select(.pid==$pid)' >/dev/null 2>&1 && break; sleep 0.5; done
t1=$(date +%s%N); echo "window_ms=$(( (t1-t0)/1000000 ))"
sleep 4
hyprctl clients -j | jq -c --argjson pid $pid '.[] | select(.pid==$pid) | {class,title,floating,size,at}'
grim $out/$tag-$p-tiled.png
d() { hyprctl dispatch "$1" >/dev/null || echo "dispatch failed: $1"; }
# Hyprland 0.57 takes Lua in hyprctl dispatch: hl.dsp.window.float/resize/center act on the active window
d 'hl.dsp.window.float({ action = "toggle" })'; sleep 2
d 'hl.dsp.window.resize({ x = 900, y = 700 })'; sleep 1
d 'hl.dsp.window.center()'; sleep 3
grim $out/$tag-$p-floating.png
hyprctl clients -j | jq -c --argjson pid $pid '.[] | select(.pid==$pid) | {floating,size}'
t2=$(date +%s%N)
for i in $(seq 1 20); do w=$((500 + (i % 5) * 150)); h=$((400 + (i % 4) * 120)); d "hl.dsp.window.resize({ x = $w, y = $h })"; sleep 0.2; done
t3=$(date +%s%N); echo "resize_burst_ms=$(( (t3-t2)/1000000 ))"
sleep 3; grim $out/$tag-$p-after-burst.png
hyprctl clients -j | jq -c --argjson pid $pid '.[] | select(.pid==$pid) | {floating,size}'
d 'hl.dsp.window.float({ action = "toggle" })'; sleep 3
grim $out/$tag-$p-retiled.png
hyprctl clients -j | jq -c --argjson pid $pid '.[] | select(.pid==$pid) | {floating,size}'
kill -0 $pid 2>/dev/null && echo "alive_after_resizes=yes" || echo "alive_after_resizes=NO"
ps -o pcpu=,rss= -p $pid | awk '{print "avg_cpu%="$1, "rss_kb="$2}'
kill $pid 2>/dev/null; wait $pid 2>/dev/null
echo "--- log"; grep -v '^$' $out/$tag-$p.log | head -20
