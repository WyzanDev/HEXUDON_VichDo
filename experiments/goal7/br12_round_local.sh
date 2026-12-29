#!/bin/bash
# Single local runner, 3 workers: phase B seeds 20261118-21 (colab-round-local) then 20261114-17 (colab-round-local2).
cd /home/ubuntu/Documents/PROCON
export PLAN=$PWD/artifacts/br12-20261116/br12-plan.json WORKERS=3
B=--native-router,--multiplayer-topup,--set,topup_floor=0.5,--mp-handoff,--history,inferred
A=$PWD/artifacts/br12-20261116
for pair in "colab-round-local 20261118" "colab-round-local 20261119" "colab-round-local 20261120" "colab-round-local 20261121" \
            "colab-round-local2 20261114" "colab-round-local2 20261115" "colab-round-local2 20261116" "colab-round-local2 20261117"; do
  set -- $pair
  [ -f $A/SKIP-$2 ] && { echo "seed $2 skipped (taken by Colab)"; continue; }
  OUT=$A/$1 SEED=$2 SUFFIX=-$2 python3 experiments/goal7/pvp_screen.py "base=$B" "st1=$B,--station-weight,1" "ler=$B,--lambda-rollout" >> $A/$1-B.log 2>&1
  echo "seed $2 done $(date +%T)"
done
echo LOCAL_PHASE_B_DONE
