#!/usr/bin/env bash
# SPIKE (#120), throwaway: the M4 spike's checks (#119) on the retained VM, run as arch over
# IAP SSH by vm-check-wizard.sh from Cloud Shell. Not for main.
#
#   vm-check.sh prepare    back up what it changes, then put the spike's pieces in place
#   vm-check.sh checks     split, driver + acks, theme switch, warm restarts, resources
#   vm-check.sh arm-boot   start the console and a start probe at the next boot
#   vm-check.sh collect    after the reboot: wait for the probe, check the placement
#   vm-check.sh restore    put everything back as prepare found it (safe to rerun)
#   vm-check.sh report     print the PASS/FAIL report so far
#
# What prepare changes, all undone by restore: the Writer and Workbench code (the spike's
# ack patch, applied to ~/uncharted-xo), a PYTHONHASHSEED drop-in for workbench.service,
# ~/.config/hypr/hyprland.lua (the lua:console layout), ~/.config/omarchy/hooks/theme-set,
# and the theme (switched during checks, set back by restore). Results stay in ~/m4-check.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$HOME/uncharted-xo"
OUT="$HOME/m4-check"
BACKUP="$OUT/backup"
SHOTS="$OUT/shots"
REPORT="$OUT/report.txt"
TIMINGS="$OUT/timings.jsonl"
LOG="$OUT/check.log"
PATCH="$HERE/ack-prototype.patch"
HYPR="$HOME/.config/hypr/hyprland.lua"
HOOK="$HOME/.config/omarchy/hooks/theme-set"
THEME_NAME_FILE="$HOME/.local/state/omarchy/current/theme.name"
DROPIN="$HOME/.config/systemd/user/workbench.service.d/m4-check-hashseed.conf"
BOOT_UNIT="$HOME/.config/systemd/user/m4-check-boot.service"
STARTS="$OUT/starts.jsonl"
HUD_CLASS=tw.uncharted.taipeipulse
WB_CLASS=chrome-127.0.0.1__-Default
WRITER=http://127.0.0.1:8787
MARK="-- m4-check (#120): lua:console layout --"

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
mkdir -p "$OUT" "$BACKUP" "$SHOTS"

say() { printf '%s\n' "$*"; }
result() { printf '%-5s %s\n' "$1" "$2" | tee -a "$REPORT"; }
pass() { result PASS "$*"; }
fail() { result FAIL "$*"; }
info() { result INFO "$*"; }
timing() { printf '%s\n' "$1" >> "$TIMINGS"; }
now_ns() { date +%s%N; }
ms_since() { echo $(( ($(now_ns) - $1) / 1000000 )); }
uc() { systemctl --user "$@"; }

