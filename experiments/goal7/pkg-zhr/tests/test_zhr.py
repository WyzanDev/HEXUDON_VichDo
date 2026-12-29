"""ZHR Stage 0 checks Z1-Z5 (24/11/2026).

pytest: CF_RUNTIME=experiments/goal7/pkg-zhr/runtime .venv/bin/python -m pytest -q experiments/goal7/pkg-zhr/tests
report: CF_RUNTIME=... .venv/bin/python -I experiments/goal7/pkg-zhr/tests/test_zhr.py OUT.json [--z1]
Z1 plans three days with fixed work in the R9 and the pkg-zhr runtimes (separate processes, ~minutes); it runs in pytest
only with ZHR_Z1=1.
"""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path('/home/ubuntu/Documents/PROCON')
PKG = Path(__file__).resolve().parents[1]
os.environ.setdefault('CF_RUNTIME', str(PKG / 'runtime'))
sys.path.insert(0, str(ROOT / 'experiments/goal7'))
import cf_eval  # noqa: E402
from hexudon.models import Agent, Board  # noqa: E402
from hexudon.simulator import simulate_day  # noqa: E402
from hexudon.handoff_repair import repair_day  # noqa: E402

PROBE = ROOT / 'artifacts/live-maquy-20261119/runs/stranding-20261124'
R9_RUNTIME = ROOT / 'deliverables/hexudon-pvp-20261119-h3s-r9/claudesolution/runtime'
EXPECTED = {('x03', 2): ('PART', 0), ('x03', 4): ('MM0', 2), ('x03', 5): ('MM0', 2), ('x03', 6): ('MM0', 0),
            ('x03', 7): ('PART', 0), ('x09', 0): ('MM0', 2), ('x09', 5): ('MM0', 3), ('y02', 4): ('MM0', 0),
            ('br12m10', 0): ('PART', 3)}  # rule_zero_loss.txt, surgery, S = 0 (arm, patrol)
Z1_DAYS = (('x03', 6), ('x09', 5), ('y02', 4))


