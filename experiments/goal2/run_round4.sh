#!/bin/sh
# Round 4 (counterfactual): identical cold search on maps whose roads never congest.
cd "$(dirname "$0")/../.."
O=artifacts/goal2/round4
B="--width 4 --iterations 90 --combinations 10 --seed 20261203 --toll 0"
for q in q10 q08 q07; do
  .venv/bin/python experiments/goal2/trajectory_vfa.py --fixture $O/$q-noconges.json --output $O/$q-cold-noconges.json $B > $O/$q.log 2>&1 &
done
.venv/bin/python experiments/goal2/trajectory_vfa.py --fixture benchmarks/comparison-v1/inputs/66bb1d31-0e5e-44b7-a5db-88cb20e31775.json --output $O/q07-cold-real.json $B > $O/q07-real.log 2>&1 &
wait
for f in $O/*cold*.json; do .venv/bin/python -c "import json;d=json.load(open('$f'));print('$f',d['score'],round(d['elapsed_seconds']))"; done
