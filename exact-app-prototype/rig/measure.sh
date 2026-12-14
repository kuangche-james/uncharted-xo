#!/bin/bash
# Throwaway: layout B, line (all 1,440 points) vs bar strip (60 sampled), CPU and RSS over 60 s at a 5 s refresh.
R=/opt/arch/root.x86_64; A=$R/home/arch/hudproto
chroot $R su - arch -c "bash ~/sway-up.sh" >/dev/null 2>&1
/root/proto-scripts/build.sh >/root/build-m.log 2>&1 || { echo build failed; exit 1; }
for form in true false; do
  sed -i "s/^  state variant = \"[ABC]\"/  state variant = \"B\"/; s/^  state trendLine = .*/  state trendLine = $form/" $A/app.contract
  chroot $R su - arch -c "cd ~/hudproto && CHROME=/usr/bin/chromium bun exact.mjs linux" >>/root/build-m.log 2>&1 || { echo build failed; exit 1; }
  cp $A/target/host-dev/hudproto-linux $A/hud-$form
  chroot $R su - arch -c "pkill -x hud-$form; cd ~/hudproto && export XDG_RUNTIME_DIR=/tmp/xdg-arch WAYLAND_DISPLAY=wayland-1 EXACT_PAINTER=cpu; nohup ./hud-$form > ~/hud-m-$form.log 2>&1 &"
  sleep 15; pid=$(pgrep -f "hud-$form$" | head -1)
  t0=$(awk '{print $14+$15}' /proc/$pid/stat); sleep 60; t1=$(awk '{print $14+$15}' /proc/$pid/stat)
  echo "line=$form cpu_over_60s=$(( (t1-t0) ))ticks($(getconf CLK_TCK)/s) => $(awk -v a=$t0 -v b=$t1 -v h=$(getconf CLK_TCK) 'BEGIN{printf "%.1f%%", (b-a)/h/60*100}') rss_kb=$(awk '/VmRSS/{print $2}' /proc/$pid/status)"
  chroot $R su - arch -c "WAIT=1 bash ~/shot.sh B-trend-line-$form"
  kill $pid
done
