"""HEXA5duo (`HEXA5_DAY=duo`): HEXA5's agent types; every day HEXA4U and HEXA5de2 (M2) plan the day in turn and a
two-day judge keeps one of the two plans.

Each day call (the type call is HEXA5's, FLEET3 h3):
- S = the day's seconds as HEXA5 counts them (`--time`, capped by the client's kill time minus DAY_RESERVE). The
  judge keeps J = Jc + JUDGE_EXTRA seconds (JUDGE_LAST on the last day), Jc = min(JC_MAX, max(JC_MIN, JC_SHARE * S)).
- A = HEXA4U: the hexa4u core with HEXA4U's host input (others' scenario, A's own window tail of yesterday as its
  warm start), all threads, (S - J) / 2 seconds.
- B = HEXA5de2: M2 with HEXA5de2's input and state folder, all threads, the rest of the time before J.
- The judge, one yardstick for both:
  - today: the exact replay (today's road statuses are known) -> brands B0, servings s0, the end cells and fuels;
  - tomorrow (not on the last day): from each candidate's end state, HEXA4U and M2 each plan tomorrow for Jc
    seconds, four processes at once with a quarter of the threads each. Tomorrow's road statuses follow the server
    rule from the candidate's road stays today and ours yesterday (plus the others' scenario as HEXA has it; zero in
    a solo game). Replay -> B1, s1; each candidate keeps the better of its two plans for tomorrow, since tomorrow the
    duo again keeps the better plan;
  - value = (|history | B0 | B1|, |B0| + |B1|, s0 + s1), compared in this order like TC1, TC2, TC3; tomorrow weighs as
    much as today. Ties: the better (|B0|, s0), then A.
  - a candidate without a plan or failing the replay check leaves the other; both: everyone waits all day.
- M2's state folder then follows the plan that is submitted: its road file (`alpha_road.txt`, our road ticks of the
  last two days as M2 counts them) is rewritten from the submitted plan, and when A wins M2's warm plan
  (`alpha_plan.txt`, planned from B's end state) is removed. M2's risk flag (`alpha_risk.txt`) stays as M2 wrote it.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from hexa import solver
from hexa.game import ROAD_STEPS, STATUS_NAMES, Game
from hexa.host_solver import DAY_RESERVE, ReplayError, State, board_of, log, record_of, statuses_of, teams_in_match
from hexa.traffic import others_scenario
from hexa5 import m2day
from hexudon_cli.core.day import DayState, simulate_day

ENGINE_A = "hexa4u"
JC_MIN, JC_MAX, JC_SHARE = 1.0, 2.5, 0.06   # seconds of each judge continuation
JUDGE_EXTRA = 0.3                            # judge input, replays, M2 state, the answer
JUDGE_LAST = 0.3                             # last day: replays only
KILL_AFTER = 0.5                             # a planner still running this long past its time is killed


def ensure_built() -> None:
    solver.ensure_built(ENGINE_A)
    m2day.ensure_built()


def m2_road_count(game: Game, positions, actions, statuses: dict[int, int], steps: int) -> list[int]:
    """Road ticks per cell as M2 counts them (hexa5/m2/game.hpp simulateDay): every agent's cell at the start of
    ticks 0..steps-1, an agent in the middle of a move still on its source cell. Actions must be valid."""
    count = [0] * game.n_cells
    for start, acts in zip(positions, actions):
        pos, track = start, []
        for a in acts:
            if a < 0:
                dur, nxt = -a, pos
            else:
                terr = game.cells[pos]
                dur = ROAD_STEPS[statuses.get(pos, 0)] if terr == 1 else (3 if terr == 2 else 2)
                nxt = game.neighbor(pos, a)
            track += [pos] * dur
            pos = nxt
        track += [pos] * max(0, steps - len(track))
        for cell in track[:steps]:
            if game.cells[cell] == 1:
                count[cell] += 1
    return count


def write_m2_road(path: Path, day: int, today: list[int], own1: list[int]) -> None:
    """M2's road file (writeOwnRoad in hexa5/m2/solve.cpp): `day N m`, then `cell today yesterday` lines."""
    rows = [(c, t, own1[c] if c < len(own1) else 0) for c, t in enumerate(today)]
    rows = [r for r in rows if r[1] or r[2]]
    text = f"day {day} {len(rows)}\n" + "".join(f"{c} {t} {y}\n" for c, t, y in rows)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def day_replay(game: Game, board, day: int, positions, fuels, kinds, statuses: dict[int, int], actions) -> dict:
    state = DayState(day, game.day_steps[day], tuple(positions), tuple(fuels), tuple(kinds),
                     {c: STATUS_NAMES[statuses.get(c, 0)] for c in game.roads})
    return simulate_day(board, state, actions)


