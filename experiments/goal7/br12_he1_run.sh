#!/bin/bash
# Goal H-E1 batch: arm ler (lambda rollout) then he2 (handoff unlocked), 12 BR12 maps x 4 seeds, 3 workers.
cd /home/ubuntu/Documents/PROCON
export PLAN=$PWD/artifacts/br12-20261116/br12-plan.json OUT=$PWD/artifacts/br12-20261116/screen WORKERS=3
B=--native-router,--multiplayer-topup,--set,topup_floor=0.5,--mp-handoff,--history,inferred
ONLY=m10 SEED=20261108 SUFFIX=-chk python3 experiments/goal7/pvp_screen.py base=$B > $OUT/he1-chk.log 2>&1
for arm in "ler=$B,--lambda-rollout" "he2=$B,--set,handoff_when_guarded=true,--set,handoff_any_length=true,--set,handoff_slack=3,--set,handoff_steps=1000"; do
  name=${arm%%=*}
  SEED=20261108 SUFFIX= python3 experiments/goal7/pvp_screen.py "$arm" > $OUT/he1-$name-s0.log 2>&1
  for s in 20261111 20261112 20261113; do
    SEED=$s SUFFIX=-$s python3 experiments/goal7/pvp_screen.py "$arm" > $OUT/he1-$name-$s.log 2>&1
  done
done
echo DONE
