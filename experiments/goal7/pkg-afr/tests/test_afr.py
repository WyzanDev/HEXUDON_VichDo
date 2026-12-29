"""Stage 0 acceptance tests A1-A4 for AFR (runs/tanker-schedule-20261124/TEST_PLAN.md).

Run: CF_RUNTIME=experiments/goal7/pkg-afr/runtime .venv/bin/python -m pytest -q experiments/goal7/pkg-afr/tests
A1 compares the pkg-afr runtime with afr_k = 0 against the R9-runtime plans cached in
runs/tanker-schedule-20261124/plans/*_R.json (fixed work, seed 20261111).
"""
from concurrent.futures import ProcessPoolExecutor
import json
import multiprocessing
import os
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[4]
os.environ.setdefault('CF_RUNTIME', str(ROOT / 'experiments/goal7/pkg-afr/runtime'))
sys.path.insert(0, str(ROOT / 'experiments/goal7'))
import cf_afr_day as cf  # noqa: E402

SEED = 20261111
STATES = [('x04', 3), ('x06', 2), ('m2', 4)]
AFR = {'afr_k': 3, 'afr_maxfill': 0.6, 'afr_edf': True}
pytestmark = pytest.mark.skipif(not all(Path(cf.SETS[s][1]).exists() for s, _ in STATES), reason='dumps missing')


def _plan(args):
    key, day, attrs = args
    label, dump, _ = cf.SETS[key]
    board, d, agents, roads, cand, secs = cf.plan_day(label, str(dump), day, SEED, attrs)
    try:
        cf.simulate_day(board, agents, roads, cand.actions, board.day_steps[day])
        ok = None
    except Exception as error:
        ok = repr(error)
    return {'actions': cand.actions, 'error': ok, 'seconds': secs}


@pytest.fixture(scope='module')
def plans():
    jobs = [(k, d, a) for k, d in STATES for a in ({'afr_k': 0}, AFR, AFR)]
    ctx = multiprocessing.get_context('fork')
    with ProcessPoolExecutor(min(8, len(jobs)), mp_context=ctx) as pool:
        out = list(pool.map(_plan, jobs))
    return {(k, d, n): out[3 * s + n] for s, (k, d) in enumerate(STATES) for n in range(3)}


def _cached(key, day):
    return cf.TS / 'plans' / f"{Path(cf.SETS[key][1]).stem}_d{day}_R.json"


@pytest.mark.parametrize('key,day', STATES)
def test_a1_off_equals_r9(plans, key, day):
    cache = _cached(key, day)
    if not cache.exists():
        pytest.skip('no cached R9 plan')
    assert plans[key, day, 0]['actions'] == json.loads(cache.read_text())['actions']


@pytest.mark.parametrize('key,day', STATES)
def test_a2_valid(plans, key, day):
    assert plans[key, day, 1]['error'] is None


@pytest.mark.parametrize('key,day', STATES)
def test_a4_deterministic(plans, key, day):
    assert plans[key, day, 1]['actions'] == plans[key, day, 2]['actions']


@pytest.mark.parametrize('fill', [False, True])
def test_a3_zero_wait(fill):
    from hexudon import hybrid
    from hexudon.models import Agent, Kind
    from hexudon.simulator import simulate_day
    key, day = 'x04', 3
    label, dump_file, _ = cf.SETS[key]
    case = cf.load_case(label)
    dump = json.loads(Path(dump_file).read_text())
    board, history, brands = cf.prefix(case, dump, day)
    d = dump['days'][day]
    agents = [Agent.from_json(a) for a in d['start']]
    roads = {int(p): v for p, v in d['roads'].items()}
    steps = board.day_steps[day]
    goals = hybrid.visits_from_actions(board, agents, json.loads(_cached(key, day).read_text())['actions'])
    saved = {n: getattr(hybrid.Decoder, n) for n in AFR}
    try:
        for n, v in AFR.items():
            setattr(hybrid.Decoder, n, v)
        dec = hybrid.Decoder(board, agents, roads, steps, brands, 0.25, refuel_points=6)
        decoded = dec.decode(goals, fill=fill)
    finally:
        for n, v in saved.items():
            setattr(hybrid.Decoder, n, v)
    res = simulate_day(board, agents, roads, decoded.plan.actions, steps, capture=True)
    fr, limit = res.frames, board.fuel_limit
    tankers = [j for j, a in enumerate(agents) if a.kind == Kind.REFUEL]
    afr = [m for m in decoded.plan.rendezvous if m.get('afr')]
    assert afr, 'no AFR meeting fired: the test would be vacuous'
    for m in afr:
        i, j, cell, t = m['patrol'], m['refueler'], m['pos'], m['step']
        assert j in tankers
        assert fr[t]['agents'][i]['cell'] == cell, m          # patrol arrives at the goal in frame t
        assert fr[t - 1]['agents'][i]['cell'] != cell, m      # ... it did not stand there before (wait 0)
        assert fr[t]['agents'][j]['cell'] == cell, m          # tanker on the cell at the arrival frame
        assert fr[t]['agents'][i]['fuel'] == limit, m         # fill in that frame
        assert fr[t - 1]['agents'][i]['fuel'] < limit, m
    print(f'A3 fill={fill}: {len(afr)} AFR meetings of {len(decoded.plan.rendezvous)}, stats {dec.afr_stats}')
