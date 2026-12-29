#!/usr/bin/env python3
"""Trọng tài (arbiter) HEXA4U + ALNS: an external solver for client/online_pvp_client.py.

Each day:
  1. Both solvers plan today in the same window W: ALNS on this machine, HEXA4U on machine 2 (worker) at the same
     time. Without a machine 2 (test mode TT_SEQ=1) they run one after the other, each with W and every thread, so
     the measurement equals two machines.
  2. Judge (two days, the HEXA5duo rule of procon2026-hexa/hexa5/duo.py): replay today exactly -> brands B0,
     servings s0, end cells and fuel. Not on the last day: from each candidate's end state, HEXA4U and ALNS each plan
     tomorrow for Jc seconds (HEXA4U pair on machine 2, ALNS pair here, half the threads per job); tomorrow's road
     statuses follow the server rule; replay -> B1, s1, the better of the two counts.
     value = (|history | B0 | B1|, |B0| + |B1|, s0 + s1, |B0|, s0), lexicographic like TC1, TC2, TC3;
     a full tie keeps ALNS.
  3. Print the winner. When HEXA4U wins, ALNS's state follows the submitted plan (its road file is rewritten from
     that plan, its warm plan is removed), as HEXA5duo does.
Vehicle selection: TT_TYPES = alns (default) | hexa | a fixed list "0,1,0,0,0".

Environment:
  TT_MODE        duo (default) | alns | hexa   (alns/hexa: that solver alone with the whole day; for baselines)
  TT_TYPES       alns | hexa | 0,1,0,0,0
  TT_SEQ         1: test mode, no machine 2, run the two solvers one after the other
  TT_REAL_DAY    test mode: the real day seconds "45,45,..." (the host's days are made long so that sequential runs
                 fit); budgets and the config the solvers see follow these
  TT_FINAL_ONLY  1: print only the final plan (test, solo host); default: ALNS's plans are printed as they come
                 (the client submits them, a safety net), then the judged plan
  TT_STATE       state/log folder (default trongtai/state)
  TT_WORKER      "URL KEY" of machine 2 (default: may2.txt next to the product)
  TT_THREADS     threads of this machine (default: all)
  TT_PLAYERS     test: team count for HEXA4U and the judge (recorded opponents are not in the day data)
"""
from __future__ import annotations

import time

T_START = time.time()

import json  # noqa: E402
import os  # noqa: E402
import shutil  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tt_core  # noqa: E402
from tt_core import log  # noqa: E402

sys.path.insert(0, str(tt_core.HEXA_DIR))
sys.path.insert(0, str(tt_core.HEXA_DIR / "src"))
from hexa.game import ROAD_STEPS, Game  # noqa: E402
from hexa.host_solver import ReplayError, board_of, record_of, replay, statuses_of, teams_in_match  # noqa: E402
from hexa.traffic import others_scenario  # noqa: E402
from hexudon_cli.core.day import DayState, simulate_day  # noqa: E402
from hexa.game import STATUS_NAMES  # noqa: E402

CLIENT_MARGIN = float(os.environ.get("TT_CLIENT_MARGIN", 0.25))  # test mode: the client's margin before the deadline
NET = float(os.environ.get("TT_NET", 0.3))          # machine 2 round trip and payload transfer
JUDGE_TAIL = 0.45                                    # replays, ALNS state, printing
CONT_EXTRA = 0.6                                     # interpreter start of each continuation job
LAST_TAIL = 0.4


def env_flag(name: str) -> bool:
    return os.environ.get(name, "0").strip().lower() in ("1", "true", "yes")


def data_of(resp) -> dict:
    return resp.get("data", resp) if isinstance(resp, dict) else {}


def emit(obj) -> None:
    print(json.dumps(obj, separators=(",", ":")), flush=True)


