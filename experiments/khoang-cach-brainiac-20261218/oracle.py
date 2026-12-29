#!/usr/bin/env python3
"""H1 step 0: how much a judge that knew tomorrow's true traffic would gain over hexthi's judge (CONTRACT.md).

For one game played by arena_h1.py (ghost environment) and every day d before the last with at least two judge
candidates:
  1. rebuild the arena's day chain from the submitted plans with jp_rules (dawn cells, fuel, road statuses, our road
     stays) and check it against what the client saw that morning (the day's candidate dump);
  2. for each candidate k: replay day d from the dawn state, take tomorrow's road statuses, let HEXA4U plan day d+1
     from k's end state (hexthi's own judge planner, hexa5.duo.run_a, --seconds with --threads), replay that plan with
     jp_rules and score both days in the official order: match brands, brand-days, servings;
       --traffic true      tomorrow's TRUE statuses, derived exactly as the arena does (ghost stays of d and d-1, plus
                           k's own stays on d and our submitted stays on d-1): the oracle (phase 1, oracle.json);
       --traffic forecast  the judge's own forecast of tomorrow for k (dumped by the instrumented host): a judge with
                           longer rollouts and the same forecast (phase 2, oracle_forecast.json; needs oracle.json, whose
                           true values score its picks);
  3. two rollout seeds per candidate. A pick made with one seed is scored with the other seed's true values, and the
     two directions are averaged (cross-fitting), so no gain comes from choosing the luckiest rollout.

    python3 -I oracle.py --run RUN_DIR --map MAP.json --ghost GHOST.json [--traffic true|forecast]
                         [--seconds 20] [--threads 0] [--days D ...]

Resumable: finished days are kept in RUN_DIR/oracle[_forecast].partial.json. Logs: RUN_DIR/oracle.log.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
JP = ROOT / "experiments/jp-rules-20261218"
H1 = ROOT / "versions/hexthi-jp-20261218-h1"
sys.path[:0] = [str(JP), str(H1 / "hexa_repo"), str(H1 / "hexa_repo/src")]
os.environ.setdefault("HEXA4U_BIN", str(H1 / "hexa_repo/hexa4u/bin/hexa4u"))

import jp_rules as jp  # noqa: E402

SEEDS = (11, 23)


def ikeys(d) -> dict:
    return {int(k): v for k, v in (d or {}).items()}


def add(*ds: dict) -> dict:
    out: dict = {}
    for d in ds:
        for k, v in d.items():
            out[k] = out.get(k, 0) + v
    return out


def ghost_stays(ghost: dict, d: int) -> dict:
    if d < 0:
        return {}
    days = ghost["days"]
    return ikeys((days[str(d)] if isinstance(days, dict) else days[d])["stays"])


def load_dumps(run: Path) -> dict[int, dict]:
    out = {}
    for f in sorted(run.glob("client_runs/*/run-*/hexa_state/h1_cands/day-*.json")):
        d = json.loads(f.read_text())
        out[int(d["day"])] = d
    return out


def day_chain(start: list[int], board, cfg: dict, ghost: dict, result: dict) -> list[dict]:
    """Every played day as the arena resolved it (arena.Arena.resolve_day and status_for, ghost environment)."""
    players, busy, jammed = int(cfg.get("players") or 1), int(cfg["busyThreshold"]), int(cfg["jammedThreshold"])
    kinds = [int(k) for k in result["types"]]
    pos, fuel = [int(c) for c in start], [board.fuel_limit] * len(start)
    ours: list[dict] = []
    history: set = set()
    out = []
    for e in result["days"]:
        d = int(e["day"])

        def tot(k):
            return {} if k < 0 else add(ghost_stays(ghost, k), ours[k])

        st = jp.statuses(board, tot(d - 1), tot(d - 2), players, busy, jammed)
        r = jp.simulate_day(board, pos, fuel, kinds, st, e["actions"], int(e["steps"]))
        out.append({"day": d, "pos": list(pos), "fuel": list(fuel), "kinds": kinds, "status": st,
                    "history": set(history), "acts": e["actions"], "stays": dict(r.stays),
                    "brands": set(r.brands), "servings": r.servings, "valid": bool(e.get("valid_plan", True))})
        ours.append(dict(r.stays))
        history |= r.brands
        pos, fuel = list(r.positions), list(r.fuels)
    return out


def check_dawn(ch: dict, dump: dict) -> list[str]:
    """What differs between the rebuilt dawn of a day and what the client was told that morning."""
    errs = []
    if [int(c) for c in dump["positions"]] != ch["pos"]:
        errs.append("positions")
    if [int(k) for k in dump["kinds"]] != ch["kinds"]:
        errs.append("kinds")
    pf = [int(f) for f, k in zip(dump["fuels"], ch["kinds"]) if k == 0]
    cf = [int(f) for f, k in zip(ch["fuel"], ch["kinds"]) if k == 0]
    if pf != cf:
        errs.append("fuels")
    ds = ikeys(dump["statuses"])
    if any(int(ds.get(c, 0)) != int(ch["status"].get(c, 0)) for c in set(ds) | set(ch["status"])):
        errs.append("statuses")
    if {int(b) for b in dump.get("history") or []} != ch["history"]:
        errs.append("history")
    return errs


def lexi_best(vals: dict, i: int, pick: str) -> str:
    """The candidate with the best value under rollout seed i (ties go to the judge's pick, then by name)."""
    return max(vals, key=lambda k: (tuple(vals[k][i]), k == pick, k))


def diff(a, b) -> list:
    return [x - y for x, y in zip(a, b)]


def cross_gain(choose: dict, score: dict, pick: str) -> dict:
    """Pick with seed i of `choose`, score with seed 1-i of `score` (true values), against the judge's pick."""
    c0, c1 = lexi_best(choose, 0, pick), lexi_best(choose, 1, pick)
    g1 = diff(score[c0][1], score[pick][1])
    g0 = diff(score[c1][0], score[pick][0])
    return {"choice_seed0": c0, "choice_seed1": c1, "gain_seed1": g1, "gain_seed0": g0,
            "cross": [(x + y) / 2 for x, y in zip(g0, g1)], "agree": c0 == pick and c1 == pick}


def naive_gain(vals: dict, pick: str) -> dict:
    """Best mean of both seeds minus the judge's pick: an upper bound that keeps the luck of the best rollout."""
    mean = {k: [(x + y) / 2 for x, y in zip(v[0], v[1])] for k, v in vals.items()}
    best = max(mean, key=lambda k: (tuple(mean[k]), k == pick, k))
    return {"naive_best": best, "naive": diff(mean[best], mean[pick])}


def rollout(game, board, d1: int, kinds, pos1, fuel1, st1, prev1, prev2, history, seconds, threads, seed, lf):
    """HEXA4U plans day d1 like hexthi's judge does (run_a), replayed with jp_rules; an unusable plan waits all day."""
    from hexa5 import duo
    t = time.time()
    steps = game.day_steps[d1]
    acts, err = None, ""
    try:
        acts = duo.run_a(game, d1, kinds, pos1, fuel1, st1, prev1, prev2, history, seconds, threads, seed, None,
                         lf)["actions"]
    except Exception as exc:   # no plan: the team waits all day (A55)
        err = f"{type(exc).__name__}: {exc}"
    r = None
    if acts is not None:
        try:
            r = jp.simulate_day(board, pos1, fuel1, kinds, st1, acts, steps)
        except jp.InvalidPlan as exc:
            err = f"invalid: {exc.reason}"
    if r is None:
        r = jp.simulate_day(board, pos1, fuel1, kinds, st1, [[-steps] for _ in kinds], steps)
    return r, err, round(time.time() - t, 2)


def summarize(days_out: list, mode: str, checks: dict) -> dict:
    done = [r for r in days_out if "cross" in r]
    s = {"decision_days": len(done), "skipped": len(days_out) - len(done),
         "cross_sum": [round(sum(r["cross"][i] for r in done), 2) for i in range(3)],
         "days_cross_tc2_positive": sum(1 for r in done if r["cross"][1] > 0),
         "days_cross_tc2_negative": sum(1 for r in done if r["cross"][1] < 0),
         "days_cross_tc1_negative": sum(1 for r in done if r["cross"][0] < 0),
         "judge_agrees": sum(1 for r in done if r["agree"]),
         "chain_mismatch_days": [d for d, e in checks.items() if e],
         "replay_mismatches": sum(1 for r in done for c in r["candidates"].values()
                                  if not c.get("replay_matches_dump", True)),
         "rollout_errors": sum(1 for r in done for c in r["candidates"].values() for x in c["runs"] if x["err"])}
    if mode == "true":
        s["naive_sum"] = [round(sum(r["naive"][i] for r in done), 2) for i in range(3)]
        s["seed_disagreement_days"] = sum(1 for r in done if r["choice_seed0"] != r["choice_seed1"])
    return s


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--map", type=Path, required=True)
    ap.add_argument("--ghost", type=Path, required=True)
    ap.add_argument("--traffic", choices=("true", "forecast"), default="true")
    ap.add_argument("--seconds", type=float, default=20.0)
    ap.add_argument("--threads", type=int, default=0)
    ap.add_argument("--days", type=int, nargs="*")
    a = ap.parse_args()
    from hexa.game import Game

    mode = a.traffic
    name = "oracle" if mode == "true" else "oracle_forecast"
    cfg = {k: v for k, v in json.loads(a.map.read_text()).items() if not k.startswith("_")}
    ghost = json.loads(a.ghost.read_text())
    result = json.loads((a.run / "result.json").read_text())
    board = jp.Board.from_config(cfg)
    players, busy, jammed = int(cfg.get("players") or 1), int(cfg["busyThreshold"]), int(cfg["jammedThreshold"])
    threads = a.threads or os.cpu_count() or 1
    chain = day_chain(list(Game.from_config(cfg).agents), board, cfg, ghost, result)
    dumps = load_dumps(a.run)
    true_days = {}
    if mode == "forecast":
        true_days = {r["day"]: r for r in json.loads((a.run / "oracle.json").read_text())["days"] if "cross" in r}
    log = open(a.run / "oracle.log", "a", encoding="utf-8")
    lf = open(a.run / "oracle_core.log", "a", encoding="utf-8")

    def say(msg: str) -> None:
        line = f"{time.strftime('%H:%M:%S')} [{mode}] {msg}"
        print(line, flush=True)
        log.write(line + "\n")
        log.flush()

    meta = {"run": str(a.run), "map": str(a.map), "ghost": str(a.ghost), "traffic": mode, "seconds": a.seconds,
            "threads": threads, "seeds": list(SEEDS), "players": players,
            "started": time.strftime("%Y-%m-%d %H:%M:%S"),
            "game": {k: result.get(k) for k in ("tc1", "tc2", "tc3", "status")}}
    checks = {str(d): check_dawn(chain[d], dumps[d]) for d in sorted(dumps) if d < len(chain)}
    for d, errs in checks.items():
        if errs:
            say(f"day {d}: the rebuilt chain differs from the client's morning in {errs}")
    partial = a.run / f"{name}.partial.json"
    done_days = {r["day"]: r for r in json.loads(partial.read_text())} if partial.exists() else {}
    days_out = []
    for d in sorted(dumps):
        dump = dumps[d]
        if d + 1 >= len(chain) or dump.get("last") or (a.days and d not in a.days):
            continue
        if d in done_days:
            days_out.append(done_days[d])
            continue
        cands, pick = dump.get("cands") or {}, dump.get("pick")
        ch = chain[d]
        submitted = next((k for k, c in cands.items() if c["acts"] == ch["acts"]), None)
        row = {"day": d, "n": len(cands), "pick": pick, "submitted": submitted, "chain_errors": checks.get(str(d)),
               "candidates": {}}
        skip = "fewer than two candidates" if len(cands) < 2 else "no pick" if pick not in cands else ""
        if mode == "forecast" and not skip:
            if d not in true_days:
                skip = "no true values for this day"
            elif any(c.get("st1_forecast") is None for c in cands.values()):
                skip = "a candidate has no judge forecast"
        if skip:
            row["skip"] = skip
            days_out.append(row)
            say(f"day {d}: skipped ({skip})")
            continue
        game = Game.from_config(cfg)
        game.players = int(dump.get("players") or players)
        steps = game.day_steps[d]
        kinds, history = ch["kinds"], ch["history"]
        ours_y = chain[d - 1]["stays"] if d >= 1 else {}
        rows = {}
        for k, c in cands.items():
            r0 = jp.simulate_day(board, ch["pos"], ch["fuel"], kinds, ch["status"], c["acts"], steps)
            same = sorted(r0.brands) == sorted(int(b) for b in c["b0"]) and r0.servings == c["s0"] \
                and list(r0.positions) == [int(x) for x in c["end_positions"]]
            true1 = jp.statuses(board, add(ghost_stays(ghost, d), r0.stays), add(ghost_stays(ghost, d - 1), ours_y),
                                players, busy, jammed)
            fc = {cell: int(s) for cell, s in ikeys(c.get("st1_forecast")).items()}
            st1 = true1 if mode == "true" else {cell: fc.get(cell, 0) for cell in board.roads}
            wrong = sum(1 for cell in board.roads if fc.get(cell, 0) != int(true1.get(cell, 0))) if fc else None
            h1 = history | r0.brands
            v, runs = [], []
            for seed in SEEDS:
                r1, err, secs = rollout(game, board, d + 1, kinds, list(r0.positions), list(r0.fuels), st1,
                                        {x: float(y) for x, y in r0.stays.items()},
                                        {x: float(y) for x, y in ours_y.items()}, h1, a.seconds, threads, seed, lf)
                v.append([len(h1 | r1.brands), len(r0.brands) + len(r1.brands), r0.servings + r1.servings])
                runs.append({"seed": seed, "b1": len(r1.brands), "s1": r1.servings, "err": err, "secs": secs})
            rows[k] = {"v": v, "b0": len(r0.brands), "s0": r0.servings, "replay_matches_dump": same,
                       "forecast_wrong_roads": wrong, "true_jammed": sum(1 for s in true1.values() if s == 2),
                       "forecast_jammed": sum(1 for s in fc.values() if s == 2) if fc else None,
                       "judge_value": c.get("value"), "runs": runs}
            say(f"day {d} cand {k}{'*' if k == pick else ''}: today {len(r0.brands)}/{r0.servings} "
                f"two days {v[0]} {v[1]} forecast wrong roads {wrong}")
        row["candidates"] = rows
        vals = {k: r["v"] for k, r in rows.items()}
        if mode == "true":
            row.update(cross_gain(vals, vals, pick))
            row.update(naive_gain(vals, pick))
        else:
            tv = {k: r["v"] for k, r in true_days[d]["candidates"].items()}
            row.update(cross_gain({k: vals[k] for k in tv}, tv, pick))
            row["oracle_choices"] = [true_days[d]["choice_seed0"], true_days[d]["choice_seed1"]]
        days_out.append(row)
        partial.write_text(json.dumps([r for r in days_out if "cross" in r or "skip" in r]))
        say(f"day {d}: pick {pick}, choices {row['choice_seed0']}/{row['choice_seed1']}, cross gain {row['cross']}")
    summary = summarize(days_out, mode, checks)
    out = {"meta": meta, "summary": summary, "chain_checks": checks, "days": days_out,
           "finished": time.strftime("%Y-%m-%d %H:%M:%S")}
    (a.run / f"{name}.json").write_text(json.dumps(out, indent=1) + "\n")
    say(f"summary {json.dumps(summary)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