# The live Hyprland: the instance whose hyprland.lock names a running Hyprland (as
# omarchy/bin/hud-window-check finds it; a dead one leaves its directory behind, #107).
hypr_env() {
  local lock pid socket
  for lock in "$XDG_RUNTIME_DIR"/hypr/*/hyprland.lock; do
    { read -r pid && read -r socket; } < "$lock" 2>/dev/null || continue
    if [ "$(cat "/proc/$pid/comm" 2>/dev/null)" = Hyprland ]; then
      export HYPRLAND_INSTANCE_SIGNATURE WAYLAND_DISPLAY
      HYPRLAND_INSTANCE_SIGNATURE="$(basename "$(dirname "$lock")")"
      WAYLAND_DISPLAY="$socket"
      return 0
    fi
  done
  return 1
}
clients() { hyprctl clients -j 2>/dev/null; }
has_window() { clients | jq -e --arg c "$1" 'any(.[]; .class == $c and .mapped)' > /dev/null 2>&1; }
# wait_window CLASS SECONDS: milliseconds until a window of CLASS maps, or empty.
wait_window() {
  local t; t=$(now_ns)
  while (( $(ms_since "$t") < $2 * 1000 )); do
    has_window "$1" && { ms_since "$t"; return 0; }
    sleep 0.2
  done
  return 1
}
wait_gone() { local i; for i in $(seq 1 150); do has_window "$1" || return 0; sleep 0.2; done; return 1; }
# Poll marimo's /health, never / (#119 F3: / costs seconds of its only event-loop thread).
wait_health() { local _; for _ in $(seq 1 "$(( $1 * 2 ))"); do curl -fs -m 2 -o /dev/null http://127.0.0.1:2718/health && return 0; sleep 0.5; done; return 1; }
# kpi_ready: /kpi answers with a captured snapshot. Captured first, then grep: a grep -q
# that stops reading early can fail a pipe under pipefail.
kpi_ready() { local body; body="$(curl -fs -m 2 "$WRITER/kpi" 2> /dev/null)" && grep -q '"captured_at": "' <<< "$body"; }
wait_kpi() { local _; for _ in $(seq 1 "$(( $1 * 2 ))"); do kpi_ready && return 0; sleep 0.5; done; return 1; }
current_state_id() { curl -fs -m 3 "$WRITER/acks" | jq -r '.state_id // empty'; }
# ack_after NS [STATE_ID] SECONDS: milliseconds from NS until the Writer logs an ack
# (for STATE_ID if given), or empty on timeout.
ack_after() {
  local since=$(( $1 / 1000000000 )) _ lines
  for _ in $(seq 1 "$(( $3 * 4 ))"); do
    lines="$(journalctl --user -u writer --since "@$since" -o cat --no-pager 2> /dev/null)"
    if grep -q "INFO ack ${2:-}" <<< "$lines"; then
      ms_since "$1"; return 0
    fi
    sleep 0.25
  done
  return 1
}
shot() { grim "$SHOTS/$1.png" 2>> "$LOG" && say "  screenshot: $SHOTS/$1.png"; }
start_workbench_window() {
  uc reset-failed workbench-window.service 2> /dev/null
  systemd-run --user --unit=workbench-window -E WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-1}" \
    chromium --ozone-platform=wayland --user-data-dir="$HOME/.cache/m4-check-chromium" \
    --no-first-run --no-default-browser-check --app=http://127.0.0.1:2718/ >> "$LOG" 2>&1
}
# Placement: HUD left of the Workbench, both tiled, widths within 4 px of each other.
placement_ok() {
  clients | jq -e --arg h "$HUD_CLASS" --arg w "$WB_CLASS" '
    (map(select(.class == $h))[0]) as $a | (map(select(.class == $w))[0]) as $b |
    $a != null and $b != null and ($a.floating | not) and ($b.floating | not) and
    $a.at[0] < $b.at[0] and (($a.size[0] - $b.size[0]) | fabs) <= 4' > /dev/null
}
placement() { clients | jq -c --arg h "$HUD_CLASS" --arg w "$WB_CLASS" '[.[] | select(.class == $h or .class == $w) | {class, at, size, floating}]'; }

cmd_prepare() {
  say "== prepare"
  : > "$REPORT"; : > "$TIMINGS"
  info "VM: $(nproc) vCPU, $(free -g | awk '/Mem:/ {print $2}') GB RAM, $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2 | xargs)"
  info "checkout $(git -C "$REPO" rev-parse --short HEAD), spike files from $(cat "$HERE/../../../.m4-check-ref" 2>/dev/null || echo unknown)"
  info "free in /home: $(df -h --output=avail "$HOME" | tail -1 | xargs)"
  hypr_env || { fail "live Hyprland found"; return 1; }
  for u in writer workbench hyprland-headless wayvnc; do
    uc is-active --quiet "$u" && pass "unit $u active" || fail "unit $u active"
  done
  [ -x "$REPO/exact-app/target/host-dev/exact-app-linux" ] && pass "HUD dev build for the driver" \
    || fail "HUD dev build for the driver (exact-app/target/host-dev/exact-app-linux missing)"
  [ -d "$HOME/exact/.git" ] && pass "Exact checkout at ~/exact" || fail "Exact checkout at ~/exact"

  # Baseline, once: a rerun must not take the test theme for the owner's own.
  if [ ! -f "$BACKUP/baseline" ]; then
    {
      echo "theme=$(cat "$THEME_NAME_FILE")"
      echo "exact_app_active=$(uc is-active exact-app || true)"
    } > "$BACKUP/baseline"
    cp "$HYPR" "$BACKUP/hyprland.lua"
    [ -f "$HOOK" ] && cp "$HOOK" "$BACKUP/theme-set-hook"
  fi
  info "baseline: $(tr '\n' ' ' < "$BACKUP/baseline")"

  # The ack patch (Writer state_id + POST /ack + GET /acks, Workbench ack cell).
  if git -C "$REPO" apply --reverse --check "$PATCH" 2> /dev/null; then
    pass "ack patch already applied"
  elif [ -n "$(git -C "$REPO" status --porcelain -- analytics)" ]; then
    fail "ack patch: analytics/ has local changes, not touching it"; return 1
  elif git -C "$REPO" apply "$PATCH"; then
    pass "ack patch applied to ~/uncharted-xo/analytics"
  else
    fail "ack patch applies"; return 1
  fi
  mkdir -p "$(dirname "$DROPIN")"
  printf '[Service]\n# m4-check (#120): tabs survive a Workbench restart (#117)\nEnvironment=PYTHONHASHSEED=0\n' > "$DROPIN"
  uc daemon-reload
  uc restart writer workbench
  wait_kpi 300 && pass "Writer answers /kpi with a snapshot" || fail "Writer answers /kpi within 300 s"
  wait_health 300 && pass "Workbench answers /health" || fail "Workbench answers /health within 300 s"
  [ -n "$(current_state_id)" ] || curl -fs -X POST -d '{}' "$WRITER/filter" > /dev/null
  [ -n "$(current_state_id)" ] && pass "Writer serves /acks with a state_id" || fail "Writer serves /acks with a state_id"

  # The theme-set hook (#119 § 3), logging on its own (F5).
  mkdir -p "$(dirname "$HOOK")"
  cp "$HERE/theme-set-hook" "$HOOK"
  pass "theme-set hook installed"

  # The lua:console layout (#119 F1), appended once, then hyprctl reload.
  if ! grep -qF -- "$MARK" "$HYPR"; then
    { echo; echo "$MARK"; cat "$HERE/console-layout.lua"; } >> "$HYPR"
  fi
  hyprctl reload >> "$LOG" 2>&1
  sleep 2
  layout="$(hyprctl workspaces -j | jq -r '.[] | select(.id == 1) | .tiledLayout')"
  [ "$layout" = lua:console ] && pass "workspace 1 layout is lua:console" || fail "workspace 1 layout is lua:console (got '$layout')"
  errors="$(hyprctl configerrors 2>&1 | grep -v '^$' || true)"
  [ -z "$errors" ] && pass "no Hyprland config errors" || fail "Hyprland config errors: $errors"
}

cmd_checks() {
  say "== checks"
  hypr_env || { fail "live Hyprland found"; return 1; }

  # 1. Split, Chromium first then the HUD: map order alone would put the HUD right.
  uc stop exact-app workbench-window 2> /dev/null; wait_gone "$HUD_CLASS"; wait_gone "$WB_CLASS"
  t_wb=$(now_ns); start_workbench_window; wb_ms=$(wait_window "$WB_CLASS" 120)
  uc start exact-app; hud_ms=$(wait_window "$HUD_CLASS" 120)
  sleep 2
  if placement_ok; then pass "split: HUD left, Workbench right (Chromium mapped first) $(placement)"
  else fail "split: HUD left, Workbench right $(placement)"; fi
  timing "{\"check\":\"split\",\"chromium_window_ms\":${wb_ms:-null},\"hud_window_ms\":${hud_ms:-null}}"
  first_ack=$(ack_after "$t_wb" "" 180) || first_ack=
  [ -n "$first_ack" ] && pass "Workbench tab acked a state ${first_ack} ms after Chromium started" \
    || fail "Workbench tab acked a state within 180 s of Chromium starting"
  shot split

  # 2. The driver: tap Districts through Exact's agent drive, wait for the tab's ack.
  say "  driver: 4 taps through bun exact.mjs agent linux"
  (
    cd "$REPO/exact-app" || exit 1
    unset WAYLAND_DISPLAY DISPLAY  # the drive is headless; F1 crashes vello under Wayland
    export EXACT="$HOME/exact" PATH="$HOME/.cargo/bin:$PATH" NODEVICE_SELECT=1 ACK_DEADLINE_MS=60000
    bun "$HERE/e2e.mjs" 2>> "$LOG"
  ) | tee "$OUT/e2e.jsonl"
  n_ok=$(jq -s '[.[] | select(.district != null) |
    select(.first_ack_seen_ms != null and
      ((.district == "all" and .hud_district == null) or .district == .hud_district))] | length' "$OUT/e2e.jsonl" 2> /dev/null)
  [ "${n_ok:-0}" = 4 ] && pass "driver: 4 of 4 taps committed and acked by the Workbench tab" \
    || fail "driver: ${n_ok:-0} of 4 taps committed and acked (see $OUT/e2e.jsonl)"
  timing "$(jq -sc '{check:"driver", ack_ms:[.[] | select(.district != null) | .first_ack_seen_ms]}' "$OUT/e2e.jsonl" 2> /dev/null || echo '{"check":"driver"}')"

  # 3. Theme switch: the hook bumps theme_version; both tiles restyle; the tab acks it.
  orig="$(sed -n 's/^theme=//p' "$BACKUP/baseline")"
  test_theme=catppuccin-latte; [ "$orig" = catppuccin-latte ] && test_theme=tokyo-night
  for theme in "$test_theme" "$orig"; do
    before="$(current_state_id)"; t=$(now_ns)
    omarchy-theme-set "$theme" >> "$LOG" 2>&1; returned=$(ms_since "$t")
    sid=; for _ in $(seq 1 100); do sid="$(current_state_id)"; [ -n "$sid" ] && [ "$sid" != "$before" ] && break; sid=; sleep 0.2; done
    ack_ms=; [ -n "$sid" ] && ack_ms=$(ack_after "$t" "$sid" 120)
    if [ -n "$ack_ms" ]; then pass "theme $theme: hook committed $sid, Workbench acked ${ack_ms} ms after omarchy-theme-set"
    else fail "theme $theme: hook commit '${sid}' and Workbench ack within 120 s (hook log ~/.local/state/omarchy/spike-hook.log)"; fi
    timing "{\"check\":\"theme\",\"theme\":\"$theme\",\"theme_set_returned_ms\":$returned,\"ack_ms\":${ack_ms:-null}}"
    sleep 3; shot "theme-$theme"
  done
  info "look at shots/theme-*.png: HUD and Workbench charts restyled; marimo's own page stays light (#119 F4)"

  # 4. Warm restarts, one piece at a time.
  uc stop exact-app; wait_gone "$HUD_CLASS"; t=$(now_ns); uc start exact-app
  ms=$(wait_window "$HUD_CLASS" 120); timing "{\"check\":\"warm\",\"piece\":\"hud\",\"window_ms\":${ms:-null}}"
  [ -n "$ms" ] && pass "warm HUD: window in $ms ms" || fail "warm HUD: window within 120 s"
  t=$(now_ns); uc restart writer
  wait_kpi 300 && ms=$(ms_since "$t") || ms=
  timing "{\"check\":\"warm\",\"piece\":\"writer\",\"kpi_ms\":${ms:-null}}"
  [ -n "$ms" ] && pass "warm Writer: /kpi with a snapshot in $ms ms" || fail "warm Writer: /kpi within 300 s"
  uc stop workbench-window; wait_gone "$WB_CLASS"; t=$(now_ns); start_workbench_window
  ms=$(wait_window "$WB_CLASS" 120); ack=$(ack_after "$t" "" 300) || ack=
  timing "{\"check\":\"warm\",\"piece\":\"chromium\",\"window_ms\":${ms:-null},\"first_ack_ms\":${ack:-null}}"
  [ -n "$ack" ] && pass "warm Chromium tile: window $ms ms, first ack $ack ms" || fail "warm Chromium tile: first ack within 300 s"
  t=$(now_ns); uc restart workbench
  wait_health 300 && ms=$(ms_since "$t") || ms=
  ack=$(ack_after "$t" "" 300) || ack=
  timing "{\"check\":\"warm\",\"piece\":\"workbench\",\"health_ms\":${ms:-null},\"open_tab_reack_ms\":${ack:-null}}"
  [ -n "$ack" ] && pass "warm Workbench: /health $ms ms, open tab re-acked $ack ms (no reload)" \
    || fail "warm Workbench: open tab re-acked within 300 s"
  sleep 3; placement_ok && pass "split still holds after the restarts" || fail "split after the restarts $(placement)"

  # 5. At rest: CPU over 20 s, memory, disk.
  top -bn2 -d 20 -o %CPU | awk '/^top -/{n++} n==2' | sed -n '8,15p' > "$OUT/top.txt"
  ps -eo rss,comm --sort=-rss | head -12 > "$OUT/rss.txt"
  info "at rest, top CPU over 20 s: $(awk '{printf "%s %s%%; ", $12, $9}' "$OUT/top.txt")"
  info "RSS: $(awk 'NR>1 {printf "%s %d MB; ", $2, $1/1024}' "$OUT/rss.txt")"
  info "memory used $(free -m | awk '/Mem:/ {print $3}') of $(free -m | awk '/Mem:/ {print $2}') MB; /home free $(df -h --output=avail "$HOME" | tail -1 | xargs)"
}

cmd_arm_boot() {
  say "== arm-boot"
  mkdir -p "$(dirname "$BOOT_UNIT")"
  cat > "$BOOT_UNIT" << EOF
[Unit]
Description=m4-check (#120): console launch and start probe at boot
After=hyprland-headless.service

[Service]
Type=oneshot
ExecStart=/usr/bin/bash $HERE/vm-check.sh boot-run
TimeoutStartSec=900

[Install]
WantedBy=default.target
EOF
  uc daemon-reload && uc enable m4-check-boot.service >> "$LOG" 2>&1
  rm -f "$STARTS"
  cat /proc/sys/kernel/random/boot_id > "$OUT/boot_id.before"
  pass "boot unit armed; the wizard reboots the VM next"
}

# At boot, from m4-check-boot.service: the probe in the background, then the launcher.
cmd_boot_run() {
  probe &
  # The launcher #122 would need: the HUD only once Hyprland's socket exists (#119 F2),
  # Chromium only once marimo answers /health (F3). The layout places them (F1).
  for _ in $(seq 1 1200); do [ -S "$XDG_RUNTIME_DIR/wayland-1" ] && break; sleep 0.5; done
  hypr_env
  uc start exact-app
  wait_health 600
  start_workbench_window
  wait
}
probe() {
  local seen=" " up
  note() {
    [[ $seen == *" $1 "* ]] && return; seen+="$1 "; up=$(cut -d' ' -f1 /proc/uptime)
    printf '{"event":"%s","uptime_s":%s}\n' "$1" "$up" >> "$STARTS"
  }
  for _ in $(seq 1 2400); do
    if hypr_env 2> /dev/null; then
      note hyprland
      has_window "$HUD_CLASS" && note hud_window
      has_window "$WB_CLASS" && note chromium_window
    fi
    kpi_ready && note writer_kpi
    curl -fs -m 2 -o /dev/null http://127.0.0.1:2718/health && note workbench_health
    grep -q 'INFO ack' <<< "$(journalctl --user -b -u writer -o cat --no-pager 2> /dev/null)" && note first_ack
    [ "$(wc -w <<< "$seen")" -ge 6 ] && break
    sleep 0.5
  done
}

cmd_collect() {
  say "== collect"
  if [ "$(cat /proc/sys/kernel/random/boot_id)" = "$(cat "$OUT/boot_id.before" 2> /dev/null)" ]; then
    fail "cold boot: the VM did not reboot"; return 1
  fi
  say "  waiting up to 10 min for the start probe to see all six events"
  for _ in $(seq 1 120); do [ -f "$STARTS" ] && [ "$(wc -l < "$STARTS")" -ge 6 ] && break; sleep 5; done
  cat "$STARTS" 2> /dev/null
  journalctl --user -b -o short-monotonic --no-pager |
    grep -E 'Started (Hyprland|Taipei|Marimo|exact-app|wayvnc|m4-check|.*workbench-window)|URL: http|Pulse Snapshot|INFO ack|Could not find wayland' |
    head -20 > "$OUT/cold-boot-journal.txt"
  systemd-analyze 2> /dev/null | head -1 >> "$OUT/cold-boot-journal.txt"
  cat "$OUT/cold-boot-journal.txt"
  units_at=$(grep -m1 'Started Taipei Pulse Writer' "$OUT/cold-boot-journal.txt" | sed -E 's/^\[ *([0-9.]+)\].*/\1/')
  ack_at=$(jq -r 'select(.event == "first_ack") | .uptime_s' "$STARTS" 2> /dev/null)
  if [ -n "$ack_at" ] && [ -n "$units_at" ]; then
    pass "cold boot: whole console up (both windows and a Workbench ack) $(awk -v a="$ack_at" -v u="$units_at" 'BEGIN {printf "%.1f", a - u}') s after the user services started"
  else
    fail "cold boot: all six start events within 10 min (see $STARTS)"
  fi
  timing "$(jq -sc '{check:"cold_boot", user_units_started_s:'"${units_at:-null}"', events:.}' "$STARTS" 2> /dev/null || echo '{"check":"cold_boot"}')"
  grep -q 'Could not find wayland' "$OUT/cold-boot-journal.txt" && fail "cold boot: the HUD started before Hyprland's socket" \
    || pass "cold boot: the HUD found Hyprland's socket"
  hypr_env && placement_ok && pass "cold boot: HUD left, Workbench right $(placement)" || fail "cold boot: placement $(placement)"
  shot cold-boot
  uc disable m4-check-boot.service >> "$LOG" 2>&1
}

