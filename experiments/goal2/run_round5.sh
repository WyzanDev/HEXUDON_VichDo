#!/bin/sh
# Round 5: cold Lagrangian road pricing (no archived warm trajectory), compare with round 3 cold baselines.
cd "$(dirname "$0")/../.."
O=artifacts/goal2/round5; mkdir -p $O
P="--width 4 --iterations 90 --combinations 10 --toll 6 --seed 20261203"
for a in 1.5 5; do
  .venv/bin/python experiments/goal2/lagrange_roads.py --fixture benchmarks/comparison-v1/inputs/483dd871-8ccf-402d-971b-9f17c4615a8a.json --warm-run artifacts/research-practice-goal/q10-polish-directed.json --output-dir $O/q10-a$a --rounds 5 --alpha $a --cold -- $P > $O/q10-a$a.log 2>&1 &
  .venv/bin/python experiments/goal2/lagrange_roads.py --fixture benchmarks/comparison-v1/inputs/777d23b7-18c9-498d-a2b0-fb5e6bcfd0d6.json --warm-run artifacts/research-practice-goal/q08-directed.json --output-dir $O/q08-a$a --rounds 5 --alpha $a --cold -- $P > $O/q08-a$a.log 2>&1 &
done
wait
for f in $O/*.log; do echo "== $f"; cat $f; done
