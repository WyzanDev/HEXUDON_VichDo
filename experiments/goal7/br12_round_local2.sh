#!/bin/bash
# Seeds 20261114-17 on the local machine (2 workers) while no Colab session is up. Phase B arms; skips finished matches.
cd /home/ubuntu/Documents/PROCON
export PLAN=$PWD/artifacts/br12-20261116/br12-plan.json OUT=$PWD/artifacts/br12-20261116/colab-round-local2 WORKERS=2
B=--native-router,--multiplayer-topup,--set,topup_floor=0.5,--mp-handoff,--history,inferred
for s in 20261114 20261115 20261116 20261117; do
  SEED=$s SUFFIX=-$s python3 experiments/goal7/pvp_screen.py "base=$B" "st1=$B,--station-weight,1" "ler=$B,--lambda-rollout" >> $OUT-B.log 2>&1
  echo "seed $s done $(date +%T)"
done
