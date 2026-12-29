"""Deterministic counterfactual day evaluator (goal7 step 0, 18/11/2026).

Question answered: from the SAME day-start state, is an alternative day-d plan better than the incumbent once the
following `horizon` days are played out?

Method:
- The day-d state (agents, served roads) and the history before d come from a maquy_replay DUMP of the incumbent run.
  Opponent traffic comes from the frozen-opponent case rows, exactly as in maquy_replay.
- Both arms simulate day d with their own actions. Days d+1..d+horizon are then planned by the H3S planner IN PROCESS
  with fixed work: no plan_before wall-clock cutoff and no tie time guard, so the result does not depend on machine
  load. Roads follow the official rule (next_roads on own + opponent traffic, true team count). Each arm uses the
  same planner seeds (common random numbers).
- The score per arm and seed is (match types at the end, sum of day types d..d+h, sum of servings d..d+h).
  The script reports the paired difference alt - incumbent per seed.

Usage as a library: evaluate(case_label, dump_file, day, alt_actions, horizon=2, seeds=(1, 2, 3), scale=1.0)
CLI self-test: python experiments/goal7/cf_eval.py selftest
"""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import json
import multiprocessing
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = Path(os.environ['CF_RUNTIME']).resolve() if os.environ.get('CF_RUNTIME') else ROOT / 'deliverables/hexudon-pvp-20261118-h3s/claudesolution/runtime'
sys.path.insert(0, str(RUNTIME))
from hexudon.models import Agent, Board  # noqa: E402
from hexudon.simulator import next_roads, simulate_day  # noqa: E402

CASES = ROOT / 'artifacts/live-maquy-20261117/inputs'


def load_case(label):
    label, _, forced = label.partition('@')
    if '/' in label:
        case = json.loads((ROOT / f'{label}.json').read_text())
    else:
        case = json.loads((CASES / f'{label}.json').read_text())
    if forced:
        case['roles'] = [int(ch) for ch in forced]
    return case


def h3s_settings(seed, scale=1.0):
    from solve import settings
    selected = settings(seed)
    search = selected.planner['search']
    search.update(multiplayer_topup=True, topup_floor=0.5, handoff_single_player=False,
                  coverage_repair_rounds=0, refuel_start_cover_steps=0, tie_rollout=True, tie_guard=False)
    if scale < 1.0:
        from hexudon.lambda_rollout import reduced
        selected.planner['search'] = reduced(search, scale)
    return selected


def opp(case, day):
    return Counter({int(k): v for k, v in case['rows'][day]['opponents'].items()})


def prefix(case, dump, day):
    """History (own + opponent traffic) and collected brands before `day` along the incumbent dump."""
    board = Board.from_json(case['config'])
    history, brands = [], set()
    for k in range(day):
        d = dump['days'][k]
        res = simulate_day(board, [Agent.from_json(a) for a in d['start']], {int(p): v for p, v in d['roads'].items()},
                           d['actions'], board.day_steps[k])
        history.append(res.traffic + opp(case, k))
        brands |= res.brands
    return board, history, brands


def play(args):
    """One arm, one planner seed: simulate day d with `actions`, then plan `horizon` days with fixed work."""
    case_label, dump_file, day, actions, horizon, seed, scale, attrs = (*args, None)[:8] if len(args) == 7 else args
    if attrs:  # arm-specific class attributes for the FUTURE days, e.g. {'hexudon.hybrid.Decoder.handoff_lambda': 2}
        import importlib
        for path, value in attrs.items():
            mod, cls, attr = path.rsplit('.', 2)
            setattr(getattr(importlib.import_module(mod), cls), attr, value)
    from hexudon.native_routes import use_native_routes
    from hexudon.planning import plan
    case = load_case(case_label)
    dump = json.loads(Path(dump_file).read_text())
    board, history, brands = prefix(case, dump, day)
    d = dump['days'][day]
    agents = [Agent.from_json(a) for a in d['start']]
    roads = {int(p): v for p, v in d['roads'].items()}
    res = simulate_day(board, agents, roads, actions, board.day_steps[day])
    history = history + [res.traffic + opp(case, day)]
    brands = brands | res.brands
    types, servings, rows = len(res.brands), res.servings, [[len(res.brands), res.servings]]
    agents = res.agents
    selected = h3s_settings(seed, scale)
    started = time.monotonic()
    for e in range(day + 1, min(len(board.day_steps), day + 1 + horizon)):
        roads_e = next_roads(board, history)
        with use_native_routes():
            cand = plan(selected, board, agents, roads_e, board.day_steps[e], day=e, collected_brands=brands,
                        traffic_history=history)
        r = simulate_day(board, agents, roads_e, cand.actions, board.day_steps[e])
        types += len(r.brands)
        servings += r.servings
        rows.append([len(r.brands), r.servings])
        brands |= r.brands
        history.append(r.traffic + opp(case, e))
        agents = r.agents
    return {'score': [len(brands), types, servings], 'days': rows, 'seconds': round(time.monotonic() - started, 1)}


def evaluate(case_label, dump_file, day, alt_actions, *, horizon=2, seeds=(1, 2, 3), scale=1.0, workers=4,
             incumbent_actions=None, alt_attrs=None, inc_attrs=None):
    dump = json.loads(Path(dump_file).read_text())
    inc = incumbent_actions if incumbent_actions is not None else dump['days'][day]['actions']
    jobs = [(case_label, str(dump_file), day, acts, horizon, s, scale, attrs) for s in seeds
            for acts, attrs in ((inc, inc_attrs or {}), (alt_actions, alt_attrs or {}))]
    ctx = multiprocessing.get_context('fork')
    with ProcessPoolExecutor(workers, mp_context=ctx) as pool:
        out = list(pool.map(play, jobs))
    per_seed = []
    for k, s in enumerate(seeds):
        a, b = out[2 * k], out[2 * k + 1]
        per_seed.append({'seed': s, 'incumbent': a, 'alternative': b,
                         'diff': [y - x for x, y in zip(a['score'], b['score'])]})
    mean = [sum(p['diff'][i] for p in per_seed) / len(per_seed) for i in range(3)]
    return {'case': case_label, 'day': day, 'horizon': horizon, 'scale': scale, 'per_seed': per_seed, 'mean_diff': mean}


if __name__ == '__main__' and len(sys.argv) > 1 and sys.argv[1] == 'selftest':
    # Determinism: the same incumbent as both arms must give a zero diff, and two runs must agree exactly.
    H = ROOT / 'artifacts/live-maquy-20261117/hf'
    dump = H / 'probe-dump/maquy_x04_rare_brand_far.json'
    inc = json.loads(dump.read_text())['days'][3]['actions']
    t = time.monotonic()
    r1 = evaluate('maquy_x04_rare_brand_far', dump, 3, inc, horizon=2, seeds=(1, 2), scale=float(os.environ.get('SCALE', 1)))
    r2 = evaluate('maquy_x04_rare_brand_far', dump, 3, inc, horizon=2, seeds=(1, 2), scale=float(os.environ.get('SCALE', 1)))
    same = [p['incumbent']['score'] for p in r1['per_seed']] == [p['incumbent']['score'] for p in r2['per_seed']]
    zero = all(p['diff'] == [0, 0, 0] for p in r1['per_seed'] + r2['per_seed'])
    print(json.dumps({'repeat_identical': same, 'self_diff_zero': zero,
                      'scores': [p['incumbent']['score'] for p in r1['per_seed']],
                      'secs_per_arm': [p['incumbent']['seconds'] for p in r1['per_seed']],
                      'wall': round(time.monotonic() - t, 1)}))
