#!/bin/sh
# Controlled test: per map, a greedy chain (T=0) and an annealed chain (T=3) with identical operators.
cd "$(dirname "$0")/../.."
MIN=${MIN:-75}
for q in Q03 Q08 Q09 Q10; do
  start=$(.venv/bin/python -c "import json;print(json.load(open('artifacts/goal3/summary.json'))['rows']['$q']['best']['path'])")
  for t in 0 3; do
    EXACT_SLACK=1 EXACT_MAX_STEPS=140 EXACT_NODES=2000000 .venv/bin/python experiments/goal3/anneal.py $q \
      --start $start --temperature $t --minutes $MIN --seed $((7000 + t)) \
      --output-dir artifacts/goal3/anneal/$q-T$t > artifacts/goal3/anneal/$q-T$t.log 2>&1 &
  done
done
wait
for f in artifacts/goal3/anneal/*/summary.json; do .venv/bin/python -c "
import json;d=json.load(open('$f'));print(d['question'],'T',d['temperature'],'steps',d['steps'],d['start_score'][2],'->',d['best']['score'][2])"; done
