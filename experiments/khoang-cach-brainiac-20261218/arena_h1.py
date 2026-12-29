#!/usr/bin/env python3
"""H1 step 0: the JP-rules arena (experiments/jp-rules-20261218/arena.py, unchanged and imported) playing the H1 copy
of hexthi (versions/hexthi-jp-20261218-h1), which writes every judge candidate of each day to
<run>/client_runs/*/run-*/hexa_state/h1_cands/day-XX.json (HEX_H1_DUMP=1). Same options as arena.py:

    python3 -I arena_h1.py --map MAP.json --env ghost:GHOST.json --out RUN_DIR [--scale 2] [--slack 5] [--threads 0]
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "experiments/jp-rules-20261218"))

import arena  # noqa: E402

arena.CLIENT_ROOT = ROOT / "versions/hexthi-jp-20261218-h1"
os.environ["HEX_H1_DUMP"] = "1"

if __name__ == "__main__":
    sys.exit(arena.main())
