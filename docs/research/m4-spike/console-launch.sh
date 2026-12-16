#!/usr/bin/env bash
# SPIKE (#119), throwaway launcher: the HUD left, the Workbench in Chromium right. The
# Hyprland layout places them, so the start order doesn't matter; Chromium waits for
# marimo only so its first page load isn't an error page.
set -u
# Hyprland's unit counts as started before its Wayland socket exists: a HUD started then
# exits with "Could not find wayland compositor" (cold boot, run 1). Wait for the socket.
for _ in $(seq 1 600); do [ -S "$XDG_RUNTIME_DIR/wayland-1" ] && break; sleep 0.5; done
systemctl --user start exact-app.service
for _ in $(seq 1 600); do curl -fs -o /dev/null http://127.0.0.1:2718/health && break; sleep 0.5; done
systemctl --user reset-failed workbench-window.service 2>/dev/null
exec systemd-run --user --unit=workbench-window -E WAYLAND_DISPLAY=wayland-1 \
  chromium --ozone-platform=wayland --user-data-dir="$HOME/.cache/workbench-window" \
  --no-first-run --no-default-browser-check --app=http://127.0.0.1:2718/
