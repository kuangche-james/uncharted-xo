#!/usr/bin/env bash
# THROWAWAY run for #117: Writer on fixtures + ack sink + marimo run (probe) + two Chromium tabs.
# Usage: [DRIVER=one_tab_reconnect.mjs] docs/research/marimo-session-ack/run.sh <analytics dir> <work dir>
set -euo pipefail
ANALYTICS=$(realpath "$1"); WORK=$(realpath -m "$2"); PROBE_DIR=$(dirname "$(realpath "$0")")
for port in 8787 8788 2718; do  # a stale Writer would answer for another data dir
  if curl -s -o /dev/null "http://127.0.0.1:$port/"; then echo "port $port is in use" >&2; exit 1; fi
done
rm -rf "$WORK"; mkdir -p "$WORK/data" "$WORK/home/.local/state/omarchy/current/theme" "$WORK/shots"
THEME_DIR="$WORK/home/.local/state/omarchy/current"
cp "$PROBE_DIR/colors_a.toml" "$THEME_DIR/theme/colors.toml"; echo probe-a > "$THEME_DIR/theme.name"
export HOME="$WORK/home"   # the Writer and the Workbench resolve Omarchy's theme under $HOME
PY="$ANALYTICS/.venv/bin/python"
"$PY" "$PROBE_DIR/ack_server.py" 8788 "$WORK/acks-posted.jsonl" & ACK=$!
# A long interval: one capture at start, then quiet, so only Surface State commits move data/.
"$PY" -m analytics.poller --serve --fixtures --interval 3600 --data-dir "$WORK/data" > "$WORK/writer.log" 2>&1 & WRITER_PID=$!
trap 'kill $ACK $WRITER_PID 2>/dev/null; wait $WRITER_PID 2>/dev/null; echo "stopped ack sink and Writer" >&2' EXIT
for _ in $(seq 50); do curl -sf http://127.0.0.1:8787/kpi >/dev/null && break; sleep 0.2; done
export TAIPEI_PULSE_DATA_DIR="$WORK/data" PROBE_ACK_LOG="$WORK/acks-file.jsonl" PROBE_ACK_URL=http://127.0.0.1:8788/ack
export MARIMO_CMD="cd '$ANALYTICS' && exec .venv/bin/marimo run '$PROBE_DIR/probe_workbench.py' --host 127.0.0.1 --port 2718 --headless"
export WRITER=http://127.0.0.1:8787 THEME_DIR PROBE_DIR OUT="$WORK/driver.jsonl" SHOTS="$WORK/shots"
node "$PROBE_DIR/${DRIVER:-two_tabs.mjs}"
