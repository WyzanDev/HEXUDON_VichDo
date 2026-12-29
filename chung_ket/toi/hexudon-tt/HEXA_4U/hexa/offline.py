"""Play a whole game locally with the shared rule simulator (src/hexudon_cli/core/day.py).

Only our own team exists offline, so road traffic is our own stays divided by
`players` - exact for BTC practice boards (players = 1). Stays follow the BTC
server's counting (Game.server_stays), not the shared replay's road_stay.

    python -m hexa.offline --question .local/questions/m28_Q1.json --seconds 5
    python -m hexa2.offline --question .local/questions/m28_Q1.json --seconds 5
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from hexudon_cli.core.day import Board, DayState, Spot, simulate_day  # noqa: E402

from . import solver  # noqa: E402
from .game import STATUS_NAMES, Game  # noqa: E402
from .traffic import others_scenario  # noqa: E402


def load_question(path: str) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if "question_data" in data:
        data = json.loads(data["question_data"]) if isinstance(data["question_data"], str) else data["question_data"]
    if "config" in data and "map" not in data:
        data = data["config"].get("data", data["config"])
    return data


def play(game: Game, seconds: float, types_seconds: float, threads: int, seed: int, log=None,
         fixed_types: list[int] | None = None, types_mode: int = 1, engine=None, *, quiet: bool = False,
         deadline: float | None = None, days: int | None = None) -> dict:
    """Play `days` days (default: the whole game). `quiet` drops the per-day lines on stderr; past `deadline`
    (time.perf_counter()) no further day starts and TimeoutError is raised."""
    eng = solver.get_engine(engine)
    board = Board(game.height, game.width, tuple(game.cells),
                  tuple(Spot(s["brand"], s["pos"], s["stocks"]) for s in game.spots),
                  game.fuel_limit, tuple(game.day_steps))
    n = len(game.agents)
    positions = list(game.agents)
    fuels = [game.fuel_limit] * n
    stays: list[dict[int, float]] = []
    history: set[int] = set()
    report = {"days": [], "types": None}
    if fixed_types is None:
        from .fleet import choose_types   # fleet replays games through this module
        pick = choose_types(game, types_seconds, threads, seed, engine=eng, types_mode=types_mode, log=log)
        types = pick["types"]
        report["fleets"] = pick["fleets"]
    else:
        types = list(fixed_types)
    report["types"] = types
    warm = None
    for day in range(game.days if days is None else min(days, game.days)):
        timeout = seconds + solver.GRACE
        if deadline is not None:
            left = deadline - time.perf_counter()
            if left <= 0:
                raise TimeoutError(f"day {day} would start after the deadline")
            timeout = min(timeout, left + 2)
        prev1 = stays[day - 1] if day >= 1 else {}
        prev2 = stays[day - 2] if day >= 2 else {}
        statuses = game.statuses_from_stays(prev1, prev2)
        n_window = min(eng.window(), game.days - day)
        others = others_scenario(game, day, statuses, prev1, prev2, n_window, seed * 1000 + day)
        inp = solver.build_input(game, mode=0, day=day, types=types, positions=positions, fuels=fuels,
                                 statuses=statuses, our_prev=prev1, others=others, history_brands=history,
                                 seconds=seconds, threads=threads, seed=seed + day, warm=warm, engine=eng)
        t0 = time.time()
        res = solver.run(inp, n, timeout=timeout, log=log, engine=eng)
        state = DayState(day, game.day_steps[day], tuple(positions), tuple(fuels), tuple(types),
                         {c: STATUS_NAMES[statuses[c]] for c in game.roads})
        out = simulate_day(board, state, res["actions"])
        day_stays = game.server_stays(positions, res["actions"], statuses, game.day_steps[day])
        if res["cut"] and not quiet:
            print(f"  ! day {day}: solver cut short ({res['cut']}), its last plan is used", file=sys.stderr)
        claimed = res["days"][0]
        if (claimed["brands"], claimed["servings"]) != (len(out["brands"]), out["servings"]):
            print(f"  ! day {day}: solver claims {claimed} but replay gives brands {len(out['brands'])} "
                  f"servings {out['servings']}", file=sys.stderr)
        positions, fuels = list(out["positions"]), list(out["fuels"])
        stays.append({int(c): float(v) for c, v in day_stays.items()})
        history |= set(out["brands"])
        warm = solver.warm_from_routes(res["routes"])
        report["days"].append({"day": day, "brands": len(out["brands"]), "servings": out["servings"],
                               "window": res["days"], "wall": round(time.time() - t0, 2), "cut": res["cut"],
                               "fuels": [f for f, t in zip(fuels, types) if t == 0]})
        if quiet:
            continue
        print(f"  day {day}: brands {len(out['brands'])}/{len(set(s['brand'] for s in game.spots))} "
              f"servings {out['servings']} window {[d['brands'] for d in res['days']]} "
              f"fuel {[f for f, t in zip(fuels, types) if t == 0]} ({time.time() - t0:.1f}s)", file=sys.stderr)
    report["c1"] = len(history)
    report["c2"] = sum(d["brands"] for d in report["days"])
    report["c3"] = sum(d["servings"] for d in report["days"])
    return report


def main(argv: list[str] | None = None, default_engine: str = "hexa") -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--question", nargs="+", required=True)
    ap.add_argument("--engine", choices=sorted(solver.ENGINES), default=default_engine)
    ap.add_argument("--seconds", type=float, default=5.0)
    ap.add_argument("--types-seconds", type=float, default=None)
    ap.add_argument("--threads", type=int, default=24)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--types", type=str, default=None, help="fixed agent types, e.g. 0,0,1,0,1")
    ap.add_argument("--refuelers", type=int, default=None, help="force exactly this many refuelers")
    ap.add_argument("--out", type=str, default=None)
    ap.add_argument("--log", type=str, default=None)
    a = ap.parse_args(argv)
    solver.ensure_built(a.engine)
    log = open(a.log, "a", encoding="utf-8") if a.log else None
    results = {}
    for q in a.question:
        game = Game.from_config(load_question(q))
        print(f"{Path(q).name}: {game.height}x{game.width} days {game.days} agents {len(game.agents)} "
              f"fuel {game.fuel_limit} players {game.players} busy {game.busy} jammed {game.jammed}", file=sys.stderr)
        t0 = time.time()
        fixed = [int(x) for x in a.types.split(",")] if a.types else None
        rep = play(game, a.seconds, a.types_seconds or a.seconds, a.threads, a.seed, log, fixed,
                   1 if a.refuelers is None else 10 + a.refuelers, engine=a.engine)
        rep["wall"] = round(time.time() - t0, 1)
        rep["engine"] = a.engine
        results[Path(q).name] = rep
        print(f"{Path(q).name}: types {rep['types']} c1 {rep['c1']} c2 {rep['c2']} c3 {rep['c3']} ({rep['wall']}s)")
    if len(results) > 1:
        print("total c2", sum(r["c2"] for r in results.values()), "c3", sum(r["c3"] for r in results.values()))
    if a.out:
        Path(a.out).write_text(json.dumps(results, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
