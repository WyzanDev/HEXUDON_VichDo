"""Offline evaluation of one config on every distinct fixture: comparison-v1 (16) and maps-20261114 (13).

Usage: WORKERS=6 [FILTER=1114-prac] [EVAL_SEED=20261111] .venv/bin/python experiments/goal5/eval_all.py <run-name> [config]

Each fixture is played from day 0 with the normal CLI planner (own-team traffic forecast). The report lists
the official score, the type-day ceiling (distinct brands x days), the days that miss coverage with the
missing brands, and planning + validation time against daySeconds - 3 s. Concurrent runs share the CPU,
so timing here is indicative only; solo runs are needed for deadline claims.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hexudon.core.models import Board  # noqa: E402

SETS = {"v1": ("configs/games.json", "benchmarks/comparison-v1/inputs"),
        "1114": ("benchmarks/maps-20261114/games.json", "benchmarks/maps-20261114/inputs")}
if os.environ.get("HOLDOUT"):  # sealed perturbed fixtures: final transfer checks only, never for tuning
    SETS = {"hold": ("benchmarks/holdout-20261115/games.json", "benchmarks/holdout-20261115/inputs")}


def fixtures():
    seen = set()
    for tag, (games_file, inputs) in SETS.items():
        games = json.loads((ROOT / games_file).read_text())
        for group in ("practice", "mock_test"):
            for question, gid in games.get(group, {}).items():
                path = ROOT / inputs / f"{gid}.json"
                digest = path.read_bytes()
                if digest in seen:  # V1 Practice Q02 is the same fixture as Q01
                    continue
                seen.add(digest)
                yield f"{tag}-{group[:4]}-{question}", gid, path


def run(config, label, gid, board_path, name):
    seed = os.environ.get("EVAL_SEED")
    cmd = [sys.executable, "-m", "hexudon", "--config", str(ROOT / config), *(["--seed", seed] if seed else []),
           "--game-id", gid, "offline",
           "--board", str(board_path), "--run-name", name]
    done = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if done.returncode:
        return {"label": label, "gid": gid, "error": done.stderr[-500:]}
    path = max((ROOT / "runs" / gid).glob(name + "*"), key=lambda p: p.stat().st_mtime)
    data = json.loads((path / "result.json").read_text())
    config_json = json.loads(board_path.read_text())
    board = Board.from_json(config_json)
    brands = len({spot.brand for spot in board.spots.values()})
    budgets = config_json["daySeconds"]
    days = []
    for row, budget in zip(data["rows"], budgets):
        result, runtime = row["result"], row["runtime"]
        seconds = runtime["planning_seconds"] + (runtime.get("validation_seconds") or 0)
        days.append({"day": row["day"], "steps": board.day_steps[row["day"]], "types": result["daily_types"],
                     "missing": result["missing_brands"], "parts": result["parts_today"],
                     "seconds": round(seconds, 2), "budget": budget - 3})
    return {"label": label, "gid": gid, "run": str(path.relative_to(ROOT)), "final": data["final"],
            "brands": brands, "days_count": len(board.day_steps), "players": board.players,
            "agent_types": data.get("agent_types"), "days": days}


def main():
    name = sys.argv[1]
    config = sys.argv[2] if len(sys.argv) > 2 else "config.json"
    only = os.environ.get('FILTER', '')
    jobs = [job for job in fixtures() if only in job[0]]
    with ThreadPoolExecutor(int(os.environ.get("WORKERS", "6"))) as pool:
        futures = [pool.submit(run, config, label, gid, path, name) for label, gid, path in jobs]
        results = []
        for future in futures:
            results.append(future.result())
            r = results[-1]
            print(r["label"], r.get("final") or r.get("error"), flush=True)
    out = ROOT / "artifacts" / "goal5" / f"{name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"config": config, "results": results}, indent=1))
    print("saved", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