def run_a(game: Game, day: int, kinds, positions, fuels, statuses, prev1, prev2, history, seconds: float,
          threads: int, seed: int, warm, lf, n_window: int | None = None) -> dict:
    """HEXA4U's plan of `day` from this state (the input HEXA4U's host builds)."""
    if n_window is None:
        n_window = min(solver.get_engine(ENGINE_A).window(), game.days - day)
    others = others_scenario(game, day, statuses, prev1, prev2, n_window, seed * 1000 + day)
    inp = solver.build_input(game, mode=0, day=day, types=kinds, positions=positions, fuels=fuels,
                             statuses=statuses, our_prev=prev1, others=others, history_brands=history,
                             seconds=seconds, threads=threads, seed=seed + day, warm=warm, engine=ENGINE_A)
    return solver.run(inp, len(positions), timeout=seconds + KILL_AFTER, log=lf, engine=ENGINE_A)


def run_b(cfg: dict, game: Game, day: int, kinds, positions, fuels, statuses, hist: dict, seconds: float,
          threads: int, seed: int, folder: Path, lf, state: bool) -> tuple[list | None, str]:
    """M2's plan of `day` from this state; `state`: M2 keeps its warm plan, road ticks and risk flag in `folder`."""
    folder.mkdir(parents=True, exist_ok=True)
    ip, op = folder / "in.json", folder / "out.json"
    ip.write_text(json.dumps(m2day.m2_input(cfg, game, day, positions, fuels, kinds, statuses, hist)), encoding="utf-8")
    if op.exists():
        op.unlink()
    cmd = [str(m2day.binary()), "day", "--input", str(ip), "--output", str(op), "--time", f"{seconds:.3f}",
           "--threads", str(threads), "--seed", str(seed)]
    if state:
        cmd += ["--state", str(folder)]
    if os.environ.get("HEXA5_M2_PARAMS"):
        cmd += ["--params", os.environ["HEXA5_M2_PARAMS"]]
    cut = ""
    try:
        p = subprocess.run(cmd, timeout=seconds + KILL_AFTER, env=dict(os.environ, ARENA_SEED=str(seed)),
                           cwd=str(folder), stdout=lf, stderr=lf)
        if p.returncode:
            cut = f"exit {p.returncode}"
    except subprocess.TimeoutExpired:   # its answer file still holds the best plan written so far
        cut = "timeout"
    try:
        return json.loads(op.read_text(encoding="utf-8"))["actions"], cut
    except (OSError, ValueError, KeyError, TypeError):
        return None, cut or "no answer file"


