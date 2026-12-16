#!/usr/bin/env bash
# wait-class.sh CLASS [TIMEOUT]: wait until a mapped window of CLASS exists; print seconds waited.
t0=$(date +%s%N); lim=${2:-300}
while :; do
  j=$(hyprctl clients -j 2>/dev/null) && echo "$j" | jq -e --arg c "$1" 'any(.[]; .class == $c and .mapped)' >/dev/null 2>&1 && break
  (( ($(date +%s%N) - t0) / 1000000000 >= lim )) && { echo "timeout"; exit 1; }
  sleep 0.2
done
echo "$(( ($(date +%s%N) - t0) / 1000000 )) ms"
