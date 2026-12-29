"""Offline traffic diagnostic only. Run from project root with -B, see README."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import json
import sys
import zipfile

root = Path(__file__).parent
base = Path("deliverables/hexudon-trongtai-20261209")
hexa = base / "hexudon-tt/HEXA_4U"
sys.path[:0] = [str(hexa), str(base / "host/hexudon_host_20261207/src")]
from core.simulator import GameConfig, DayState, simulate_day
from hexa import solver
from hexa.game import Game, ROAD_STEPS
from hexa.host_solver import teams_in_match
from hexa.traffic import others_scenario

source = Path("external/host_20261207/hexudon_host_20261207/storage/replays")
engine = replace(solver.get_engine("hexa4u"), day_window=1)
assert engine.bin.resolve() == (hexa / "hexa4u/bin/hexa4u").resolve()
budget = 0.2
cache = root / "projections.jsonl"
generate = sys.argv[1:] == ["--generate"]
assert generate or not sys.argv[1:]


def sha(p):
    return sha256(p.read_bytes()).hexdigest()


def archive():
    p = Path("hexthi.zip")
    with zipfile.ZipFile(p) as z:
        assert z.testzip() is None
        files = [f for f in z.infolist() if not f.is_dir()]
        print("archive", sha(p), "entries", len(z.infolist()), "files", len(files),
              "log paths", sum("/runs/" in f.filename or "/logs/" in f.filename for f in files),
              "name matches", sum(b"vichdo" in z.read(f).lower() for f in files))
        for f in ("hexa4u/core/hexa4u.cpp", "hexa/solver.py", "hexa/game.py", "hexa/traffic.py", "hexa4u/bin/hexa4u"):
            assert (hexa / f).read_bytes() == z.read("hexthi/hexa_repo/" + f)
            print("identical", f, sha(hexa / f))


def team_counts(g):
    cars = [{"pos": p, "kind": 0} for p in g.agents]
    teams = [{"id": str(i), "agents": cars} for i in range(g.players-1)]
    flat = [a for t in teams for a in t["agents"]]
    assert teams_in_match({"others": flat}, len(cars)) == g.players
    return teams_in_match({"others": teams}, len(cars))


def maps():
    with zipfile.ZipFile("deliverables/PROCON_TT.zip") as z:
        f = hexa / "hexa/host_solver.py"
        assert z.read("PROCON_TT/hexudon-tt/HEXA_4U/hexa/host_solver.py") == f.read_bytes()
        print("team counter", sha(f))
    p = Path("maps-vn-2026.zip")
    fields = set("startsAt daySeconds daySteps map spots agents fuelLimits players busyThreshold "
                 "jammedThreshold agent_selection_time_limit allow_decorative_islands".split())
    with zipfile.ZipFile(p) as z:
        assert z.testzip() is None
        print("maps", sha(p), "entries", len(z.infolist()))
        print("map vehicles players(flat) grouped(synthetic) brands TC2-ceiling shortest-day(1-based) steps seconds busy jammed")
        for name in sorted(z.namelist()):
            raw = z.read(name)
            cfg = json.loads(raw)
            keys = {"width", "height", "cells"}
            if name == "M13-G1.json":
                keys.update(("highlight_cells", "highlight_border"))
            assert set(cfg) == fields and set(cfg["map"]) == keys
            assert all(set(s) <= {"pos","brand","stocks","name"} for s in cfg["spots"])
            assert all(isinstance(a,int) for a in cfg["agents"])
            assert not any(t in json.dumps(cfg, ensure_ascii=False).lower() for t in ("iuh","vichdo"))
            g = Game.from_config(cfg)
            brands = len({s["brand"] for s in g.spots if s["stocks"] > 0})
            days = [i+1 for i, s in enumerate(g.day_steps) if s == min(g.day_steps)]
            assert len(set(g.day_seconds)) == 1
            print(name, len(g.agents), g.players, team_counts(g), brands, brands*g.days,
                  days, min(g.day_steps), g.day_seconds[0], g.busy, g.jammed)


def snapshot(g, day, team, road, approximate=False):
    agents = team["frames"][0]["agents"]
    pos = tuple(a["cell"] for a in agents)
    kinds = tuple(team["kinds"])
    fuel = tuple(0 if k else g.fuel_limit for k in kinds) if approximate else tuple(a["fuel"] for a in agents)
    return DayState(day, g.day_steps[day], pos, fuel, kinds, road)


def planner_input(g, state, seed):
    return solver.build_input(g, mode=0, day=state.day, types=list(state.types),
                              positions=list(state.positions), fuels=list(state.fuels), statuses=state.road_state,
                              our_prev={}, others=[{}], history_brands=set(), threads=1, seconds=budget,
                              seed=seed, engine=engine)


def project(job):
    key, g, state, seed = job
    text = planner_input(g, state, seed)
    plan = solver.run(text, len(state.types), timeout=budget+1.5, engine=engine)
    assert plan["cut"] is None, (key, plan["cut"])
    return dict(key=key, seed=seed, input=sha256(text.encode()).hexdigest(), actions=plan["actions"])


def fit(g, d, roads, own, approx):
    # Infer yesterday's fraction of opponent traffic consistent with observed categories.
    out = Counter()
    limits = [0., g.players*g.busy, g.players*g.jammed, float("inf")]
    for c, value in roads.items():
        known = own[d-1][c] + own[d-2][c]
        y, old = approx[d-1][c], approx[d-2][c]
        share = y / (y + old) if y + old else 1 / min(d, 2) if d else 0
        both = max(0., min(limits[value+1]-1e-6-known, max(y+old, limits[value]-known)))
        out[c] = both * share
    return out


def errors(pred, target, used):
    values = Counter()
    for c, v in target.items():
        u = pred[c]
        values["cells"] += int(u != v)
        values["wrong"] += used[c] * (u != v)
        values["under"] += used[c] * (u < v)
        values["abs"] += used[c] * abs(ROAD_STEPS[u] - ROAD_STEPS[v])
    return values


def run(pool, handle):
    rows = iter(handle) if not generate else None
    names = ["TT", "H", "TT_grouped"]
    totals = {k: Counter() for k in names}
    n, moves, days, wins, count = 0, 0, 0, 0, 0
    for p in sorted(source.glob("????????-*.json")):
        x = json.loads(p.read_text())
        if "huy" not in x["teams"]:
            continue
        g = Game.from_config(x["map_config"])
        assert g.players == len(x["teams"])
        grouped = replace(g, players=team_counts(g))
        cfg = GameConfig.from_snapshot({"responses": {"config": {"data": x["map_config"]}}})
        replay = x["replay"]["days"]
        hist = {(a["day"], a["team_id"]): a["plan"] for a in x["gactions"]["actions"]}
        own, sims = ({-1:Counter(), -2:Counter()} for _ in range(2))
        scores = {k: Counter() for k in names}
        path = p.stem[:8]
        def traffic(d):
            return {int(k): v for k, v in replay[d]["road_condition"].items()}
        def us(d):
            return next(t for t in replay[d]["teams"] if t["team_id"] == "huy")
        for d in range(g.days-1):
            actual, t = traffic(d), us(d)
            assert t["submitted"]
            mine = snapshot(g, d, t, actual)
            act = hist[d, "huy"]
            replayed = simulate_day(cfg, mine, act, mode="server", record_frames=True, record_collection_events=True)
            assert replayed["frames"] == t["frames"]
            own[d] = Counter(g.server_stays(mine.positions, act, actual, mine.step_limit))
            jobs = [(f"{path}:{d}:{i}", g, snapshot(g, d, other, actual, True), 100*(1+d) + 10*i)
                    for i, other in enumerate(replay[d]["teams"]) if other["team_id"] != "huy"]
            plans = pool.map(project, jobs) if generate else (json.loads(next(rows)) for job in jobs)
            sims[d] = Counter()
            for (key, _, state, seed), plan in zip(jobs, plans, strict=True):
                assert plan["key"] == key and plan["seed"] == seed
                assert plan["input"] == sha256(planner_input(g, state, seed).encode()).hexdigest()
                simulate_day(cfg, state, plan["actions"], mode="server")
                sims[d].update(g.server_stays(state.positions, plan["actions"], actual, state.step_limit))
                if generate:
                    print(json.dumps(plan, separators=(",", ":")), file=handle, flush=True)
                n += 1
            y, now = others_scenario(g, d, actual, own[d-1], own[d-2], 2, 1000+d)
            baseline = g.statuses_from_stays(own[d]+Counter(now), own[d-1]+Counter(y))
            h = g.statuses_from_stays(own[d]+Counter({c: .95*v for c,v in sims[d].items()}),
                                      own[d-1]+fit(g, d, actual, own, sims))
            y2, now2 = others_scenario(grouped, d, actual, own[d-1], own[d-2], 2, 1000+d)
            biased = grouped.statuses_from_stays(own[d]+Counter(now2), own[d-1]+Counter(y2))
            # Future observations enter only below this point, for scoring.
            target, future = traffic(d+1), us(d+1)
            fr = future["frames"]
            used = Counter(a["cell"] for f1, f2 in zip(fr, fr[1:]) for a, b in zip(f1["agents"], f2["agents"])
                           if a["cell"] != b["cell"] and a["cell"] in actual) if future["submitted"] else Counter()
            moves += sum(used.values())
            days += 1
            errs = {k: errors(pred, target, used) for k, pred in zip(names, (baseline,h,biased), strict=True)}
            for k in names:
                scores[k].update(errs[k])
            if (path, d+1) in (("20f201dd", 6), ("4f0b2eee", 2)):
                print("incoming day index", path, d+1, "road moves", sum(used.values()), {k:dict(v) for k,v in errs.items()})
                check_cover(path, h, baseline, target, cfg, snapshot(g, d+1, future, target))
        print(path, sha(p), {k:dict(v) for k,v in scores.items()})
        for k in names:
            totals[k].update(scores[k])
        count += 1
        wins += int(scores["H"]["abs"] < scores["TT"]["abs"])
    if not generate:
        assert next(rows, None) is None
    assert (n, days, moves) == (276, 108, 18583)
    assert (totals["TT"]["abs"], totals["TT"]["under"], totals["TT"]["wrong"]) == (3904,1023,3279)
    print("plans", n, "transitions", days, "moves", moves, "lower abs", wins, "of", count)
    print("total", {k:dict(v) for k,v in totals.items()})
    print("screen", totals["H"]["abs"] <= .9 * totals["TT"]["abs"] and totals["H"]["under"] <= totals["TT"]["under"])


def check_cover(path, h, baseline, real, cfg, state):
    from coverage import shortest, fullcheck
    spots = sorted(c for c,_,_ in cfg.spots)
    missing, drop = (959, (850, 718, 720, 757)) if path == "4f0b2eee" else (174, ())
    nodes = spots + list(state.positions)
    print("H coverage, time only")
    fullcheck(state, None, spots, missing, shortest(cfg, state, h, nodes), drop, False,
              shortest(cfg, state, real, nodes))
    if path != "4f0b2eee":
        return
    tours = [(883,850,718,494,526,496,432,536,570,571,540,638,959), (883,757,720,384,303,179,148,183),
             (883,901,964,705,740,7,3,33), (883,101,311,250,381,351)]
    assert set(spots) == set().union(*tours)
    for name, traffic in (("TT",baseline), ("H",h), ("real",real)):
        dist = shortest(cfg, state, traffic, spots)
        print("witness", name, [sum(dist[a,b] for a,b in zip(t,t[1:])) for t in tours])


if __name__ == "__main__":
    archive()
    maps()
    with ThreadPoolExecutor(max_workers=4) as pool, cache.open("x" if generate else "r") as f:
        run(pool, f)
    print("cache", sha(cache))