def plan_day(cfg: dict, day_data: dict, x_history: list, args) -> int:
    t0 = time.time()
    game = Game.from_config(cfg)
    day = int(day_data["day"])
    if day < 0 or day >= game.days:
        log(f"HEXA5duo: day {day} is outside 0..{game.days - 1}")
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
    last = day == game.days - 1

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

    # past days: our road stays (HEXA), brands, the daily brand sum and servings (M2's history)
    stays: dict[int, dict[int, float]] = {}
    for k in range(day):
        rec = days.get(str(k))
        if rec is not None:
            sk = {int(c): s for c, s in rec["statuses"].items()}
            stays[k] = {c: float(v) for c, v in game.server_stays(rec["positions"], rec["actions"], sk,
                                                                   game.day_steps[k]).items()}
    hist, missing = m2day.history_of(game, board, days, day)
    history = set(hist["match_brands"])
    if missing:
        log(f"HEXA5duo: no record of days {missing}; traffic and brand history are partial")
    prev1, prev2 = stays.get(day - 1, {}), stays.get(day - 2, {})

    kill = day_data.get("deadline_epoch")   # the client kills this process then (see hexa/host_solver.py)
    if isinstance(kill, (int, float)) and kill > 1e9:
        seconds = max(0.2, min(args.time, kill - time.time() - DAY_RESERVE))
    else:
        seconds = args.time
        ends = day_data.get("endsAt")
        if isinstance(ends, (int, float)) and ends > 1e9:
            seconds = min(seconds, ends - time.time() - args.margin)
        seconds = max(1.0, seconds)
    end = time.time() + seconds
    jc = 0.0 if last else min(JC_MAX, max(JC_MIN, JC_SHARE * seconds))
    judge = JUDGE_LAST if last else jc + JUDGE_EXTRA
    mdir = st.path.with_suffix(".m2")
    mdir.mkdir(parents=True, exist_ok=True)
    lf = open(st.log_path, "a", encoding="utf-8")
    info: dict = {"S": round(seconds, 2), "jc": round(jc, 2)}

    # A = HEXA4U, half of the time before the judge
    sa = max(0.3, (end - judge - time.time()) / 2)
    warm = st.data.get("warm") if st.data.get("warm_day") == day - 1 else None
    ta = time.time()
    try:
        res_a = run_a(game, day, kinds, positions, fuels, statuses, prev1, prev2, history, sa, args.threads,
                      args.seed, solver.warm_from_routes([[tuple(x) for x in r] for r in warm]) if warm else None, lf)
        acts_a = res_a["actions"]
        info["cutA"] = res_a["cut"]
    except RuntimeError as exc:
        log(f"HEXA5duo: no HEXA4U plan for day {day} ({exc})")
        res_a, acts_a = None, None
    info["tA"] = round(time.time() - ta, 2)

    # B = M2 (HEXA5de2), the rest of the time before the judge
    sb = max(0.3, end - judge - time.time())
    tb = time.time()
    acts_b, cut_b = run_b(cfg, game, day, kinds, positions, fuels, statuses, hist, sb, args.threads, args.seed,
                          mdir, lf, state=True)
    info["tB"], info["cutB"] = round(time.time() - tb, 2), cut_b

    # the judge: today's exact replay
    cands = {}
    for name, acts in (("A", acts_a), ("B", acts_b)):
        if acts is None:
            continue
        try:
            out = day_replay(game, board, day, positions, fuels, kinds, statuses, acts)
        except ReplayError as exc:
            log(f"HEXA5duo: {name}'s plan for day {day} failed the replay check ({exc})")
            continue
        cands[name] = {"acts": acts, "out": out, "b0": set(out["brands"]), "s0": out["servings"]}

    # tomorrow from each candidate's end state, planned by HEXA4U and by M2 (the better one counts)
    tj = time.time()
    jt = min(jc, end - time.time() - JUDGE_EXTRA + 0.1)
    if not last and cands and jt >= 0.4:
        quarter = max(1, args.threads // 4)
        jobs = {}
        with ThreadPoolExecutor(max_workers=2 * len(cands)) as pool:
            for name, c in cands.items():
                sd = {c2: float(v) for c2, v in game.server_stays(positions, c["acts"], statuses, steps).items()}
                others = others_scenario(game, day, statuses, prev1, prev2, 2, args.seed * 1000 + day)
                o0 = others[0] if others else {}
                o1 = others[1] if len(others) > 1 else {}
                pd = {k: sd.get(k, 0.0) + o1.get(k, 0.0) for k in set(sd) | set(o1)}
                py = {k: prev1.get(k, 0.0) + o0.get(k, 0.0) for k in set(prev1) | set(o0)}
                st1 = game.statuses_from_stays(pd, py)
                pos1, fuel1 = list(c["out"]["positions"]), list(c["out"]["fuels"])
                hist1 = {"match_brands": sorted(history | c["b0"]), "daily_sum": hist["daily_sum"] + len(c["b0"]),
                         "servings": hist["servings"] + c["s0"]}
                c["next"] = (pos1, fuel1, st1)
                jobs[(name, "A")] = pool.submit(run_a, game, day + 1, kinds, pos1, fuel1, st1, sd, prev1,
                                                history | c["b0"], jt, quarter, args.seed, None, lf)
                jobs[(name, "B")] = pool.submit(run_b, cfg, game, day + 1, kinds, pos1, fuel1, st1, hist1, jt,
                                                quarter, args.seed, mdir / f"judge{name}", lf, False)
        for (name, who), fut in jobs.items():
            c = cands[name]
            try:
                r = fut.result()
                acts1 = r["actions"] if who == "A" else r[0]
            except RuntimeError:
                acts1 = None
            if acts1 is None:
                continue
            pos1, fuel1, st1 = c["next"]
            try:
                o1 = day_replay(game, board, day + 1, pos1, fuel1, kinds, st1, acts1)
            except ReplayError:
                continue
            b1, s1 = set(o1["brands"]), o1["servings"]
            key = (len(history | c["b0"] | b1), len(b1), s1)
            if "b1" not in c or key > (len(history | c["b0"] | c["b1"]), len(c["b1"]), c["s1"]):
                c["b1"], c["s1"], c["by"] = b1, s1, who
    info["tJ"] = round(time.time() - tj, 2)

    def value(c):
        b1, s1 = c.get("b1", set()), c.get("s1", 0)
        return (len(history | c["b0"] | b1), len(c["b0"]) + len(b1), c["s0"] + s1, len(c["b0"]), c["s0"])

    if cands:
        pick = max(cands, key=lambda k: (value(cands[k]), k == "A"))
        actions = cands[pick]["acts"]
        today_pick = max(cands, key=lambda k: ((len(cands[k]["b0"]), cands[k]["s0"]), k == "A"))
    else:
        pick = today_pick = None
        actions = [[-steps] for _ in range(n)]
        log(f"HEXA5duo: no valid plan for day {day}; waiting all day instead")
    for k, c in cands.items():
        info[k] = {"b0": len(c["b0"]), "s0": c["s0"], "b1": len(c.get("b1", ())), "s1": c.get("s1", 0),
                   "by": c.get("by", ""), "v": list(value(c)[:3])}
    info["pick"], info["todayPick"] = pick, today_pick

    rec = {"positions": positions, "fuels": fuels, "kinds": kinds,
           "statuses": {str(c): s for c, s in statuses.items()}, "actions": actions}
    days[str(day)] = rec
    # M2's state follows the submitted plan
    try:
        own1 = [0] * game.n_cells
        r1 = days.get(str(day - 1))
        if r1 is not None:
            own1 = m2_road_count(game, r1["positions"], r1["actions"],
                                 {int(c): s for c, s in r1["statuses"].items()}, game.day_steps[day - 1])
        write_m2_road(mdir / "alpha_road.txt", day, m2_road_count(game, positions, actions, statuses, steps), own1)
        if pick != "B" and (mdir / "alpha_plan.txt").exists():
            (mdir / "alpha_plan.txt").unlink()
    except (OSError, ValueError, KeyError, IndexError) as exc:
        log(f"HEXA5duo: M2's state for day {day} not updated ({exc})")
    st.data["warm"] = res_a["routes"] if res_a else None   # A's own window tail, as HEXA4U alone keeps it
    st.data["warm_day"] = day
    st.data.setdefault("duo", {})[str(day)] = info
    st.save()
    lf.write(f"HEXA5duo day {day}: {json.dumps(info)}\n")
    lf.close()
    print(json.dumps({"actions": actions}), flush=True)
    log(f"HEXA5duo day {day}: {json.dumps(info)} players {game.players} ({time.time() - t0:.1f}s of {seconds:.1f}s)")
    return 0
