"""2x2 state-swap probe: day-start state from arm S x planner arm P, one day, frozen opponents.

Usage: python experiments/goal7/br12_swap.py <map-key> <seed-suffix|s0> <day> [<day> ...]
For each day builds a one-day case whose history (own traffic of days < day), agents, collected brands and roads
come from the harness result of arm `base` or `st1`, then plans that day with station weight 0 and 1 via
pvp_eval --state-day. Output JSON under artifacts/br12-20261116/swap/. Prints the 2x2 day scores.
"""
from concurrent.futures import ThreadPoolExecutor
import copy
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / 'experiments/goal7/pvp-workspace'
SCREEN = ROOT / 'artifacts/br12-20261116/screen'
INPUTS = ROOT / 'artifacts/br12-20261116/inputs'
OUT = ROOT / 'artifacts/br12-20261116/swap'


def build(label, suffix, state_arm, day):
    """state_arm 'X' or 'X+fY': positions/history of arm X, patrol fuel (by agent index) of arm Y."""
    state_arm, _, fuel_arm = state_arm.partition('+f')
    case = json.loads((INPUTS / f'{label}.json').read_text())
    res = json.loads((SCREEN / f'{label}-{state_arm}{suffix}.json').read_text())
    if fuel_arm:
        other = json.loads((SCREEN / f'{label}-{fuel_arm}{suffix}.json').read_text())
        res['rows'][day]['start_agents'] = [dict(a, fuel=o['fuel']) for a, o in zip(
            res['rows'][day]['start_agents'], other['rows'][day]['start_agents'])]
        state_arm = f'{state_arm}+f{fuel_arm}'
    rows = copy.deepcopy(case['rows'])
    brands = set()
    for d in range(day):
        rows[d]['own_traffic'] = res['rows'][d]['traffic']
        brands.update(res['rows'][d]['brands'])
    rows[day]['agents'] = res['rows'][day]['start_agents']
    rows[day]['roads'] = res['rows'][day]['roads']
    rows[day]['collected_before'] = sorted(brands)
    case['rows'] = rows
    path = OUT / 'cases' / f'{label}-{state_arm}{suffix}-d{day}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(case))
    return path


def run(label, suffix, state_arm, plan_arm, day, seed):
    case = build(label, suffix, state_arm, day)
    out = OUT / f'{label}-S{state_arm}-P{plan_arm}{suffix}-d{day}.json'
    if not out.exists():
        flags = ['--native-router', '--multiplayer-topup', '--set', 'topup_floor=0.5', '--mp-handoff',
                 '--history', 'inferred', '--state-day', str(day), '--seed', str(seed)]
        if plan_arm == 'st1':
            flags += ['--station-weight', '1']
        with out.with_suffix('.log').open('w') as log:
            subprocess.run([sys.executable, 'experiments/pvp_eval.py', '--case', str(case), '--output', str(out),
                            *flags], cwd=WORK, stdout=log, stderr=subprocess.STDOUT)
    r = json.loads(out.read_text())['rows'][0]
    return state_arm, plan_arm, day, len(r['brands']), r['portions'], sum(
        a['fuel'] for a in r['agents'] if a['kind'] == 0)


def main(key, suffix, days):
    label = next(p.stem for p in INPUTS.glob('*.json') if key in p.stem)
    suffix = '' if suffix == 's0' else suffix
    seed = int(suffix[1:]) if suffix else 20261108
    states = os.environ.get('STATES', 'base,st1').split(',')
    plans = os.environ.get('PLANS', 'base,st1').split(',')
    jobs = [(label, suffix, s, p, d, seed) for d in days for s in states for p in plans]
    with ThreadPoolExecutor(int(os.environ.get('WORKERS', '3'))) as pool:
        for s, p, d, t, parts, fuel in pool.map(lambda j: run(*j), jobs):
            print(f'{label[:30]} {suffix or "s0"} d{d} state={s:4} plan={p:4} types {t:2} parts {parts:3} end-fuel {fuel}',
                  flush=True)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], [int(x) for x in sys.argv[3:]])
