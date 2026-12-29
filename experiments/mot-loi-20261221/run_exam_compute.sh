#!/bin/bash
# Exam-compute reference: hexthi duo (HEXA4U + M3) at 4 cores x 12x day time (~48 thread-days, the exam had 20 + 32
# threads on two machines at 1x), same ghosts as run_pair.py. Low priority on cores 0-3. Skips finished maps.
# usage: [ARM=duo|one] [SEED=N] run_exam_compute.sh [MAP ...]   (default: jp-final-1 jp-sf-3)
# ARM=one runs the one-core copy with HEX_ONE_CORE=1; output exam-compute/<map>[-one][-sN]
P=/home/ubuntu/Documents/PROCON; O=$P/artifacts/mot-loi-20261221/exam-compute; mkdir -p $O
JP=$P/experiments/jp-rules-20261218; H1=$P/experiments/khoang-cach-brainiac-20261218; VN=$P/chung_ket/maps/vn-2026
maps=("$@"); [ ${#maps[@]} -eq 0 ] && maps=(jp-final-1 jp-sf-3)
ARM=${ARM:-duo}; SEED=${SEED:-1}
ROOT=$P/versions/hexthi-jp-20261218; EXTRA=(); SUF=""
[ "$ARM" = one ] && { ROOT=$P/versions/hexthi-jp-1core-20261221; EXTRA=(--setenv HEX_ONE_CORE=1); SUF="-one"; }
[ "$SEED" != 1 ] && { EXTRA+=(--seed $SEED); SUF="$SUF-s$SEED"; }
for g in "${maps[@]}"; do
  d=$g$SUF
  [ -f $O/$d/result.json ] && continue
  case $g in
    vn-M20-G1) m=$VN/M20-G1.json; gh=$JP/ghosts/check/M20-G1.json;;
    vn-M20-*)  m=$VN/${g#vn-}.json; gh=$H1/ghosts/${g#vn-}.json;;
    *)         m=$JP/maps/$g.json; gh=$JP/ghosts/$g.json;;
  esac
  echo "$(date '+%F %T') $d start" >> $O/run.log
  nice -n 10 taskset -c 0-3 python3 -I $P/experiments/mot-loi-20261221/arena_arm.py --client-root $ROOT "${EXTRA[@]}" \
    --map $m --env ghost:$gh --out $O/$d --scale 12 --slack 5 --threads 4 > $O/$d.log 2>&1
  echo "$(date '+%F %T') $d $(tail -1 $O/$d.log)" >> $O/run.log
done
