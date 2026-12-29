#!/bin/sh
# Third loop: exact-route columns on every day (long days use a node-limited search), wider beams.
# Stops after three consecutive rounds without gain.
cd "$(dirname "$0")/../.."
PY=.venv/bin/python
R=experiments/goal3/optimize_round.py
total() { $PY -c "import json;b=json.load(open('artifacts/goal3/leaderboard.json'));print(sum(max(e['score'][2] for e in v['entries']) for v in b.values()))"; }
stale=0; last=$(total); i=17
for spec in \
  "rollout-exact|2|260|600000|--width 10 --probes 20 --iterations 140 --combinations 16 --directed-traffic 2 --toll 5" \
  "rollout-exact|1|260|1500000|--width 12 --probes 24 --iterations 150 --combinations 16 --directed-traffic 2 --toll 5" \
  "rollout-exact|2|150|3000000|--width 14 --probes 28 --iterations 160 --combinations 18 --directed-traffic 2 --toll 5" \
  "patrol|1|140|3000000|--width 10 --iterations 180 --passes 4 --profiles 3" \
  "rollout-exact|3|260|600000|--width 12 --probes 24 --iterations 150 --combinations 16 --directed-traffic 3 --toll 4" \
  "rollout-adp|2|150|2000000|--width 12 --probes 24 --iterations 160 --combinations 18 --directed-traffic 1 --toll 6" \
  "window|1|140|3000000|--iterations 140 --proposals 12 --passes 3 --handoff" \
  "rollout-exact|2|260|800000|--width 14 --probes 28 --iterations 150 --combinations 16 --directed-traffic 2 --toll 5" \
  "rollout-exact|1|150|3000000|--width 12 --probes 24 --iterations 170 --combinations 18 --directed-traffic 2 --toll 3" \
  "rollout-exact|2|260|600000|--width 10 --probes 20 --iterations 150 --combinations 16 --directed-traffic 2 --toll 7"; do
  i=$((i + 1))
  tool=$(echo "$spec" | cut -d'|' -f1); slack=$(echo "$spec" | cut -d'|' -f2)
  maxs=$(echo "$spec" | cut -d'|' -f3); nodes=$(echo "$spec" | cut -d'|' -f4); params=$(echo "$spec" | cut -d'|' -f5)
  name=loop$i-$tool
  EXACT_SLACK=$slack EXACT_MAX_STEPS=$maxs EXACT_NODES=$nodes $PY $R $name $tool --seed $((20264000 + 100 * i)) \
    --elites 3 --timeout 7200 -- $params > artifacts/goal3/$name.log 2>&1
  now=$(total)
  echo "round $i $tool slack=$slack max_steps=$maxs nodes=$nodes total $now (was $last)"
  if [ "$now" -gt "$last" ]; then stale=0; else stale=$((stale + 1)); fi
  last=$now
  [ $stale -ge 3 ] && break
done
echo "loop3 finished total $last"
