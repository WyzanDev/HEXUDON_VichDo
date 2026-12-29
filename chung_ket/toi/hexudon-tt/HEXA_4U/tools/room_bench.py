"""Run offline room E2E configurations with bounded subprocess concurrency."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import glob
import json
from pathlib import Path
import statistics
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from room.common import atomic_write_json
from tools.room_e2e import command_json, positive_seconds


def positive_integer(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("value must be positive")
    return number


def run_one(question: Path, main: list[str], cover: list[str], seed: int,
            seconds: float, destination: Path) -> dict:
    command = [sys.executable, str(ROOT / "tools" / "room_e2e.py"),
               "--question", str(question), "--main", json.dumps(main) if main else "none",
               "--cover", json.dumps(cover) if cover else "none", "--seed", str(seed),
               "--seconds", str(seconds), "--out", str(destination)]
    result = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            encoding="utf-8", errors="replace")
    if result.returncode:
        raise RuntimeError(f"E2E subprocess failed (exit {result.returncode})")
    return json.loads(destination.read_text(encoding="utf-8"))


def summarize(name: str, questions: list[Path], results: dict[tuple[int, int], dict], seeds: int) -> dict:
    rows = []
    for index, question in enumerate(questions):
        games = [results[index, seed] for seed in range(1, seeds + 1)]
        rows.append({"question": str(question),
                     **{key: statistics.mean(game["totals"][key] for game in games)
                        for key in ("daily_sum", "distinct", "servings")},
                     "cover_chosen_days": sum(game["chosen"]["cover"] for game in games)})
    return {"name": name, "questions": rows,
            "totals": {key: sum(row[key] for row in rows)
                       for key in ("daily_sum", "distinct", "servings", "cover_chosen_days")}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", nargs="+", required=True)
    parser.add_argument("--config", nargs=3, metavar=("NAME", "MAIN_JSON", "COVER_JSON"), action="append", required=True)
    parser.add_argument("--seeds", type=positive_integer, default=1)
    parser.add_argument("--parallel", type=positive_integer, default=1)
    parser.add_argument("--seconds", type=positive_seconds, default=3.0)
    parser.add_argument("--outdir", type=Path, required=True)
    args = parser.parse_args(argv)
    questions = sorted({Path(path).resolve() for pattern in args.questions for path in glob.glob(pattern)})
    if not questions:
        parser.error("no questions matched")
    configurations = []
    try:
        for name, main_json, cover_json in args.config:
            configurations.append((name, command_json(main_json), command_json(cover_json)))
    except argparse.ArgumentTypeError as exc:
        parser.error(str(exc))
    if len({name for name, _, _ in configurations}) != len(configurations):
        parser.error("configuration names must be unique")
    args.outdir.mkdir(parents=True, exist_ok=True)
    collected: list[dict] = [{} for _ in configurations]
    try:
        with ThreadPoolExecutor(max_workers=args.parallel) as pool:
            pending = {}
            for config_index, (_, main_command, cover_command) in enumerate(configurations):
                for question_index, question in enumerate(questions):
                    for seed in range(1, args.seeds + 1):
                        destination = args.outdir / f"config-{config_index}-question-{question_index}-seed-{seed}.json"
                        future = pool.submit(run_one, question, main_command, cover_command,
                                             seed, args.seconds, destination)
                        pending[future] = (config_index, question_index, seed)
            for future in as_completed(pending):
                config_index, question_index, seed = pending[future]
                collected[config_index][question_index, seed] = future.result()
    except (OSError, ValueError, RuntimeError):
        print("room_bench failed: an E2E subprocess did not produce a valid result", file=sys.stderr)
        return 1
    summaries = [summarize(name, questions, collected[index], args.seeds)
                 for index, (name, _, _) in enumerate(configurations)]
    atomic_write_json(args.outdir / "summary.json", {"seconds": args.seconds, "seeds": args.seeds, "configs": summaries})
    print("config | question | daily_sum | distinct | servings | cover days")
    for summary in summaries:
        for row in summary["questions"] + [dict(summary["totals"], question="TOTAL")]:
            print(f"{summary['name']} | {Path(row['question']).name} | {row['daily_sum']:.2f} | "
                  f"{row['distinct']:.2f} | {row['servings']:.2f} | {row['cover_chosen_days']:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
