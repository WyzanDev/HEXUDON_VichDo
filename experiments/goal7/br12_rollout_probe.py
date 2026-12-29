"""Goal H-E1 step 0: does a cheap day-d rollout from each arm's handoff state predict which arm wins day d?

Usage: WORKERS=3 python experiments/goal7/br12_rollout_probe.py [armA armB]
For every day d >= 1 where (types, servings) of armA and armB differ in artifacts/br12-20261116/screen, builds a
one-day case from each arm's day-d start state with *forecast* roads (opponents of day d-1 assumed equal to day
d-2; for d = 1, own day-0 traffic x (players-1)), runs the reduced W95-H1 planner (--scale 0.1 --seconds 3) and
compares the sign of the predicted difference with the true difference. Also reports the fuel-only baseline on the
same day set. Outputs under artifacts/br12-20261116/rollout-probe/ and summary.json there.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import copy
import glob
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / 'experiments/goal7/pvp-workspace'
sys.path.insert(0, str(WORK))
from hexudon.models import Board  # noqa: E402
from hexudon.simulator import next_roads  # noqa: E402

SCREEN = ROOT / 'artifacts/br12-20261116/screen'
INPUTS = ROOT / 'artifacts/br12-20261116/inputs'
OUT = ROOT / 'artifacts/br12-20261116/rollout-probe'
FLAGS = ['--native-router', '--multiplayer-topup', '--set', 'topup_floor=0.5', '--mp-handoff', '--history', 'inferred',
         '--scale', '0.1', '--seconds', '3']


def counters(raw):
    return Counter({int(p): c for p, c in raw.items()})


def build(label, case, board, res, day, tag):
    rows = copy.deepcopy(case['rows'])
    brands = set()
    for k in range(day):
        rows[k]['own_traffic'] = res['rows'][k]['traffic']
        brands.update(res['rows'][k]['brands'])
    if day >= 2:
        rows[day - 1]['opponents'] = rows[day - 2]['opponents']
    else:
        rows[0]['opponents'] = {p: c * (board.players - 1) for p, c in rows[0]['own_traffic'].items()}
    history = [counters(r['own_traffic']) + counters(r['opponents']) for r in rows[:day]]
    rows[day]['roads'] = next_roads(board, history)
    rows[day]['agents'] = res['rows'][day]['start_agents']
    rows[day]['collected_before'] = sorted(brands)
    out = dict(case, rows=rows)
    path = OUT / 'cases' / f'{label}-{tag}-d{day}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out))
    return path


def run(job):
    label, tag, day, seed, case_path = job
    out = OUT / f'{label}-{tag}-d{day}.json'
    if not out.exists():
        with out.with_suffix('.log').open('w') as log:
            subprocess.run([sys.executable, 'experiments/pvp_eval.py', '--case', str(case_path), '--output', str(out),
                            '--state-day', str(day), '--seed', str(seed), *FLAGS], cwd=WORK, stdout=log,
                           stderr=subprocess.STDOUT, timeout=120)
    if not out.exists():
        return job, None
    r = json.loads(out.read_text())['rows'][0]
    return job, (len(r['brands']), r['portions'], r['seconds'])


def sign(a, b):
    return (a > b) - (a < b)


def main(arm_a='base', arm_b='st1'):
    OUT.mkdir(parents=True, exist_ok=True)
    days, jobs = [], []
    for f in sorted(glob.glob(str(SCREEN / f'*-{arm_a}*.json'))):
        name = Path(f).stem
        label, suffix = name.split(f'-{arm_a}')
        if not label.startswith('br12_'):
            continue
        g = SCREEN / f'{label}-{arm_b}{suffix}.json'
        if not g.exists():
            continue
        a, b = json.loads(Path(f).read_text()), json.loads(g.read_text())
        case = json.loads((INPUTS / f'{label}.json').read_text())
        board = Board.from_json(case['config'])
        seed = int(suffix[1:]) if suffix else 20261108
        for d in range(1, min(len(a['rows']), len(b['rows']))):
            ta = (len(a['rows'][d]['brands']), a['rows'][d]['portions'])
            tb = (len(b['rows'][d]['brands']), b['rows'][d]['portions'])
            if ta == tb:
                continue
            fa = sum(x['fuel'] for x in a['rows'][d]['start_agents'] if x['kind'] == 0)
            fb = sum(x['fuel'] for x in b['rows'][d]['start_agents'] if x['kind'] == 0)
            key = f'{label}{suffix or "-s0"}'
            ja = (key, arm_a, d, seed, build(key, case, board, a, d, arm_a))
            jb = (key, arm_b, d, seed, build(key, case, board, b, d, arm_b))
            jobs += [ja, jb]
            days.append(dict(key=key, day=d, truth=sign(tb, ta), fuel=sign(fb, fa), ja=ja[:3], jb=jb[:3]))
    print(f'{len(days)} differing days, {len(jobs)} rollouts', flush=True)
    results = {}
    with ThreadPoolExecutor(int(os.environ.get('WORKERS', '3'))) as pool:
        for n, (job, res) in enumerate(pool.map(run, jobs)):
            results[job[:3]] = res
            if n % 50 == 0:
                print('done', n, flush=True)
    ok = fuel_ok = fuel_n = ties = fail = 0
    secs = []
    for row in days:
        ra, rb = results[row['ja']], results[row['jb']]
        if ra is None or rb is None:
            fail += 1
            row['pred'] = None
            continue
        secs += [ra[2], rb[2]]
        row['pred'] = sign(rb[:2], ra[:2])
        ties += row['pred'] == 0
        ok += row['pred'] == row['truth']
        if row['fuel']:
            fuel_n += 1
            fuel_ok += row['fuel'] == row['truth']
    n = len(days) - fail
    summary = dict(days=len(days), failed=fail, rollout_correct=ok, rollout_share=ok / max(1, n), rollout_ties=ties,
                   rollout_share_nontie=ok / max(1, n - ties), fuel_correct=fuel_ok, fuel_n=fuel_n,
                   fuel_share=fuel_ok / max(1, fuel_n), max_seconds=max(secs, default=0),
                   mean_seconds=sum(secs) / max(1, len(secs)), rows=days)
    (OUT / 'summary.json').write_text(json.dumps(summary, indent=1, default=list))
    print({k: v for k, v in summary.items() if k != 'rows'})


if __name__ == '__main__':
    main(*sys.argv[1:3])
