#!/bin/sh
# Round 3: cold full-match searches under different global road toll levels (policy comparison).
cd "$(dirname "$0")/../.."
O=artifacts/goal2/round3; mkdir -p $O
B="--width 4 --iterations 90 --combinations 10 --seed 20261203"
for q in q10:483dd871-8ccf-402d-971b-9f17c4615a8a q08:777d23b7-18c9-498d-a2b0-fb5e6bcfd0d6; do
  name=${q%%:*}; gid=${q#*:}
  for t in 0 6 14 28; do
    .venv/bin/python experiments/goal2/trajectory_vfa.py --fixture benchmarks/comparison-v1/inputs/$gid.json \
      --output $O/$name-cold-toll$t.json $B --toll $t > $O/$name-cold-toll$t.log 2>&1 &
  done
  wait
done
for f in $O/*.json; do .venv/bin/python -c "import json;d=json.load(open('$f'));print('$f',d['score'],round(d['elapsed_seconds']))"; done
