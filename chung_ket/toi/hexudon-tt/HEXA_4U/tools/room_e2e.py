"""Exercise the real room solver selector over an entirely offline game.

Only synthetic snapshots enter the room pipeline. Answers and planner memory
live in a fresh temporary directory; no room config or saved state is read.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import math
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from hexudon_cli import replay
from hexudon_cli.core.day import simulate_day
from hexudon_cli.errors import CliError
from room import sol, send
from room.common import atomic_write_json
from room.gamelog import load_game_log


def command_json(value: str) -> list[str]:
    """Read an argv array without invoking a shell."""
    if value.lower() == "none":
        return []
    try:
        command = json.loads(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("command must be a JSON argv array or none") from exc
    if not isinstance(command, list) or not command or any(not isinstance(x, str) or not x for x in command):
        raise argparse.ArgumentTypeError("command must be a nonempty JSON array of strings")
    return command


def positive_seconds(value: str) -> float:
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("seconds must be finite and positive")
    return seconds


def static_config(question: dict) -> tuple[dict, list[int]]:
    """Copy API configuration fields, excluding teams and any unrelated data."""
    required = ("map", "spots", "daySteps", "fuelLimits", "busyThreshold", "jammedThreshold")
    config = {key: question[key] for key in required}
    for key in ("startsAt", "daySeconds", "players", "agent_selection_time_limit"):
        if key in question:
            config[key] = question[key]
    positions = question["teams"][0]["agents"]
    if not isinstance(positions, list) or any(type(p) is not int for p in positions):
        raise ValueError("teams[0].agents must be a list of positions")
    config["agents"] = question.get("agents", list(positions))
    return config, list(positions)


def snapshot(config: dict, game_id: str, day: int, positions: list[int],
             fuels: list[int], types: list[int], roads: dict[int, int]) -> dict:
    steps = config["daySteps"][day] if day >= 0 else 0
    agents = [{"kind": k, "type": k, "pos": p, "fuel": f}
              for k, p, f in zip(types, positions, fuels)]
    docs = {
        "config": config,
        "board": dict(config, game_id=game_id, is_practice=True, no_reset=False),
        "day": {"day": day, "steps": steps, "agents": agents, "endsAt": 0,
                "traffics": [{"pos": p, "status": status} for p, status in sorted(roads.items())]},
        "state": {"status": "running" if day >= 0 else "selecting_agents", "day": day,
                  "day_deadline_in": 0, "steps_today": steps},
    }
    return {"schema_version": "hexudon.snapshot/v1", "game_id": game_id,
            "complete_for_submit": True,
            "responses": {name: {"ok": True, "status": 200, "data": data, "error": None}
                          for name, data in docs.items()}}


def isolated_command(command: list[str], memory: Path, *, cover: bool = False, seed: int = 0) -> list[str]:
    command = list(command)
    if not command:
        return command
    adapters = {Path(part).name.lower() for part in command}
    if adapters & {"tiepsuc.py", "cover.py"}:
        isolated = []
        skip = False
        for part in command:
            if skip:
                skip = False
            elif part == "--memory":
                skip = True
            elif not part.startswith("--memory="):
                isolated.append(part)
        command = isolated
        command += ["--memory", str(memory)]
    if cover:
        command += ["--seed", str(seed)]
    return command


def types_command(command: list[str]) -> list[str]:
    """Change the phase, removing the bundled adapters' day-only options."""
    command = list(command)
    if "day" in command:
        index = command.index("day")
        command[index] = "types"
    elif "types" not in command:
        command.append("types")
    if not ({Path(part).name.lower() for part in command} & {"tiepsuc.py", "cover.py"}):
        return command
    day_only = {"--memory", "--tiers", "--seconds", "--threads", "--horizon", "--seed",
                "--look-floor", "--exe"}
    result = []
    skip = False
    for part in command:
        if skip:
            skip = False
            continue
        if part in day_only:
            skip = True
        elif part.split("=", 1)[0] not in day_only:
            result.append(part)
    return result


def run_phase(cfg: dict, state: dict, answer_dir: Path, memory: Path, seconds: float) -> str:
    answer_dir.mkdir(parents=True, exist_ok=True)
    capture = io.StringIO()
    raw = json.dumps(state, separators=(",", ":")).encode("utf-8")
    with contextlib.redirect_stdout(capture):
        sol.solve_phase(cfg, state, raw, answer_dir, time.monotonic() + seconds, memory)
    return capture.getvalue()


def chosen_answer(cfg: dict, state: dict, directory: Path) -> tuple[str, dict]:
    for filename in ("answer.json", "backup.json"):
        path = directory / filename
        if path.is_file() and send.validate_file(cfg, state, path)[0]:
            return filename, json.loads(path.read_text(encoding="utf-8"))
    raise ValueError("room selector produced no valid answer")


def candidate_brands(cfg: dict, state: dict, directory: Path, name: str) -> int | None:
    path = directory / name
    if not path.is_file():
        return None
    ok, _, summary = send.validate_file(cfg, state, path)
    return summary.get("brands") if ok else None


