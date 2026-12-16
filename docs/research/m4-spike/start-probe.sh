#!/usr/bin/env bash
# SPIKE (#119), throwaway: log when each piece becomes ready, in seconds since boot
# (/proc/uptime) and since a given start mark. Usage: start-probe.sh LABEL [MARK]
LABEL=$1; MARK=${2:-0}; OUT=$HOME/spike-starts.jsonl
export XDG_RUNTIME_DIR=/run/user/$(id -u) WAYLAND_DISPLAY=wayland-1
up() { cut -d' ' -f1 /proc/uptime; }
declare -A seen=()
note() { [ -n "${seen[$1]:-}" ] && return; seen[$1]=1; local u; u=$(up)
  printf '{"label":"%s","event":"%s","uptime":%s,"since_mark":%s}\n' "$LABEL" "$1" "$u" "$(python3 -c "print(round($u-$MARK,2))")" >> "$OUT"; }
for _ in $(seq 1 3000); do
  sig=$(ls -t "$XDG_RUNTIME_DIR/hypr" 2>/dev/null | head -1)
  if [ -n "$sig" ]; then export HYPRLAND_INSTANCE_SIGNATURE=$sig
    clients=$(timeout 3 hyprctl clients -j 2>/dev/null) && note hyprland_ipc
    echo "$clients" | jq -e 'any(.[]?; .class == "tw.uncharted.taipeipulse")' >/dev/null 2>&1 && note hud_window
    echo "$clients" | jq -e 'any(.[]?; .class == "chrome-127.0.0.1__-Default")' >/dev/null 2>&1 && note chromium_window
  fi
  curl -fs -m 2 http://127.0.0.1:8787/kpi 2>/dev/null | grep -q '"captured_at": "' && note writer_kpi
  curl -fs -m 2 -o /dev/null http://127.0.0.1:2718/health && note workbench_listen
  curl -fs -m 2 http://127.0.0.1:8787/acks 2>/dev/null | grep -q session_id && note first_ack
  [ ${#seen[@]} -ge 7 ] && break
  sleep 0.5
done