def probe():
    spec = importlib.util.spec_from_file_location('probe_oracle', PROBE / 'probe_oracle.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def trigger_days():
    states = json.loads((PROBE / 'oracle.states.json').read_text())
    return sorted({(s['set'], s['day']) for s in states}, key=lambda k: (k[0], k[1]))


def day_state(sets, key, e):
    label, dump_file = sets[key]
    dump = json.loads(Path(dump_file).read_text())
    case = cf_eval.load_case(label)
    board, _, brands = cf_eval.prefix(case, dump, e)
    d = dump['days'][e]
    agents = [Agent.from_json(a) for a in d['start']]
    roads = {int(q): v for q, v in d['roads'].items()}
    return board, agents, roads, d['actions'], brands


def z2_rows(sets):
    rows = []
    for key, e in trigger_days():
        board, agents, roads, actions, brands = day_state(sets, key, e)
        steps = board.day_steps[e]
        base = simulate_day(board, agents, roads, actions, steps)
        t0 = time.monotonic()
        new, info = repair_day(board, agents, roads, steps, actions, board.day_steps[e + 1], collected=brands)
        wall = time.monotonic() - t0
        res = simulate_day(board, agents, roads, new, steps)  # raises InvalidPlan if invalid
        k = lambda r: (len(brands | r.brands), len(r.brands), r.servings)
        rows.append({'set': key, 'day': e, 'fired': info['fired'], 'same_key': k(res) == k(base),
                     'key': list(k(res)), 'wall': round(wall, 4), 'info': info,
                     'end': [[a.pos, a.fuel] for a in res.agents], 'actions': new})
    return rows


def z3_compare(sets, rows):
    mod = probe()
    out = []
    for r in rows:
        exp = EXPECTED.get((r['set'], r['day']))
        if not exp or not r['fired']:
            continue
        board, agents, roads, actions, _ = day_state(sets, r['set'], r['day'])
        alts = mod.alternatives(board, roads, agents, actions, board.day_steps[r['day']], exp[1])
        match = [a for a in alts if a[0] == exp[0]]
        if not match:
            out.append({'set': r['set'], 'day': r['day'], 'probe': exp, 'equal': None, 'note': 'probe arm missing'})
            continue
        pres = simulate_day(board, agents, roads, match[0][1], board.day_steps[r['day']])
        pend = [[a.pos, a.fuel] for a in pres.agents]
        out.append({'set': r['set'], 'day': r['day'], 'probe': exp, 'equal': pend == r['end'],
                    'diff_agents': [i for i, (a, b) in enumerate(zip(pend, r['end'])) if a != b],
                    'probe_end': pend, 'zhr_end': r['end'],
                    'zhr': {k: r['info'].get(k) for k in ('patrol', 'arm', 'tanker', 'tstar', 'dist_before', 'dist_after')},
                    'probe_info': match[0][2]})
    return out


Z1_CODE = '''
import json, sys
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, '/home/ubuntu/Documents/PROCON/experiments/goal7')
import cf_eval
from hexudon.models import Agent
from hexudon.native_routes import use_native_routes
from hexudon.planning import plan
from hexudon.simulator import next_roads
spec = cf_eval.load_case(sys.argv[2]); dump = json.load(open(sys.argv[3])); e = int(sys.argv[4])
board, history, brands = cf_eval.prefix(spec, dump, e)
d = dump['days'][e]
agents = [Agent.from_json(a) for a in d['start']]
roads = {int(q): v for q, v in d['roads'].items()}
with use_native_routes():
    p = plan(cf_eval.h3s_settings(20261111), board, agents, roads, board.day_steps[e], day=e, collected_brands=brands,
             traffic_history=history)
print(json.dumps(p.actions))
'''


def z1(sets):
    outs = {}
    for key, e in Z1_DAYS:  # one day at a time (two processes), to stay within the CPU share
        procs = {}
        label, dump_file = sets[key]
        for name, rt in (('r9', R9_RUNTIME), ('zhr', PKG / 'runtime')):
            env = {k: v for k, v in os.environ.items() if k not in ('HEXUDON_ZHR', 'HEXUDON_ZHR_KEEPCONT')}
            env['CF_RUNTIME'] = str(rt)
            procs[(key, e, name)] = subprocess.Popen(
                [sys.executable, '-I', '-c', Z1_CODE, str(rt), label, str(dump_file), str(e)], env=env,
                stdout=subprocess.PIPE, text=True)
        outs.update({k: json.loads(p.communicate()[0]) for k, p in procs.items()})
    return [{'set': key, 'day': e, 'identical': outs[(key, e, 'r9')] == outs[(key, e, 'zhr')]} for key, e in Z1_DAYS]


def test_z2_z4():
    sets = probe().SETS
    a, b = z2_rows(sets), z2_rows(sets)
    assert all(r['same_key'] for r in a)
    assert [(r['actions'], r['info']['changes']) for r in a] == [(r['actions'], r['info']['changes']) for r in b]


def test_z3():
    """Amended Z3 (stage1/RESULTS.md): x03 d4 and x09 d0 are rejected by the spec's 'no other patrol at risk' rule; x06
    d3/d5 fire through TAIL (zero loss today, an arm the probe did not have); x04 never fires."""
    sets = probe().SETS
    rows = z2_rows(sets)
    fired = {(r['set'], r['day']) for r in rows if r['fired']}
    assert not any(k[0] == 'x04' for k in fired)
    assert all(r['info']['arm'] == 'TAIL' for r in rows if r['fired'] and r['set'] == 'x06')
    assert set(EXPECTED) - {('x03', 4), ('x09', 0)} <= fired


def test_z1():
    if os.environ.get('ZHR_Z1') != '1':
        import pytest
        pytest.skip('set ZHR_Z1=1 (fixed-work plans, minutes)')
    assert all(r['identical'] for r in z1(probe().SETS))


if __name__ == '__main__':
    sets = probe().SETS
    rep = {}
    rows = z2_rows(sets)
    rows2 = z2_rows(sets)
    rep['z2'] = [{k: r[k] for k in ('set', 'day', 'fired', 'same_key', 'key', 'wall')} | {
        'changes': r['info']['changes'], 'at_risk': r['info']['at_risk'], 'tried': r['info']['tried']} for r in rows]
    rep['z2_pass'] = all(r['same_key'] for r in rows)
    rep['z4_pass'] = [(r['actions'], r['info']['changes']) for r in rows] == [(r['actions'], r['info']['changes'])
                                                                           for r in rows2]
    fired = sorted({(r['set'], r['day']) for r in rows if r['fired']})
    rep['z3_fired'] = fired
    rep['z3_expected_missing'] = sorted(set(EXPECTED) - set(fired))
    rep['z3_extra'] = sorted(set(fired) - set(EXPECTED))
    rep['z3_x04_x06_fired'] = [k for k in fired if k[0] in ('x04', 'x06')]
    rep['z3_compare'] = z3_compare(sets, rows)
    walls = sorted(r['wall'] for r in rows)
    rep['z5'] = {'median': walls[len(walls) // 2], 'max': walls[-1], 'n': len(walls)}
    if '--z1' in sys.argv:
        rep['z1'] = z1(sets)
    Path(sys.argv[1]).parent.mkdir(parents=True, exist_ok=True)
    Path(sys.argv[1]).write_text(json.dumps(rep, indent=1))
    print(json.dumps({k: v for k, v in rep.items() if k not in ('z2', 'z3_compare')}))
    for c in rep['z3_compare']:
        print(c['set'], c['day'], c['probe'], 'equal', c['equal'], 'diff', c.get('diff_agents'), c.get('zhr'))
