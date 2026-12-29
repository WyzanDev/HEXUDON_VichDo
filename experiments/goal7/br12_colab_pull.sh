#!/bin/bash
# Pull /content/br12/out from Colab session br12 every 15 min into artifacts/br12-20261116/colab-out; exit on ALLDONE.
DEST=/home/ubuntu/Documents/PROCON/artifacts/br12-20261116/colab-out
mkdir -p $DEST
for i in $(seq 1 40); do
  colab ssh -s br12 -- "cd /content/br12 && tar czf /content/out.tgz out batch.log" >/dev/null 2>&1
  if colab download -s br12 /content/out.tgz $DEST/out.tgz >/dev/null 2>&1; then
    tar xzf $DEST/out.tgz -C $DEST
    n=$(ls $DEST/out/*.json 2>/dev/null | grep -vc summary)
    echo "$(date +%T) pulled, $n result files; $(tail -1 $DEST/out/progress.log 2>/dev/null)"
    grep -q PHASE_B_DONE $DEST/out/progress.log 2>/dev/null && { echo PHASE_B_DONE; exit 0; }
  else
    echo "$(date +%T) pull FAILED"
  fi
  sleep 900
done
