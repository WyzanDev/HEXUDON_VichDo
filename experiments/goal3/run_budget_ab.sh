#!/bin/sh
# Cold A/B: road-budget regime vs the normal regime, same seed and search budget, all maps.
cd "$(dirname "$0")/../.."
O=artifacts/goal3/budget-ab; mkdir -p $O
P="--width 5 --iterations 100 --combinations 12 --toll 5 --seed 20266001"
for q in Q01 Q03 Q04 Q06 Q07 Q08 Q09 Q10; do
  gid=$(.venv/bin/python -c "import json;print(json.load(open('configs/games.json'))['practice']['$q'])")
  for mode in budget normal; do
    flag=""; [ $mode = budget ] && flag="--budget"
    EXACT_SLACK=1 EXACT_MAX_STEPS=140 EXACT_NODES=2000000 .venv/bin/python experiments/goal3/traj4.py \
      --fixture benchmarks/comparison-v1/inputs/$gid.json --output $O/$q-$mode.json $P $flag > $O/$q-$mode.log 2>&1 &
  done
done
wait
for q in Q01 Q03 Q04 Q06 Q07 Q08 Q09 Q10; do
  echo "$q budget=$(.venv/bin/python -c "import json;print(json.load(open('$O/$q-budget.json'))['score'][2])") normal=$(.venv/bin/python -c "import json;print(json.load(open('$O/$q-normal.json'))['score'][2])")"
done
