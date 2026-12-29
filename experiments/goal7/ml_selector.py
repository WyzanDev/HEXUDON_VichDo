"""[ML-B variant: tomorrow's roads predicted by the leave-one-map-out GBDT; see forecast_ml.py]
Cheap selector (planner scale 0.25, 1-day lookahead) with ONLY the information H3S has at play time
(goal7, 18/11/2026).

Differences from cheap_selectors.py (which forecast tomorrow's roads from the TRUE opponent traffic):
- Tomorrow's roads = next_roads on inferred_history(own traffic, today's served road states) + the plan's traffic,
  as tie_rollout does in H3S.
- Team count: true count when the case serves it (BR12); on maquy (served players = 1) the H3S road lower bound,
  taken as a running max over days 1..d, like solver_state.
The truth labels (4 seeds, horizon 2, true roads) come from ub-multi.jsonl.
Usage: python experiments/goal7/realistic_selector.py <ub-multi.jsonl> <out.jsonl>
"""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
import json
import multiprocessing
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cf_eval import RUNTIME, h3s_settings, load_case  # noqa: E402
from ub_multi import H, MAPS, S, plan_day  # noqa: E402
from hexudon.models import Agent, Board  # noqa: E402
from hexudon.simulator import next_roads, simulate_day  # noqa: E402

sys.path.insert(0, str(RUNTIME))
from pvp_solver import inferred_history, road_lower_bound  # noqa: E402
import pickle  # noqa: E402
from forecast_feats import day_rows, static  # noqa: E402

LOMO = Path(__file__).resolve().parents[2] / 'artifacts/live-maquy-20261117/ml/lomo'


def model_for(map_name):
    key = map_name.split('maquy_')[-1] if map_name.startswith('maquy_') else map_name[len('br12_'):]
    for f in LOMO.glob('*.pkl'):
        if key in f.name:
            return pickle.load(open(f, 'rb'))
    raise KeyError(map_name)

SEEDS = (101, 102)


def roll(args):
    label, dump_file, day, actions, seed = args
    from hexudon.native_routes import use_native_routes
    from hexudon.planning import plan
    case = load_case(label)
    dump = json.loads(Path(dump_file).read_text())
    board = Board.from_json(case['config'])
    own, brands, players = [], set(), board.players
    for k in range(day):
        d = dump['days'][k]
        r = simulate_day(board, [Agent.from_json(a) for a in d['start']], {int(p): v for p, v in d['roads'].items()},
                         d['actions'], board.day_steps[k])
        own.append(Counter(r.traffic))
        brands |= r.brands
    roads = {int(p): v for p, v in dump['days'][day]['roads'].items()}
    if case.get('served_players') == 1:
        one = replace(board, players=1)
        players = 1
        for k in range(1, day + 1):
            rk = {int(p): v for p, v in dump['days'][k]['roads'].items()}
            players = max(players, road_lower_bound(one, own[:k], rk))
    seen = replace(board, players=players)
    hist = inferred_history(seen, own, roads) if own else None
    agents = [Agent.from_json(a) for a in dump['days'][day]['start']]
    res = simulate_day(board, agents, roads, actions, board.day_steps[day])
    nhist = [*hist, res.traffic] if hist is not None else None
    served = [{int(p): v for p, v in dump['days'][k]['roads'].items()} for k in range(day + 1)]
    cells, rows, _ = day_rows(board, players, served, [*own, Counter(res.traffic)], day, len(board.day_steps),
                              static(board, sorted(served[0])))
    pred = model_for(dump['label']).predict(rows)
    nroads = {p: int(v) for p, v in zip(cells, pred)}
    with use_native_routes():
        cand = plan(h3s_settings(seed, 0.25), seen, res.agents, nroads, board.day_steps[day + 1], day=day + 1,
                    collected_brands=brands | res.brands, traffic_history=nhist)
    nxt = cand.result
    return [len(brands | res.brands | nxt.brands), len(res.brands) + len(nxt.brands), res.servings + nxt.servings], players


def main(src, out):
    labels = {name: label for label, name in MAPS}
    ctx = multiprocessing.get_context('fork')
    for line in open(src):
        r = json.loads(line)
        if r['same']:
            continue
        label, dump_file, day = labels[r['map']], H / f"{r['map']}.json", r['day']
        with ProcessPoolExecutor(2, mp_context=ctx) as pool:
            (inc, _), (alt, _) = pool.map(plan_day, [(label, dump_file, day, S), (label, dump_file, day, S + 1)])
        jobs = [(label, str(dump_file), day, a, s) for s in SEEDS for a in (inc, alt)]
        with ProcessPoolExecutor(4, mp_context=ctx) as pool:
            res = list(pool.map(roll, jobs))
        diffs = [[y - x for x, y in zip(res[2 * k][0], res[2 * k + 1][0])] for k in range(len(SEEDS))]
        rec = {'map': r['map'], 'day': day, 'truth': r['diffs'], 'diffs': diffs, 'players': res[0][1]}
        with open(out, 'a') as fh:
            fh.write(json.dumps(rec) + '\n')
        print(r['map'][:20], day, 'players', res[0][1], diffs, flush=True)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
