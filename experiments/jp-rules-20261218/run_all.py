"""Run the JP-rules arena on the benchmark maps one game at a time (resumable).

    python3 -I run_all.py [--out DIR] [--only NAME ...] [--scale 2] [--slack 5]

Maps: the 15 VN 10/12/2026 final maps (recorded traffic for M13/M19/M20; M15's match was cancelled, so ghosts) and
the 14 official 37th KOSEN final maps (recorded traffic for round 1 game 1 and semifinal game 1; ghosts otherwise).
Each game writes <out>/<name>/result.json; a finished game is skipped on the next call. summary.jsonl gets one row
per finished game.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
VN = ROOT / "chung_ket/maps/vn-2026"


def plan() -> list[tuple[str, Path, str]]:
    games = []
    for p in sorted(VN.glob("*.json")):
        rec = HERE / "environments" / f"vn-{p.stem}.json"
        env = f"recorded:{rec}" if rec.exists() else f"ghost:{HERE / 'ghosts' / p.name}"
        games.append((f"vn-{p.stem}", p, env))
    recorded = {"jp-r1-1": "jp-round1-match1", "jp-sf-1": "jp-semifinal-match1"}
    order = [f"jp-r1-{k}" for k in range(1, 7)] + [f"jp-rep-{k}" for k in range(1, 4)] + \
            [f"jp-sf-{k}" for k in range(1, 5)] + ["jp-final-1"]
    for name in order:
        p = HERE / "maps" / f"{name}.json"
        env = f"recorded:{HERE / 'environments' / (recorded[name] + '.json')}" if name in recorded \
            else f"ghost:{HERE / 'ghosts' / p.name}"
        games.append((name, p, env))
    return games


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=ROOT / "artifacts/jp-rules-20261218/brainiac")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--scale", type=float, default=2.0)
    ap.add_argument("--slack", type=float, default=5.0)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    for name, path, env in plan():
        if a.only and name not in a.only:
            continue
        d = a.out / name
        res = d / "result.json"
        if res.exists() and json.loads(res.read_text()).get("status") == "finished":
            continue
        print(f"{time.strftime('%H:%M:%S')} {name} ({env.split(':')[0]})", flush=True)
        subprocess.run([sys.executable, "-I", str(HERE / "arena.py"), "--map", str(path), "--env", env, "--out", str(d),
                        "--scale", str(a.scale), "--slack", str(a.slack)], check=False)
        if res.exists():
            r = json.loads(res.read_text())
            row = {"game": name, "env": env.split(":")[0], "status": r["status"], "tc1": r["tc1"], "tc2": r["tc2"],
                   "tc3": r["tc3"], "missed_selection": r["missed_selection"],
                   "invalid_days": [x["day"] for x in r["days"] if not x["valid_plan"]],
                   "rejected_posts": len(r["rejected_posts"]), "wall": r["wall_seconds"]}
            with open(a.out / "summary.jsonl", "a") as f:
                f.write(json.dumps(row) + "\n")
            print(f"{time.strftime('%H:%M:%S')}   -> {row}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
