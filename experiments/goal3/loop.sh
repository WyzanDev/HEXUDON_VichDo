#!/bin/sh
# Alternate optimizers over the Practice leaderboard until three consecutive rounds add nothing.
cd "$(dirname "$0")/../.."
PY=.venv/bin/python
R=experiments/goal3/optimize_round.py
stale=0
last=$($PY -c "import json;b=json.load(open('artifacts/goal3/leaderboard.json'));print(sum(max(e['score'][2] for e in v['entries']) for v in b.values()))")
i=0
for spec in \
  "rollout-exact|--width 10 --probes 20 --iterations 140 --combinations 16 --directed-traffic 2 --toll 5" \
  "window|--iterations 90 --proposals 8 --passes 2 --handoff" \
  "patrol|--width 8 --iterations 140 --passes 3 --profiles 3" \
  "rollout-exact|--width 11 --probes 22 --iterations 150 --combinations 16 --directed-traffic 3 --toll 4" \
  "rollout|--width 10 --probes 20 --iterations 140 --combinations 16 --directed-traffic 1 --toll 6" \
  "patrol|--width 9 --iterations 160 --passes 3 --profiles 3" \
  "window|--iterations 120 --proposals 10 --passes 2 --handoff" \
  "rollout-exact|--width 12 --probes 24 --iterations 150 --combinations 18 --directed-traffic 2 --toll 5" \
  "patrol|--width 8 --iterations 160 --passes 4 --profiles 3" \
  "rollout-exact|--width 10 --probes 20 --iterations 160 --combinations 16 --directed-traffic 2 --toll 3"; do
  i=$((i + 1))
  tool=${spec%%|*}; params=${spec#*|}
  name=loop$i-$tool
  EXACT_SLACK=1 EXACT_NODES=3000000 $PY $R $name $tool --seed $((20261600 + 100 * i)) --elites 3 --timeout 3600 -- $params \
    > artifacts/goal3/$name.log 2>&1
  now=$($PY -c "import json;b=json.load(open('artifacts/goal3/leaderboard.json'));print(sum(max(e['score'][2] for e in v['entries']) for v in b.values()))")
  echo "round $i $tool total $now (was $last)"
  if [ "$now" -gt "$last" ]; then stale=0; else stale=$((stale + 1)); fi
  last=$now
  [ $stale -ge 3 ] && break
done
echo "loop finished total $last"
