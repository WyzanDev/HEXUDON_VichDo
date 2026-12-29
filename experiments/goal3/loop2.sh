#!/bin/sh
# Second loop: mostly exact-column rollouts with fresh seeds; stop after three rounds without gain.
cd "$(dirname "$0")/../.."
PY=.venv/bin/python
R=experiments/goal3/optimize_round.py
total() { $PY -c "import json;b=json.load(open('artifacts/goal3/leaderboard.json'));print(sum(max(e['score'][2] for e in v['entries']) for v in b.values()))"; }
stale=0; last=$(total); i=10
for spec in \
  "rollout-exact|2|150|--width 12 --probes 24 --iterations 150 --combinations 16 --directed-traffic 2 --toll 5" \
  "rollout-exact|1|140|--width 10 --probes 20 --iterations 160 --combinations 18 --directed-traffic 3 --toll 4" \
  "patrol|1|140|--width 8 --iterations 160 --passes 3 --profiles 3" \
  "rollout-exact|2|150|--width 11 --probes 22 --iterations 150 --combinations 16 --directed-traffic 2 --toll 6" \
  "rollout-exact|1|140|--width 12 --probes 24 --iterations 140 --combinations 16 --directed-traffic 1 --toll 5" \
  "patrol|1|140|--width 9 --iterations 140 --passes 3 --profiles 3" \
  "rollout-exact|2|150|--width 13 --probes 26 --iterations 150 --combinations 16 --directed-traffic 2 --toll 5" \
  "rollout-exact|1|140|--width 10 --probes 20 --iterations 150 --combinations 16 --directed-traffic 2 --toll 3" \
  "window|1|140|--iterations 120 --proposals 10 --passes 2 --handoff" \
  "rollout-exact|2|150|--width 12 --probes 24 --iterations 160 --combinations 18 --directed-traffic 2 --toll 5"; do
  i=$((i + 1))
  tool=$(echo "$spec" | cut -d'|' -f1); slack=$(echo "$spec" | cut -d'|' -f2)
  maxs=$(echo "$spec" | cut -d'|' -f3); params=$(echo "$spec" | cut -d'|' -f4)
  name=loop$i-$tool
  EXACT_SLACK=$slack EXACT_MAX_STEPS=$maxs EXACT_NODES=3000000 $PY $R $name $tool --seed $((20263000 + 100 * i)) \
    --elites 3 --timeout 4200 -- $params > artifacts/goal3/$name.log 2>&1
  now=$(total)
  echo "round $i $tool slack=$slack total $now (was $last)"
  if [ "$now" -gt "$last" ]; then stale=0; else stale=$((stale + 1)); fi
  last=$now
  [ $stale -ge 3 ] && break
done
echo "loop2 finished total $last"
