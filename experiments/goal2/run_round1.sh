#!/bin/sh
# Round 1: control vs exact next-day value (VFA) on the two most congested maps, same seed/budget.
cd "$(dirname "$0")/../.."
Q10F=benchmarks/comparison-v1/inputs/483dd871-8ccf-402d-971b-9f17c4615a8a.json
Q10W=artifacts/research-practice-goal/q10-polish-directed.json
Q08F=benchmarks/comparison-v1/inputs/777d23b7-18c9-498d-a2b0-fb5e6bcfd0d6.json
Q08W=artifacts/research-practice-goal/q08-directed.json
P="--width 4 --iterations 90 --combinations 10 --toll 5 --seed 20261201"
O=artifacts/goal2/round1
mkdir -p $O
.venv/bin/python experiments/goal2/trajectory_vfa.py --fixture $Q10F --warm-run $Q10W --output $O/q10-control.json $P > $O/q10-control.log 2>&1 &
.venv/bin/python experiments/goal2/trajectory_vfa.py --fixture $Q10F --warm-run $Q10W --output $O/q10-vfa.json $P --vfa artifacts/goal2/vfa-q10.json > $O/q10-vfa.log 2>&1 &
.venv/bin/python experiments/goal2/trajectory_vfa.py --fixture $Q08F --warm-run $Q08W --output $O/q08-control.json $P > $O/q08-control.log 2>&1 &
.venv/bin/python experiments/goal2/trajectory_vfa.py --fixture $Q08F --warm-run $Q08W --output $O/q08-vfa.json $P --vfa artifacts/goal2/vfa-q08.json > $O/q08-vfa.log 2>&1 &
wait
for f in $O/*.log; do echo "$f: $(tail -n 1 $f | cut -c1-80)"; done
