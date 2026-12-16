#!/usr/bin/env bash
# SPIKE (#119), throwaway: on a settled desktop, time commit -> Workbench ack for a District
# filter and for a theme switch, alternately.
now() { date +%s.%N; }
el() { python3 -c "print(round($(now)-$1,1))"; }
wait_ack() { for _ in $(seq 1 600); do journalctl --user -u writer --since "@${1%.*}" --no-pager -o cat | grep -q "INFO ack $2" && { el "$1"; return; }; sleep 0.25; done; echo null; }
for i in 1 2; do
  for kind in filter theme; do
    sleep 20
    t=$(now)
    if [ $kind = filter ]; then d=$([ $i = 1 ] && echo '"中山區"' || echo null)
      sid=$(curl -fs -X POST -d "{\"district\": $d}" http://127.0.0.1:8787/filter | jq -r .state.state_id)
    else th=$([ $i = 1 ] && echo tokyo-night || echo catppuccin-latte); omarchy-theme-set $th >/dev/null
      for _ in $(seq 1 100); do sid=$(curl -fs http://127.0.0.1:8787/acks | jq -r .state_id); grep -q "theme-set $th" ~/.local/state/omarchy/spike-hook.log && [ "$(tail -c 300 ~/.local/state/omarchy/spike-hook.log | grep -c state_id)" -ge 0 ] && break; sleep 0.2; done
      sleep 1; sid=$(curl -fs http://127.0.0.1:8787/acks | jq -r .state_id); fi
    echo "{\"i\":$i,\"kind\":\"$kind\",\"state_id\":\"$sid\",\"ack_s\":$(wait_ack $t $sid)}"
  done
done
