"""HEXA5de2 (`HEXA5_DAY=m2`): HEXA5's agent types, every day planned by M2, a teammate's day planner (`hexa5/m2/`,
its own binary `hexa5/bin/m2[.exe]`, `HEXA5_M2_BIN` overrides it).

M2 plans a day with one simulated annealing over the patrols' visit routes and the refuelers' stops together: a
refuel is a waypoint on a patrol's route matched to a refueler stop (several patrols may share a stop, on a spot or
on one of the hub cells most fastest spot-to-spot paths cross), the exact evaluation lets a patrol wait at its stop
and the refueler leave once that stop's patrols have arrived, and plans short of fuel are allowed during the search
with a penalty (only feasible plans are kept).

The type call is HEXA5's (hexa/host_solver.py with engine hexa5: FLEET3 h3, its replays use HEXA5's own day search).
Each day call:
- rebuilds this match's past days from `x_history` into the same state file as HEXA5 and replays them for the
  match brands, the daily brand sum and the servings M2 takes as history;
- gives M2 the config with `players` = the teams in this match (counted from the opponents' agents, as HEXA5 does),
  today's agents and road statuses; M2 keeps its warm plan, its own road ticks and its risk flag in a folder next
  to the state file;
- runs M2 until the client's kill time minus DAY_RESERVE (M2 keeps a valid answer on disk from the start and ends
  itself just before its time limit), replay-checks the plan and prints it; no plan or a failed check: everyone
  waits all day.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

from hexa import solver
from hexa.game import Game
from hexa.host_solver import (DAY_RESERVE, POST_RESERVE, ReplayError, State, board_of, log, record_of, replay,
                              statuses_of, teams_in_match)

HERE = Path(__file__).resolve().parent
SRC = HERE / "m2"


def binary() -> Path:
    return Path(os.environ.get("HEXA5_M2_BIN") or HERE / "bin" / f"m2{solver.EXE}")


def ensure_built() -> Path:
    """Build M2 when its binary is missing or older than its sources (not for a `HEXA5_M2_BIN` override)."""
    exe = binary()
    if os.environ.get("HEXA5_M2_BIN"):
        return exe
    newest = max(p.stat().st_mtime for p in SRC.iterdir() if p.suffix in (".cpp", ".hpp"))
    if not exe.exists() or exe.stat().st_mtime < newest:
        exe.parent.mkdir(parents=True, exist_ok=True)
        cmd = ["g++", "-O2", "-std=c++17", "-pthread", "-o", str(exe), str(SRC / "solve.cpp")]
        if os.name == "nt":
            cmd.insert(4, "-static")
        subprocess.run(cmd, check=True)
    return exe


def history_of(game: Game, board, days: dict, day: int) -> tuple[dict, list[int]]:
    """M2's history input from the recorded days before `day`, and the days without a record."""
    brands: set[int] = set()
    daily = servings = 0
    missing = []
    for k in range(day):
        rec = days.get(str(k))
        if rec is None:
            missing.append(k)
            continue
        try:
            out = replay(game, board, k, rec)
        except ReplayError as exc:
            log(f"HEXA5de2: replay of day {k} failed ({exc}); its brands are not counted")
            continue
        brands |= set(out["brands"])
        daily += len(out["brands"])
        servings += out["servings"]
    return {"match_brands": sorted(brands), "daily_sum": daily, "servings": servings}, missing


def m2_input(cfg: dict, game: Game, day: int, positions, fuels, kinds, statuses: dict[int, int], hist: dict) -> dict:
    mcfg = dict(cfg, players=game.players)
    agents = [{"pos": p, "fuel": f, "kind": k} for p, f, k in zip(positions, fuels, kinds)]
    traffics = [{"pos": c, "status": s} for c, s in sorted(statuses.items())]
    return {"config": mcfg, "day": {"day": day, "agents": agents, "traffics": traffics}, "history": hist,
            "others": []}