class Ctx:
    def __init__(self, payload: dict):
        self.payload = payload
        self.game_id = str(payload.get("game_id") or "game")
        self.mode = os.environ.get("TT_MODE", "duo").strip().lower()
        self.seq = env_flag("TT_SEQ")
        self.final_only = env_flag("TT_FINAL_ONLY")
        self.state = Path(os.environ.get("TT_STATE") or tt_core.HERE / "state")
        self.state.mkdir(parents=True, exist_ok=True)
        self.threads = tt_core.cpu_threads()
        self.worker = None if self.seq else tt_core.worker_conf()
        real = os.environ.get("TT_REAL_DAY", "").strip()
        self.real_day = [float(x) for x in real.split(",") if x.strip()] if real else None
        cfg = data_of(payload["responses"]["config"])
        if self.real_day:   # what the solvers see: the real day lengths
            cfg = dict(cfg)
            n = len(cfg.get("daySteps") or [])
            cfg["daySeconds"] = (self.real_day + [self.real_day[-1]] * n)[:n]
            payload["responses"]["config"] = {"status": 200, "data": cfg}
        self.cfg = cfg
        self.alns_state = self.state / "alns"
        self.hexa_state_name = "hexa"
        self.logf = self.state / "arbiter.jsonl"

    def write_log(self, rec: dict) -> None:
        rec = {"t": time.strftime("%H:%M:%S"), "game": self.game_id, **rec}
        with open(self.logf, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")

    # one job on HEXA4U: machine 2 when there is one, else here
    def hexa_jobs(self, jobs: list[dict], wall: float) -> list[dict]:
        if self.worker:
            wj = [{"kind": "hexa", "payload": j["payload"], "seconds": j["seconds"] - NET,
                   "share": j["share"], "state": j["state_name"], "players": j.get("players", 0)} for j in jobs]
            res = tt_core.worker_jobs(self.worker, wj, wall)
            if any(r.get("value") for r in res):
                return res
            log(f"máy 2 không trả lời ({res[0].get('err')}); bỏ HEXA4U lượt này")
            return res
        return tt_core.run_jobs_local([{"kind": "hexa", "payload": j["payload"], "seconds": j["seconds"],
                                        "threads": max(1, int(self.threads * j["share"])),
                                        "state": self.state / "hexa_local" / j["state_name"],
                                        "players": j.get("players", 0)} for j in jobs])

    def alns_jobs(self, jobs: list[dict]) -> list[dict]:
        return tt_core.run_jobs_local([{"kind": "alns", "payload": j["payload"], "seconds": j["seconds"],
                                        "threads": max(1, int(self.threads * j["share"])), "state": j["state"],
                                        "players": 0} for j in jobs])


# ---------------------------------------------------------------- vehicle selection

def select_types(ctx: Ctx) -> int:
    cfg = ctx.cfg
    n = len(cfg.get("agents") or [])
    src = os.environ.get("TT_TYPES", "").strip().lower()
    pick_file = tt_core.PRODUCT / "chon_xe.txt"   # product: "alns" or "hexa" on its first line
    if not src and pick_file.is_file():
        src = next((ln.strip().lower() for ln in pick_file.read_text().splitlines()
                    if ln.strip() and not ln.strip().startswith("#")), "")
    src = src or "alns"
    if "," in src or src.isdigit():
        types = [int(x) for x in src.split(",") if x.strip()]
        if len(types) != n:
            log(f"TT_TYPES có {len(types)} xe, map có {n}; dùng ALNS")
            src = "alns"
        else:
            emit({"types": types})
            ctx.write_log({"phase": "select", "src": "fixed", "types": types})
            return 0
    seconds = float(ctx.payload.get("selection_seconds") or 30.0) - (time.time() - T_START) - 0.3
    seconds = max(1.0, seconds)
    if src == "hexa":
        res = ctx.hexa_jobs([{"payload": ctx.payload, "seconds": seconds, "share": 1.0,
                              "state_name": ctx.hexa_state_name}], seconds)[0]
        if not res.get("value"):   # HEXA4U failed: ALNS in what is left
            log(f"HEXA4U không chọn được xe ({res.get('err')}); dùng ALNS")
            left = max(1.0, float(ctx.payload.get("selection_seconds") or 30.0) - (time.time() - T_START) - 0.3)
            res = tt_core.run_local("alns", ctx.payload, left, ctx.threads, ctx.alns_state)
    else:
        res = tt_core.run_local("alns", ctx.payload, seconds, ctx.threads, ctx.alns_state,
                                on_line=lambda v: emit({"types": v}))
    types = res.get("value") or [0] * n
    emit({"types": types})
    ctx.write_log({"phase": "select", "src": src, "types": types, "elapsed": res.get("elapsed"),
                   "err": res.get("err")})
    return 0


# ---------------------------------------------------------------- judge helpers

def day_replay(game: Game, board, day: int, positions, fuels, kinds, statuses: dict, actions) -> dict:
    state = DayState(day, game.day_steps[day], tuple(positions), tuple(fuels), tuple(kinds),
                     {c: STATUS_NAMES[statuses.get(c, 0)] for c in game.roads})
    return simulate_day(board, state, actions)


def m2_road_count(game: Game, positions, actions, statuses: dict, steps: int) -> list[int]:
    """Road ticks per cell as ALNS (m2 simulateDay) counts them: each agent's cell at the start of every tick, an agent
    in the middle of a move still on its source cell."""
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


def fix_alns_state(ctx: Ctx, game: Game, day: int, positions, actions, statuses, x_history) -> None:
    """HEXA4U's plan was submitted: ALNS's road file follows it, its warm plan (made from its own end state) goes."""
    folder = ctx.alns_state / tt_core.m2_state_name(ctx.game_id)
    if not folder.is_dir():
        return
    today = m2_road_count(game, positions, actions, statuses, game.day_steps[day])
    own1 = [0] * game.n_cells
    prev = next((e for e in x_history if isinstance(e, dict) and e.get("day") == day - 1), None)
    if prev:
        dd = prev["day_data"]
        own1 = m2_road_count(game, [int(a["pos"]) for a in dd["agents"]], prev["actions"], statuses_of(dd),
                             game.day_steps[day - 1])
    rows = [(c, t, own1[c]) for c, t in enumerate(today) if t or own1[c]]
    text = f"day {day} {len(rows)}\n" + "".join(f"{c} {t} {y}\n" for c, t, y in rows)
    tmp = folder / "alpha_road.tmp"
    tmp.write_text(text)
    tmp.replace(folder / "alpha_road.txt")
    (folder / "alpha_plan.txt").unlink(missing_ok=True)


# ---------------------------------------------------------------- one day

def plan_day(ctx: Ctx) -> int:
    payload, cfg = ctx.payload, ctx.cfg
    day_data = data_of(payload["responses"]["day"])
    x_history = payload.get("x_history") or []
    day = int(day_data["day"])
    game = Game.from_config(cfg)
    agents = day_data["agents"]
    n = len(agents)
    positions = [int(a["pos"]) for a in agents]
    fuels = [int(a.get("fuel", 0)) for a in agents]
    kinds = [int(a.get("kind", 0)) for a in agents]
    if not game.agents:
        game.agents = list(positions)
    teams = teams_in_match(day_data, n)
    if os.environ.get("TT_PLAYERS"):   # test with recorded opponents: they are on the roads, not in "others"
        teams = int(os.environ["TT_PLAYERS"])
    if teams:
        game.players = teams
    statuses = statuses_of(day_data)
    board = board_of(game)
    steps = game.day_steps[day]
    last = day == game.days - 1

    # the day's budget B from now
    if ctx.real_day:
        budget = ctx.real_day[min(day, len(ctx.real_day) - 1)] - CLIENT_MARGIN - (time.time() - T_START)
    else:
        kill = day_data.get("deadline_epoch")
        budget = (kill - time.time()) if isinstance(kill, (int, float)) and kill > 1e9 else 10.0
    budget = max(0.5, budget)

    # past days: our road stays and brands; TC2/TC3 so far (sum of daily brand counts, servings)
    days = {}
    for e in x_history:
        if isinstance(e, dict) and isinstance(e.get("day"), int) and e["day"] < day and isinstance(e.get("day_data"), dict):
            days[e["day"]] = record_of(e["day_data"], e["actions"])
    stays, history = {}, set()
    past_tc2 = past_tc3 = 0
    for k, rec in days.items():
        sk = {int(c): s for c, s in rec["statuses"].items()}
        stays[k] = {c: float(v) for c, v in game.server_stays(rec["positions"], rec["actions"], sk,
                                                               game.day_steps[k]).items()}
        try:
            r_k = replay(game, board, k, rec)
            history |= set(r_k["brands"])
            past_tc2 += len(set(r_k["brands"]))
            past_tc3 += int(r_k["servings"])
        except ReplayError:
            pass
    team = day_data.get("team") or {}
    if isinstance(team.get("distinct_types"), list):
        history |= {int(b) for b in team["distinct_types"]}
    prev1, prev2 = stays.get(day - 1, {}), stays.get(day - 2, {})

    def tc_of(acts) -> dict:
        """TC1-TC3 after today if this plan is the one kept (today's replay is exact: today's traffic is known)."""
        try:
            o = day_replay(game, board, day, positions, fuels, kinds, statuses, acts)
        except Exception:  # noqa: BLE001
            return {}
        b = set(o["brands"])
        return {"tc": [len(history | b), past_tc2 + len(b), past_tc3 + int(o["servings"])],
                "today": [len(b), int(o["servings"])]}

    printed = [None]

    def safety(v):   # contest: ALNS's plans go to the client at once; the judged plan follows
        if not ctx.final_only:
            emit({"actions": v, "src": "alns", **tc_of(v)})
            printed[0] = v

    if ctx.mode == "duo" and not ctx.seq and not ctx.worker:
        log("không có may2.txt (máy 2): hôm nay chỉ chạy ALNS")
        ctx.mode = "alns"
    if ctx.mode in ("alns", "hexa"):   # one solver alone, the whole budget
        if ctx.mode == "alns":
            r = tt_core.run_local("alns", payload, budget, ctx.threads, ctx.alns_state, on_line=safety)
        else:
            r = ctx.hexa_jobs([{"payload": payload, "seconds": budget, "share": 1.0,
                                "state_name": ctx.hexa_state_name, "players": teams or 0}], budget)[0]
        acts = r.get("value") or [[-steps] for _ in range(n)]
        if acts != printed[0]:
            emit({"actions": acts, "src": ctx.mode, **tc_of(acts)})
        info = {"day": day, "mode": ctx.mode, "B": round(budget, 2), "elapsed": r.get("elapsed"), "err": r.get("err")}
        try:
            out = day_replay(game, board, day, positions, fuels, kinds, statuses, acts)
            info.update(b0=len(out["brands"]), s0=out["servings"])
        except ReplayError as exc:
            info["replay"] = str(exc)
        ctx.write_log(info)
        return 0

    # duo
    jc = 0.0 if last else min(2.5, max(1.0, 0.06 * budget))
    cont = jc + CONT_EXTRA
    judge = LAST_TAIL if last else cont + JUDGE_TAIL
    window = max(0.5, budget - judge - (0 if ctx.seq else NET))
    info: dict = {"day": day, "mode": "duo", "seq": ctx.seq, "B": round(budget, 2), "W": round(window, 2),
                  "jc": round(jc, 2)}

    # 1. today: HEXA4U and ALNS
    res: dict[str, dict] = {}
    hexa_job = {"payload": payload, "seconds": window, "share": 1.0, "state_name": ctx.hexa_state_name,
                "players": teams or 0}
    if ctx.seq:
        res["hexa"] = ctx.hexa_jobs([hexa_job], window)[0]
        res["alns"] = tt_core.run_local("alns", payload, window, ctx.threads, ctx.alns_state, on_line=safety)
    else:
        th = threading.Thread(target=lambda: res.__setitem__("hexa", ctx.hexa_jobs([hexa_job], window)[0]),
                              daemon=True)
        th.start()
        res["alns"] = tt_core.run_local("alns", payload, window, ctx.threads, ctx.alns_state, on_line=safety)
        th.join(timeout=max(0.1, window + NET + 1.0))
        res.setdefault("hexa", {"value": None, "err": "late"})
    for k in ("hexa", "alns"):
        info[f"t_{k}"] = res[k].get("elapsed")
        if res[k].get("err"):
            info[f"err_{k}"] = res[k]["err"]


    # 2a. today's exact replay
    cands: dict[str, dict] = {}
    for name in ("alns", "hexa"):
        acts = res[name].get("value")
        if not acts or len(acts) != n:
            continue
        try:
            out = day_replay(game, board, day, positions, fuels, kinds, statuses, acts)
        except ReplayError as exc:
            info[f"bad_{name}"] = str(exc)[:120]
            continue
        cands[name] = {"acts": acts, "out": out, "b0": set(out["brands"]), "s0": out["servings"]}

    # 2b. tomorrow from each candidate's end state, planned by HEXA4U and by ALNS
    t_j = time.time()
    if not last and cands:
        # test mode: the continuation gets its own share, as if the window had been parallel
        left = cont + JUDGE_TAIL if ctx.real_day else budget - (time.time() - T_START)
        c_sec = min(cont, left - JUDGE_TAIL)
        if c_sec >= 0.8:
            hjobs, ajobs, keys = [], [], []
            others = others_scenario(game, day, statuses, prev1, prev2, 2, 1000 + day)
            o0 = others[0] if others else {}
            o1 = others[1] if len(others) > 1 else {}
            cont_dir = ctx.state / "cont"
            shutil.rmtree(cont_dir, ignore_errors=True)
            share = 1.0 / max(1, len(cands))
            for name, c in cands.items():
                sd = {k2: float(v) for k2, v in game.server_stays(positions, c["acts"], statuses, steps).items()}
                pd = {k2: sd.get(k2, 0.0) + o1.get(k2, 0.0) for k2 in set(sd) | set(o1)}
                py = {k2: prev1.get(k2, 0.0) + o0.get(k2, 0.0) for k2 in set(prev1) | set(o0)}
                st1 = game.statuses_from_stays(pd, py)
                pos1, fuel1 = list(c["out"]["positions"]), list(c["out"]["fuels"])
                c["next"] = (pos1, fuel1, st1)
                dd1 = {"day": day + 1, "agents": [{"kind": k2, "pos": p, "fuel": f} for k2, p, f in zip(kinds, pos1, fuel1)],
                       "traffics": [{"pos": cell, "status": s} for cell, s in sorted(st1.items()) if s],
                       "others": day_data.get("others") if isinstance(day_data.get("others"), list) else []}
                xh1 = list(x_history) + [{"day": day, "actions": c["acts"], "day_data": day_data}]
                p1 = {"game_id": f"{ctx.game_id}-cont-{name}", "phase": "day", "x_history": xh1,
                      "responses": {"config": {"status": 200, "data": cfg}, "day": {"status": 200, "data": dd1}}}
                hjobs.append({"payload": p1, "seconds": c_sec, "share": share, "state_name": f"cont/d{day}_{name}",
                              "players": teams or 0})
                ajobs.append({"payload": p1, "seconds": c_sec, "share": share, "state": cont_dir / f"alns_{name}"})
                keys.append(name)
            if ctx.seq:
                rh = ctx.hexa_jobs(hjobs, c_sec)
                ra = ctx.alns_jobs(ajobs)
            else:
                box = {}
                th = threading.Thread(target=lambda: box.__setitem__("h", ctx.hexa_jobs(hjobs, c_sec)), daemon=True)
                th.start()
                ra = ctx.alns_jobs(ajobs)
                th.join(timeout=c_sec + NET + 1.0)
                rh = box.get("h") or [{"value": None, "err": "late"} for _ in hjobs]
            for who, results in (("hexa", rh), ("alns", ra)):
                for name, r in zip(keys, results):
                    acts1 = r.get("value")
                    if not acts1:
                        continue
                    c = cands[name]
                    pos1, fuel1, st1 = c["next"]
                    try:
                        o = day_replay(game, board, day + 1, pos1, fuel1, kinds, st1, acts1)
                    except ReplayError:
                        continue
                    b1, s1 = set(o["brands"]), o["servings"]
                    key = (len(history | c["b0"] | b1), len(b1), s1)
                    if "b1" not in c or key > (len(history | c["b0"] | c["b1"]), len(c["b1"]), c["s1"]):
                        c["b1"], c["s1"], c["by"] = b1, s1, who
    info["t_judge"] = round(time.time() - t_j, 2)

    def value(c):
        b1, s1 = c.get("b1", set()), c.get("s1", 0)
        return (len(history | c["b0"] | b1), len(c["b0"]) + len(b1), c["s0"] + s1, len(c["b0"]), c["s0"])

    if cands:
        pick = max(cands, key=lambda k: (value(cands[k]), k == "alns"))
        actions = cands[pick]["acts"]
    else:
        pick, actions = None, [[-steps] for _ in range(n)]
    for k, c in cands.items():
        info[k] = {"b0": len(c["b0"]), "s0": c["s0"], "b1": len(c.get("b1", ())), "s1": c.get("s1", 0),
                   "by": c.get("by", ""), "v": list(value(c)[:3])}
    info["pick"] = pick
    if actions != printed[0]:
        emit({"actions": actions, "src": pick or "", **tc_of(actions)})
    info["t_total"] = round(time.time() - T_START, 2)
    if pick == "hexa":
        try:
            fix_alns_state(ctx, game, day, positions, actions, statuses, x_history)
        except Exception as exc:
            info["alns_state"] = f"{type(exc).__name__}: {exc}"
    ctx.write_log(info)
    two = " · ".join(f"{k.upper()} {info[k]['v']}" for k in ("alns", "hexa") if k in cands)
    today = " · ".join(f"{k.upper()} {info[k]['b0']} nhãn/{info[k]['s0']} bát" for k in ("alns", "hexa") if k in cands)
    log(f"Trọng tài chọn {(pick or '-').upper()}  (hôm nay: {today}; xét 2 ngày: {two})")
    return 0


def main() -> int:
    payload = json.load(sys.stdin)
    ctx = Ctx(payload)
    day = data_of(payload["responses"].get("day") or {})
    if payload.get("phase") == "select" or not (isinstance(day.get("day"), int) and day.get("agents")):
        return select_types(ctx)
    return plan_day(ctx)


if __name__ == "__main__":
    sys.exit(main())
