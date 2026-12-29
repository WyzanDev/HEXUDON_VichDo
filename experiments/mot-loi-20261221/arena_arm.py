"""experiments/jp-rules-20261218/arena.py with another client copy: --client-root DIR [--setenv K=V ...] then arena's own options."""
from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "experiments/jp-rules-20261218"))

import arena  # noqa: E402

if __name__ == "__main__":
    argv = sys.argv[1:]
    i = argv.index("--client-root")
    arena.CLIENT_ROOT = Path(argv[i + 1]).resolve()
    del argv[i:i + 2]
    while "--setenv" in argv:
        j = argv.index("--setenv")
        k, v = argv[j + 1].split("=", 1)
        os.environ[k] = v
        del argv[j:j + 2]
    sys.argv = [sys.argv[0]] + argv
    sys.exit(arena.main())