def plan_day(cfg: dict, day_data: dict, x_history: list, args) -> int:
    t0 = time.time()
    game = Game.from_config(cfg)
    day = int(day_data["day"])
    if day < 0 or day >= game.days:
        log(f"HEXA5de2: day {day} is outside 0..{game.days - 1}")
        return 1
    agents = day_data.get("agents") or []
    n = len(agents)
    positions = [int(a["pos"]) for a in agents]
    fuels = [int(a.get("fuel", 0)) for a in agents]
    kinds = [int(a.get("kind", 0)) for a in agents]
    if not game.agents:
        game.agents = list(positions)
    statuses = statuses_of(day_data)
    board = board_of(game)
    steps = game.day_steps[day]

    st = State(args.game_id, game, args.engine)
    seen = teams_in_match(day_data, n)   # traffic divisor: the largest team count seen in this match so far
    if seen is not None or st.data.get("teams"):
        st.data["teams"] = max(int(st.data.get("teams") or 1), seen or 1)
        game.players = st.data["teams"]
    if args.players:
        game.players = args.players
    days = st.data.setdefault("days", {})
    for e in x_history or []:
        if isinstance(e, dict) and isinstance(e.get("day"), int) and isinstance(e.get("day_data"), dict) \
                and isinstance(e.get("actions"), list) and e["day"] < day:
            days[str(e["day"])] = record_of(e["day_data"], e["actions"])
    hist, missing = history_of(game, board, days, day)
    if missing:
        log(f"HEXA5de2: no record of days {missing}; brand history is partial")

    kill = day_data.get("deadline_epoch")   # the client kills this process then (see hexa/host_solver.py)
    if isinstance(kill, (int, float)) and kill > 1e9:
        left = kill - time.time()
        seconds = max(0.2, min(args.time, left - DAY_RESERVE))
        timeout = max(0.1, min(seconds + solver.GRACE, left - POST_RESERVE))
    else:
        seconds = args.time
        ends = day_data.get("endsAt")
        if isinstance(ends, (int, float)) and ends > 1e9:
            seconds = min(seconds, ends - time.time() - args.margin)
        seconds = max(1.0, seconds)
        timeout = seconds + solver.GRACE

    mdir = st.path.with_suffix(".m2")
    mdir.mkdir(parents=True, exist_ok=True)
    ip, op = mdir / "in.json", mdir / "out.json"
    ip.write_text(json.dumps(m2_input(cfg, game, day, positions, fuels, kinds, statuses, hist)), encoding="utf-8")
    if op.exists():
        op.unlink()
    cmd = [str(binary()), "day", "--input", str(ip), "--output", str(op), "--time", f"{seconds:.3f}",
           "--threads", str(args.threads), "--state", str(mdir), "--seed", str(args.seed)]
    cut = ""
    t1 = time.time()
    try:
        with open(st.log_path, "a", encoding="utf-8") as lf:
            p = subprocess.run(cmd, timeout=timeout, env=dict(os.environ, ARENA_SEED=str(args.seed)), cwd=str(mdir),
                               stdout=lf, stderr=lf)
        if p.returncode:
            cut = f"exit {p.returncode}"
    except subprocess.TimeoutExpired:   # its answer file still holds the best plan written so far
        cut = "timeout"
    m2_secs = time.time() - t1
    try:
        actions = json.loads(op.read_text(encoding="utf-8"))["actions"]
    except (OSError, ValueError, KeyError, TypeError):
        actions = None
    rec = {"positions": positions, "fuels": fuels, "kinds": kinds,
           "statuses": {str(c): s for c, s in statuses.items()}, "actions": actions}
    summary = "fallback wait"
    if actions is None:
        log(f"HEXA5de2: no plan from M2 for day {day} ({cut or 'no answer file'}); waiting all day instead")
    else:
        try:
            out = replay(game, board, day, rec)
            summary = f"brands {len(out['brands'])} servings {out['servings']}" + (f" (M2 {cut})" if cut else "")
        except ReplayError as exc:
            log(f"HEXA5de2: M2's plan for day {day} failed the replay check ({exc}); waiting all day instead")
            actions = None
    if actions is None:
        actions = [[-steps] for _ in range(n)]
        rec["actions"] = actions
    days[str(day)] = rec
    st.data["warm"] = None   # HEXA5's warm start: M2 keeps its own
    st.data["warm_day"] = day
    st.save()
    print(json.dumps({"actions": actions}), flush=True)
    log(f"HEXA5de2 day {day}: {summary} players {game.players} ({time.time() - t0:.1f}s, M2 {m2_secs:.1f}s of "
        f"{seconds:.1f}s)")
    return 0
