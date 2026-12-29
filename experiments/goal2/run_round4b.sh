#!/bin/sh
# Round 4b: no-congestion counterfactual vs real cold search on the remaining maps (same seed/budget).
cd "$(dirname "$0")/../.."
O=artifacts/goal2/round4
B="--width 4 --iterations 90 --combinations 10 --seed 20261203 --toll 0"
for q in Q01:c57bfe4b-55ef-416f-893f-1ccaf86a8b87 Q03:ca50dfe3-0423-4c4d-be40-7520becda4cf Q04:83f54883-4731-472e-bec2-f36f161b1374 Q06:764f35b8-83d2-45f8-99ef-8561a8ceeed3 Q09:aedebf80-4659-4b77-ae06-0aa2e272baa5 Q10:483dd871-8ccf-402d-971b-9f17c4615a8a Q08:777d23b7-18c9-498d-a2b0-fb5e6bcfd0d6; do
  name=$(echo ${q%%:*} | tr Q q); gid=${q#*:}
  [ -f $O/$name-noconges.json ] && [ ! -f $O/$name-cold-noconges.json ] && .venv/bin/python experiments/goal2/trajectory_vfa.py --fixture $O/$name-noconges.json --output $O/$name-cold-noconges.json $B > $O/$name.log 2>&1 &
  [ ! -f $O/$name-cold-real.json ] && .venv/bin/python experiments/goal2/trajectory_vfa.py --fixture benchmarks/comparison-v1/inputs/$gid.json --output $O/$name-cold-real.json $B > $O/$name-real.log 2>&1 &
  [ "$name" = "q04" ] && wait
done
wait
for f in $O/*cold*.json; do .venv/bin/python -c "import json;d=json.load(open('$f'));print('$f',d['score'])"; done
