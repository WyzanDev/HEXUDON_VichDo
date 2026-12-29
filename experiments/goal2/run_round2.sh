#!/bin/sh
# Round 2: Lagrangian road-capacity pricing (subgradient) on Q10 and Q08, two step sizes each.
cd "$(dirname "$0")/../.."
Q10F=benchmarks/comparison-v1/inputs/483dd871-8ccf-402d-971b-9f17c4615a8a.json
Q10W=artifacts/research-practice-goal/q10-polish-directed.json
Q08F=benchmarks/comparison-v1/inputs/777d23b7-18c9-498d-a2b0-fb5e6bcfd0d6.json
Q08W=artifacts/research-practice-goal/q08-directed.json
P="--width 4 --iterations 90 --combinations 10 --toll 5 --seed 20261202"
O=artifacts/goal2/round2
mkdir -p $O
for a in 1.5 4; do
  .venv/bin/python experiments/goal2/lagrange_roads.py --fixture $Q10F --warm-run $Q10W --output-dir $O/q10-a$a --rounds 6 --alpha $a --rewarm -- $P > $O/q10-a$a.log 2>&1 &
  .venv/bin/python experiments/goal2/lagrange_roads.py --fixture $Q08F --warm-run $Q08W --output-dir $O/q08-a$a --rounds 6 --alpha $a --rewarm -- $P > $O/q08-a$a.log 2>&1 &
done
wait
for f in $O/*.log; do echo "== $f"; cat $f; done
