#!/bin/bash
# Move H-MC outputs written under the workspace cwd (relative-path bug in the first run) to the real out dir.
SRC=/home/ubuntu/Documents/PROCON/experiments/goal7/pvp-workspace/artifacts/holdout-lab/mc/out
DST=/home/ubuntu/Documents/PROCON/artifacts/holdout-lab/mc/out
for f in $SRC/*.partial.json; do
  [ -e "$f" ] || continue
  tag=$(basename "$f" .partial.json)
  if python3 -c "import json,sys; sys.exit(0 if json.load(open('$f')).get('complete_match') else 1)" 2>/dev/null; then
    mv "$f" "$DST/$tag.json"; mv "$SRC/$tag.jsonl" "$DST/$tag.jsonl"; echo "moved $tag"
  fi
done