def run_game(question_path: Path, seconds: float, main: list[str], cover: list[str],
             backup: list[str], types_arg: str, seed: int) -> dict:
    question = json.loads(question_path.read_text(encoding="utf-8-sig"))
    config, positions = static_config(question)
    game_id = f"e2e-{question_path.stem}-{seed}"
    count = len(positions)
    if not 3 <= count <= 8:
        raise ValueError("team must have 3..8 agents")
    log: list[dict] = []
    all_brands: set[int] = set()
    chosen = {"main": 0, "cover": 0, "backup": 0}
    prior: list[dict[int, int]] = []
    with tempfile.TemporaryDirectory(prefix="hexudon-room-e2e-") as temporary:
        temp = Path(temporary)
        memory = temp / "memory"
        memory.mkdir()
        cfg = {"game_id": game_id, "solve_seconds": seconds, "solvers": {
            "day_main": isolated_command(main, memory),
            "day_cover": isolated_command(cover, memory, cover=True, seed=seed),
            "day_backup": isolated_command(backup, memory),
        }}
        types_stdout = ""
        if types_arg == "auto":
            preferred = main or cover
            if preferred:
                cfg["solvers"].update(types_main=types_command(preferred),
                                      types_backup=["python", "solver/fallback.py", "types"])
                state = snapshot(config, game_id, -1, positions, [config["fuelLimits"]] * count, [0] * count, {})
                types_dir = temp / "types"
                types_stdout = run_phase(cfg, state, types_dir, memory, seconds)
                _, answer = chosen_answer(cfg, state, types_dir)
                types = answer["types"]
            else:
                types = [1] + [0] * (count - 1)
        else:
            types = json.loads(types_arg)
        if (not isinstance(types, list) or len(types) != count
                or any(type(kind) is not int or kind not in (0, 1) for kind in types)):
            raise ValueError("types must contain one 0/1 per agent")
        fuels = [config["fuelLimits"] if kind == 0 else 0 for kind in types]
        cells = config["map"]["cells"]
        flat = [cell for row in cells for cell in row] if cells and isinstance(cells[0], list) else cells
        for day, steps in enumerate(config["daySteps"]):
            roads = {}
            for pos, cell in enumerate(flat):
                if cell == 1:
                    stay = sum(history.get(pos, 0) for history in prior[-2:])
                    roads[pos] = (0 if day == 0 or stay < config["busyThreshold"] else
                                  1 if stay < config["jammedThreshold"] else 2)
            state = snapshot(config, game_id, day, positions, fuels, types, roads)
            normalized = replay.normalize(state)
            directory = temp / f"day-{day}"
            started = time.monotonic()
            stdout = run_phase(cfg, state, directory, memory, seconds)
            filename, answer = chosen_answer(cfg, state, directory)
            result = simulate_day(normalized["board"], normalized["day_state"], answer["actions"])
            wall = time.monotonic() - started
            send.record_sent_day(cfg, state, answer, filename, "ok", memory)
            record = load_game_log(memory, game_id)["days"].get(str(day), {})
            source = record.get("source", "backup" if filename == "backup.json" else "main")
            if source not in chosen:
                raise ValueError("invalid selected source in game log")
            chosen[source] += 1
            entry = {"day": day, "steps": steps, "file": filename.removesuffix(".json"), "source": source,
                     "brands": len(result["brands"]), "servings": result["servings"],
                     "main_brands": candidate_brands(cfg, state, directory, "main.json"),
                     "cover_brands": candidate_brands(cfg, state, directory, "cover.json"),
                     "wall": wall, "stdout": (types_stdout if day == 0 else "") + stdout}
            log.append(entry)
            print(json.dumps({key: value for key, value in entry.items() if key != "stdout"},
                             separators=(",", ":")), file=sys.stderr, flush=True)
            positions, fuels = result["positions"], result["fuels"]
            prior.append(result["road_stay"])
            all_brands.update(result["brands"])
    return {"question": str(question_path), "seconds": seconds, "types": types, "log": log,
            "totals": {"distinct": len(all_brands), "daily_sum": sum(row["brands"] for row in log),
                       "servings": sum(row["servings"] for row in log)}, "chosen": chosen}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--question", required=True, type=Path)
    parser.add_argument("--seconds", type=positive_seconds, default=3.0)
    parser.add_argument("--main", type=command_json, default=[])
    parser.add_argument("--cover", type=command_json, default=[])
    parser.add_argument("--backup", type=command_json, default=["python", "solver/fallback.py", "day"])
    parser.add_argument("--types", default="auto")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        result = run_game(args.question, args.seconds, args.main, args.cover, args.backup, args.types, args.seed)
        atomic_write_json(args.out, result)
    except (OSError, ValueError, KeyError, TypeError, IndexError, CliError) as exc:
        # Exception text can originate in a supplied question. Do not echo it.
        print(f"room_e2e failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    print(json.dumps({"question": args.question.name, **result["totals"], "chosen": result["chosen"]},
                     separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
