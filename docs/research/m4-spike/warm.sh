#!/usr/bin/env bash
# SPIKE (#119), throwaway: warm restarts of each piece and a theme switch, timed from the command.
export XDG_RUNTIME_DIR=/run/user/$(id -u) WAYLAND_DISPLAY=wayland-1
export HYPRLAND_INSTANCE_SIGNATURE=$(ls -t $XDG_RUNTIME_DIR/hypr | head -1)
now() { date +%s.%N; }
el() { python3 -c "print(round($(now)-$1,1))"; }
gone() { for _ in $(seq 1 200); do hyprctl clients -j 2>/dev/null | jq -e --arg c "$1" 'any(.[]; .class==$c)' >/dev/null 2>&1 || return 0; sleep 0.3; done; }
ack_after() { # seconds until the Writer logs an ack after epoch $1 (optionally for state $2)
  for _ in $(seq 1 1200); do
    journalctl --user -u writer --since "@${1%.*}" --no-pager -o cat | grep "INFO ack ${2:-}" | grep -q . && { el "$1"; return; }
    sleep 0.5; done; echo null; }
for rep in 1 2; do
  systemctl --user stop exact-app; gone tw.uncharted.taipeipulse; systemctl --user start exact-app
  echo "{\"rep\":$rep,\"piece\":\"hud\",\"window\":\"$(~/wait-class.sh tw.uncharted.taipeipulse)\"}"
  t=$(now); systemctl --user restart writer
  for _ in $(seq 1 600); do curl -fs -m 2 http://127.0.0.1:8787/kpi | grep -q '"captured_at": "' && break; sleep 0.5; done
  echo "{\"rep\":$rep,\"piece\":\"writer\",\"kpi_s\":$(el $t)}"
  systemctl --user stop workbench-window; gone chrome-127.0.0.1__-Default; t=$(now)
  systemd-run --user --unit=workbench-window -E WAYLAND_DISPLAY=wayland-1 chromium --ozone-platform=wayland --user-data-dir=$HOME/.cache/workbench-window --no-first-run --no-default-browser-check --app=http://127.0.0.1:2718/ >/dev/null 2>&1
  w=$(~/wait-class.sh chrome-127.0.0.1__-Default)
  echo "{\"rep\":$rep,\"piece\":\"chromium\",\"window\":\"$w\",\"first_ack_s\":$(ack_after $t)}"
  t=$(now); systemctl --user restart workbench
  for _ in $(seq 1 600); do curl -fs -m 2 -o /dev/null http://127.0.0.1:2718/health && break; sleep 0.5; done; l=$(el $t)
  echo "{\"rep\":$rep,\"piece\":\"workbench\",\"health_s\":$l,\"open_tab_reack_s\":$(ack_after $t)}"
  theme=$([ $rep = 1 ] && echo tokyo-night || echo catppuccin-latte); t=$(now); omarchy-theme-set $theme; r=$(el $t)
  for _ in $(seq 1 100); do sid=$(curl -fs http://127.0.0.1:8787/acks | jq -r .state_id); [ "$sid" != "$prev" ] && [ -n "$prev" ] && break; prev=${prev:-$sid}; sleep 0.2; done
  echo "{\"rep\":$rep,\"piece\":\"theme\",\"theme\":\"$theme\",\"theme_set_returned_s\":$r,\"ack_s\":$(ack_after $t)}"; prev=
done
