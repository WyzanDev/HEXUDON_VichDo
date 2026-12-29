#!/usr/bin/env python3
"""Stdlib-only cover adapter; positive HEX_COVER_THREADS overrides day --threads."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shlex
import subprocess
import sys
from typing import Any


SOLVER_DIR = Path(__file__).resolve().parent
DEFAULT_EXE = SOLVER_DIR / "cover.exe"
DEFAULT_MEMORY = SOLVER_DIR.parent / "memory"


def memory_directory(value: str | None = None) -> Path:
    if value is not None:
        return Path(value).expanduser().resolve()
    path = Path(os.environ.get("HEX_ROOM_MEMORY", str(DEFAULT_MEMORY))).expanduser()
    if not path.is_absolute():
        path = SOLVER_DIR.parent / path
    return path.resolve()


def lower_priority() -> None:
    try:
        os.nice(5)
    except OSError:
        pass


def integer(value: Any, name: str, minimum: int | None = None) -> int:
    if type(value) is not int or (minimum is not None and value < minimum):
        raise ValueError(f"invalid {name}")
    return value


def state_parts(state: Any) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    if not isinstance(state, dict) or not isinstance(state.get("game_id"), str):
        raise ValueError("state must contain a string game_id")
    responses = state.get("responses")
    if not isinstance(responses, dict) or not isinstance(responses.get("config"), dict):
        raise ValueError("invalid responses")
    config = responses["config"].get("data")
    day_response = responses.get("day")
    day = day_response.get("data") if isinstance(day_response, dict) else None
    if not isinstance(config, dict):
        raise ValueError("invalid config data")
    if day is None:
        day = {}
    if not isinstance(day, dict):
        raise ValueError("invalid day data")
    return state["game_id"], config, day


def choose_types(config: dict[str, Any]) -> list[int]:
    width = integer(config["map"]["width"], "map width", 1)
    height = integer(config["map"]["height"], "map height", 1)
    agents = config["agents"]
    if not isinstance(agents, list):
        raise ValueError("invalid initial agents")
    positions = []
    for agent in agents:
        pos = integer(agent["pos"] if isinstance(agent, dict) else agent, "agent position", 0)
        if pos >= width * height:
            raise ValueError("invalid agent position")
        row, col = divmod(pos, width)
        positions.append((col - (row + 1) // 2, row))
    steps = [integer(value, "day step count", 1) for value in config["daySteps"]]
    fuel = integer(config["fuelLimits"], "fuel limit", 0)
    result = [0] * len(agents)
    if len(agents) >= 2 and fuel < 2 * sum(steps):
        def distance_sum(index: int) -> int:
            q, r = positions[index]
            return sum(max(abs(q - oq), abs(r - other_r), abs(q - oq + r - other_r))
                       for oq, other_r in positions)

        result[min(range(len(agents)), key=distance_sum)] = 1
    return result


def collected_before(memory: Path, game_id: str, day: int) -> list[int]:
    """Treat an untrusted/missing history as empty, never as a solver failure."""
    key = hashlib.sha256(game_id.encode("utf-8")).hexdigest()[:16]
    try:
        history = json.loads((memory / f"game-{key}.json").read_text(encoding="utf-8"))
        if (not isinstance(history, dict) or type(history.get("version")) is not int or history.get("version") != 1
                or history.get("game_id") != game_id or not isinstance(history.get("days"), dict)):
            return []
        brands: set[int] = set()
        for key_day, record in history["days"].items():
            number = int(key_day)
            if number < 0 or str(number) != key_day or not isinstance(record, dict):
                return []
            if record.get("sent") == "rejected":
                continue
            values = record.get("brands")
            if not isinstance(values, list) or any(type(value) is not int for value in values):
                return []
            if number < day:
                brands.update(values)
        return sorted(brands)
    except (OSError, ValueError, TypeError, OverflowError):
        return []


def text_input(state: Any, args: argparse.Namespace) -> tuple[str, Any, int]:
    game_id, config, today = state_parts(state)
    height = integer(config["map"]["height"], "map height", 1)
    width = integer(config["map"]["width"], "map width", 1)
    rows = config["map"]["cells"]
    if (not isinstance(rows, list) or len(rows) != height
            or any(not isinstance(row, list) or len(row) != width for row in rows)):
        raise ValueError("invalid map cells")
    cells = [integer(value, "terrain", 0) for row in rows for value in row]
    if any(value > 3 for value in cells):
        raise ValueError("invalid terrain")
    fuel = integer(config["fuelLimits"], "fuel limit", 0)
    steps = [integer(value, "day step count", 1) for value in config["daySteps"]]
    day = integer(today["day"], "day", 0)
    if day >= len(steps):
        raise ValueError("day is outside daySteps")
    lines = ["COVER1", f"{height} {width}", " ".join(map(str, cells)), str(fuel),
             f"{len(steps)} " + " ".join(map(str, steps))]

    def position(value: Any) -> int:
        pos = integer(value, "position", 0)
        if pos >= len(cells):
            raise ValueError("invalid position")
        return pos

    spots = config["spots"]
    lines.append(str(len(spots)))
    for spot in spots:
        lines.append(f"{position(spot['pos'])} {integer(spot['brand'], 'brand')} "
                     f"{integer(spot['stocks'], 'spot stock')}")
    agents = today["agents"]
    lines.append(str(len(agents)))
    for agent in agents:
        kind = integer(agent.get("kind", agent.get("type")), "agent kind", 0)
        if kind not in (0, 1):
            raise ValueError("invalid agent kind")
        lines.append(f"{kind} {position(agent['pos'])} {integer(agent['fuel'], 'agent fuel', 0)}")
    busy = integer(config["busyThreshold"], "busy threshold", 0)
    jammed = integer(config["jammedThreshold"], "jammed threshold", 0)
    lines.extend((f"DAY {day}", f"THRESH {busy} {jammed}"))
    roads = {}
    for road in today.get("traffics", []):
        pos = position(road["pos"])
        status = integer(road["status"], "road status", 0)
        if status > 2:
            raise ValueError("invalid road status")
        if cells[pos] == 1:
            roads[pos] = status
    lines.append(f"ROADS {len(roads)} " + " ".join(f"{pos} {status}" for pos, status in sorted(roads.items())))
    memory = memory_directory(args.memory)
    brands = collected_before(memory, game_id, day)
    lines.append(f"COLLECTED {len(brands)} " + " ".join(map(str, brands)))
    lines.append(f"PARAMS {args.seconds} {args.threads} {args.horizon} {args.seed} {args.look_floor}")
    key = hashlib.sha256(game_id.encode("utf-8")).hexdigest()[:16]
    warm = memory / f"cover-{key}.txt"
    if "\n" in str(warm) or "\r" in str(warm):
        raise ValueError("invalid memory directory")
    memory.mkdir(parents=True, exist_ok=True)
    lines.append(f"WARM {warm}")
    return "\n".join(lines) + "\n", game_id, day


def build(args: argparse.Namespace) -> int:
    command = [args.cxx, "-O2", "-std=c++17", "-static", "-pthread",
               str(SOLVER_DIR / "cover" / "cover.cpp"), "-o", str(DEFAULT_EXE)]
    print(subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command), flush=True)
    try:
        result = subprocess.run(command, check=False)
    except OSError:
        print("cover: compiler could not be started", file=sys.stderr)
        print("cover build failed (compiler could not be started)", flush=True)
        return 1
    print(f"cover build {'succeeded' if result.returncode == 0 else 'failed'} (exit {result.returncode})", flush=True)
    return result.returncode


def run_day(state: Any, args: argparse.Namespace) -> int:
    executable = Path(args.exe).expanduser().resolve()
    if not executable.is_file():
        print("cover: executable is missing; run cover.py build first", file=sys.stderr)
        return 1
    payload, game_id, day = text_input(state, args)
    priority = ({"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS} if os.name == "nt"
                else {"preexec_fn": lower_priority})
    process = subprocess.Popen([str(executable)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               text=True, encoding="utf-8", bufsize=1, **priority)
    try:
        assert process.stdin is not None and process.stdout is not None
        process.stdin.write(payload)
        process.stdin.close()
        for line in process.stdout:
            try:
                candidate = json.loads(line)
                actions = candidate["actions"]
                if (not isinstance(actions, list) or any(not isinstance(route, list)
                        or any(type(action) is not int for action in route) for route in actions)):
                    raise ValueError("invalid actions")
            except (ValueError, TypeError, KeyError):
                print("cover: ignored malformed executable output", file=sys.stderr)
                continue
            print(json.dumps({"game_id": game_id, "day": day, "actions": actions}, separators=(",", ":")), flush=True)
        return process.wait()
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait()
        if process.stdin is not None and not process.stdin.closed:
            process.stdin.close()
        if process.stdout is not None:
            process.stdout.close()


def positive_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("must be a positive finite number")
    return number


def positive_int(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Resolve CLI arguments, preferring a valid positive HEX_COVER_THREADS for day."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    builder = commands.add_parser("build", help="compile the C++ solver")
    builder.add_argument("--cxx", default="g++")
    commands.add_parser("types", help="choose patrol/refueler kinds")
    day = commands.add_parser("day", help="stream improving one-day action plans")
    day.add_argument("--seconds", type=positive_float, default=14)
    day.add_argument("--threads", type=positive_int, default=max(1, (os.cpu_count() or 2) // 2))
    day.add_argument("--horizon", type=positive_int, default=3)
    day.add_argument("--seed", type=int, default=1)
    day.add_argument("--memory", default=None)
    day.add_argument("--look-floor", type=int, choices=(0, 1, 2), default=1)
    day.add_argument("--exe", default=str(DEFAULT_EXE))
    args = parser.parse_args(argv)
    if args.command == "day":
        try:
            threads = positive_int(os.environ.get("HEX_COVER_THREADS", ""))
        except (ValueError, argparse.ArgumentTypeError):
            pass
        else:
            args.threads = threads
    return args


def main() -> int:
    args = parse_args()
    try:
        if args.command == "build":
            return build(args)
        state = json.load(sys.stdin)
        if args.command == "types":
            game_id, config, _ = state_parts(state)
            print(json.dumps({"game_id": game_id, "types": choose_types(config)}, separators=(",", ":")), flush=True)
            return 0
        return run_day(state, args)
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        # Never echo state values: snapshots can contain credentials or private data.
        print("cover: invalid input or solver I/O failure", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