cmd_restore() {
  say "== restore"
  [ -f "$BACKUP/baseline" ] || { say "  nothing to restore: prepare never ran"; return 0; }
  hypr_env
  uc disable m4-check-boot.service >> "$LOG" 2>&1; rm -f "$BOOT_UNIT"
  uc stop workbench-window 2> /dev/null
  orig="$(sed -n 's/^theme=//p' "$BACKUP/baseline")"
  # The theme first, while the hook still tells the Writer.
  if [ "$(cat "$THEME_NAME_FILE")" != "$orig" ]; then omarchy-theme-set "$orig" >> "$LOG" 2>&1; sleep 3; fi
  [ "$(cat "$THEME_NAME_FILE")" = "$orig" ] && pass "restore: theme is $orig again" || fail "restore: theme $orig"
  if [ -f "$BACKUP/theme-set-hook" ]; then cp "$BACKUP/theme-set-hook" "$HOOK"; else rm -f "$HOOK"; fi
  pass "restore: theme-set hook as before"
  cp "$BACKUP/hyprland.lua" "$HYPR"; hyprctl reload >> "$LOG" 2>&1
  pass "restore: hyprland.lua as before ($(hyprctl workspaces -j 2> /dev/null | jq -r '.[] | select(.id == 1) | .tiledLayout'))"
  if git -C "$REPO" apply --reverse --check "$PATCH" 2> /dev/null; then git -C "$REPO" apply --reverse "$PATCH"; fi
  [ -z "$(git -C "$REPO" status --porcelain -- analytics)" ] && pass "restore: analytics/ clean at $(git -C "$REPO" rev-parse --short HEAD)" \
    || fail "restore: analytics/ still has local changes"
  rm -f "$DROPIN"; uc daemon-reload; uc restart writer workbench
  wait_kpi 300 && wait_health 300 && pass "restore: Writer and Workbench back up" || fail "restore: Writer and Workbench back up"
  if [ "$(sed -n 's/^exact_app_active=//p' "$BACKUP/baseline")" != active ]; then uc stop exact-app; fi
  pass "restore: exact-app $(uc is-active exact-app) (was $(sed -n 's/^exact_app_active=//p' "$BACKUP/baseline"))"
  mv "$BACKUP" "$OUT/backup-restored-$(date +%Y%m%d-%H%M%S)"
}

cmd_report() {
  printf '== M4 spike on the VM, %s\n' "$(date -u '+%Y-%m-%d %H:%M UTC')"
  cat "$REPORT"
  printf 'timings:\n'; cat "$TIMINGS"
  grep -q '^FAIL' "$REPORT" && echo "VM check: FAIL" || echo "VM check: PASS"
}

case "${1:-}" in
  prepare) cmd_prepare ;;
  checks) cmd_checks ;;
  arm-boot) cmd_arm_boot ;;
  boot-run) cmd_boot_run ;;
  collect) cmd_collect ;;
  restore) cmd_restore ;;
  report) cmd_report ;;
  *) sed -n '2,15p' "$0"; exit 2 ;;
esac
