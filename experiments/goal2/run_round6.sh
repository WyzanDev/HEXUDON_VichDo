#!/bin/sh
# Round 6: cold searches with the future-congestion weights scaled up (Pigouvian calibration).
cd "$(dirname "$0")/../.."
O=artifacts/goal2/round6; mkdir -p $O
B="--width 4 --iterations 90 --combinations 10 --seed 20261203 --toll 6"
for q in q10:483dd871-8ccf-402d-971b-9f17c4615a8a q08:777d23b7-18c9-498d-a2b0-fb5e6bcfd0d6; do
  name=${q%%:*}; gid=${q#*:}
  for k in 4 10; do
    .venv/bin/python experiments/goal2/trajectory_vfa.py --fixture benchmarks/comparison-v1/inputs/$gid.json \
      --output $O/$name-scale$k.json $B --burden-scale $k --congestion-scale $k > $O/$name-scale$k.log 2>&1 &
  done
done
wait
for f in $O/*.json; do .venv/bin/python -c "import json;d=json.load(open('$f'));print('$f',d['score'],round(d['elapsed_seconds']))"; done
