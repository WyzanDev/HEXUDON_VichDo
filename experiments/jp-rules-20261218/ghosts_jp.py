"""Maps and synthetic opponents (ghosts) for the JP-rules arena.

1. --jp-repo: converts the 14 official 37th KOSEN final maps (KabutoEbi/Procon37_Kyogi@be24aff8 match_info/maps) to
   maps/jp-*.json (problem fields; agentStarts -> agents; players and the type-selection seconds from the official
   pairing appendix and map README).
2. Ghosts for every map without recorded traffic: players-1 opponent teams, each with one refueler (vehicle
   number % agents), planned one day at a time by HEXA4U from the patched hexthi copy (0.15 s, 1 thread, day window 1)
   and replayed with jp_rules. Road statuses evolve from all ghost teams plus a surrogate team in our seat, as in
   experiments/tt_vn26/ghosts.py. Output ghosts/<map>.json: per day the opponents' dawn cars and their road stays.
   The arena adds our own stays to these, so our plans move the traffic.
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
HEXTHI = ROOT / "versions/hexthi-jp-20261218/hexa_repo"
sys.path[:0] = [str(HERE), str(HEXTHI), str(HEXTHI / "src")]

import jp_rules as jp  # noqa: E402

BUDGET = 0.15
SEED = 20261218
SURROGATE = 0

# file stem -> (our name, players, selection seconds); players from 付録7 (競技部門の組合せ), seconds from the map README
JP_MAPS = {
    "本選問題_1日目/1回戦_第1試合": ("jp-r1-1", 10, 60), "本選問題_1日目/1回戦_第2試合": ("jp-r1-2", 10, 60),
    "本選問題_1日目/1回戦_第3試合": ("jp-r1-3", 10, 60), "本選問題_1日目/1回戦_第4試合": ("jp-r1-4", 10, 60),
    "本選問題_1日目/1回戦_第5試合": ("jp-r1-5", 10, 60), "本選問題_1日目/1回戦_第6試合": ("jp-r1-6", 9, 60),
    "本選問題_2日目/敗者復活戦_第1試合": ("jp-rep-1", 10, 60), "本選問題_2日目/敗者復活戦_第2試合": ("jp-rep-2", 9, 60),
    "本選問題_2日目/敗者復活戦_第3試合": ("jp-rep-3", 10, 60),
    "本選問題_2日目/準決勝_第1試合": ("jp-sf-1", 9, 90), "本選問題_2日目/準決勝_第2試合": ("jp-sf-2", 9, 90),
    "本選問題_2日目/準決勝_第3試合": ("jp-sf-3", 9, 90), "本選問題_2日目/準決勝_第4試合": ("jp-sf-4", 9, 90),
    "本選問題_2日目/決勝_第1試合": ("jp-final-1", 10, 120),
}


def convert(repo: Path) -> None:
    out = HERE / "maps"
    out.mkdir(exist_ok=True)
    for stem, (name, players, sel) in JP_MAPS.items():
        p = json.loads((repo / "match_info/maps" / f"{stem}.json").read_text())["problem"]
        cfg = {"map": {"width": p["width"], "height": p["height"], "cells": p["cells"]}, "spots": p["spots"],
               "agents": p["agentStarts"], "fuelLimits": p["fuelLimits"], "daySteps": p["daySteps"],
               "daySeconds": p["daySeconds"], "busyThreshold": p["busyThreshold"],
               "jammedThreshold": p["jammedThreshold"], "players": players, "agent_selection_time_limit": sel,
               "_source": f"KabutoEbi/Procon37_Kyogi@be24aff8 match_info/maps/{stem}.json"}
        (out / f"{name}.json").write_text(json.dumps(cfg) + "\n")
        print(f"{name}: {p['width']}x{p['height']} agents={len(p['agentStarts'])} days={len(p['daySteps'])} "
              f"players={players} select={sel}s")


def make(path: Path) -> str:
    from hexa import solver
    from hexa.game import Game
    engine = replace(solver.get_engine("hexa4u"), day_window=1)
    raw = json.loads(path.read_text())
    game = Game.from_config(raw)
    board = jp.Board.from_config(raw)
    n = len(game.agents)
    teams = list(range(game.players))
    roles = {t: [int(v == t % n) for v in range(n)] for t in teams}
    pos = {t: list(game.agents) for t in teams}
    fuel = {t: [0 if k else game.fuel_limit for k in roles[t]] for t in teams}
    hist = {t: set() for t in teams}
    shared: dict[int, dict] = {}
    days = []
    idx = sorted(path.parent.glob("*.json")).index(path) if path.parent.exists() else 0
    for day in range(game.days):
        status = jp.statuses(board, shared.get(day - 1), shared.get(day - 2), game.players, game.busy, game.jammed)
        others = [{"id": 100 + t, "agents": [{"kind": k, "pos": p} for k, p in zip(roles[t], pos[t])]}
                  for t in teams if t != SURROGATE]
        steps = game.day_steps[day]
        total, opp = {}, {}
        for t in teams:
            inp = solver.build_input(game, mode=0, day=day, types=roles[t], positions=pos[t], fuels=fuel[t],
                                     statuses=status, our_prev={}, others=[{}], history_brands=hist[t],
                                     seconds=BUDGET, threads=1, seed=SEED + 10000 * idx + 100 * t + day, engine=engine)
            plan = solver.run(inp, n, timeout=BUDGET + 1.5, engine=engine)
            acts = plan["actions"]
            try:
                r = jp.simulate_day(board, pos[t], fuel[t], roles[t], status, acts, steps)
            except jp.InvalidPlan:
                acts = [[-steps] for _ in range(n)]
                r = jp.simulate_day(board, pos[t], fuel[t], roles[t], status, acts, steps)
            pos[t], fuel[t] = r.positions, r.fuels
            hist[t] |= r.brands
            for c, v in r.stays.items():
                total[c] = total.get(c, 0) + v
                if t != SURROGATE:
                    opp[c] = opp.get(c, 0) + v
        shared[day] = total
        days.append({"others": others, "stays": {str(c): v for c, v in sorted(opp.items())},
                     "status_with_surrogate": {str(c): s for c, s in sorted(status.items())}})
    out = HERE / "ghosts" / path.name
    out.write_text(json.dumps({"map": path.name, "map_sha256": sha256(path.read_bytes()).hexdigest(),
                               "binary_sha256": sha256(engine.bin.read_bytes()).hexdigest(), "budget": BUDGET,
                               "players": game.players, "roles": {str(t): roles[t] for t in teams},
                               "days": days}) + "\n")
    return f"{path.stem}: {game.days} days x {game.players} teams, " \
           f"{sum(sum(d['stays'].values()) for d in days)} opponent road stays"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--jp-repo", type=Path)
    ap.add_argument("maps", nargs="*", type=Path, help="map files that need ghosts")
    a = ap.parse_args()
    if a.jp_repo:
        convert(a.jp_repo)
    if a.maps:
        (HERE / "ghosts").mkdir(exist_ok=True)
        with ProcessPoolExecutor(4) as ex:
            for line in ex.map(make, a.maps):
                print(line, flush=True)


if __name__ == "__main__":
    main()
