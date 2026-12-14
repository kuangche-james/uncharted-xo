#!/bin/bash
# Throwaway: per layout, build with that initial layout, then shoot three Surface States.
R=/opt/arch/root.x86_64; T=/root/proto-theme/.local/state/omarchy/current/theme/colors.toml; V=/home/user/uncharted-xo/omarchy/vendor/themes
post() { curl -s -X POST 127.0.0.1:8787/filter -d "$1" >/dev/null; }
theme() { cp $V/$1/colors.toml $T; curl -s -X POST 127.0.0.1:8787/theme/reload >/dev/null; }
for v in A B C; do
  /root/proto-scripts/build.sh >/root/build-$v.log 2>&1 || { echo "build $v failed"; continue; }
  sed -i "s/^  state variant = \"[ABC]\"/  state variant = \"$v\"/" $R/home/arch/hudproto/app.contract
  chroot $R su - arch -c "cd ~/hudproto && CHROME=/usr/bin/chromium bun exact.mjs linux" >>/root/build-$v.log 2>&1 || { echo "build $v failed"; continue; }
  theme tokyo-night; post '{"district": null, "layer": "YouBike"}'
  chroot $R su - arch -c "pkill -x hudproto-linux; cd ~/hudproto && export XDG_RUNTIME_DIR=/tmp/xdg-arch WAYLAND_DISPLAY=wayland-1 EXACT_PAINTER=cpu; nohup ./target/host-dev/hudproto-linux > ~/hud-$v.log 2>&1 & sleep 12; WAIT=1 bash ~/shot.sh $v-1-tokyo-all-youbike"
  post '{"district": "中正區", "layer": "Parking"}'; sleep 1
  chroot $R su - arch -c "WAIT=7 bash ~/shot.sh $v-2-tokyo-zhongzheng-parking"
  theme catppuccin-latte; post '{"district": "大安區", "layer": "AirBox"}'; sleep 1
  chroot $R su - arch -c "WAIT=8 bash ~/shot.sh $v-3-latte-daan-airbox"
  echo "$v done"
done
theme tokyo-night; post '{"district": null, "layer": "YouBike"}'
