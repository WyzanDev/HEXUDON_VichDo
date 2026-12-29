"""Closed-loop offline evaluation of competition configs on the 16 distinct fixtures (Q02 = Q01).

Every config plays every fixture from day 0 through the normal CLI planner. Runs execute concurrently
so all configs share the same machine load. Reports final scores and, per day, planning + validation
time against the competition budget daySeconds - 3 s.
"""
from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GAMES = json.loads((ROOT / 'configs/games.json').read_text())
FIXTURES = [(f'{g[:4]}-{q}', gid) for g in ('practice', 'mock_test') for q, gid in GAMES[g].items()
            if not (g == 'practice' and q == 'Q02')]


def run(config, label, gid, name):
    seed = __import__('os').environ.get('EVAL_SEED')
    cmd = [sys.executable, '-m', 'hexudon', '--config', str(ROOT / config), *(['--seed', seed] if seed else []), '--game-id', gid, 'offline',
           '--board', str(ROOT / f'benchmarks/comparison-v1/inputs/{gid}.json'), '--run-name', name]
    subprocess.run(cmd, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    path = max((ROOT / 'runs' / gid).glob(name + '*'), key=lambda p: p.stat().st_mtime)
    data = json.loads((path / 'result.json').read_text())
    budgets = json.loads((ROOT / f'benchmarks/comparison-v1/inputs/{gid}.json').read_text())['daySeconds']
    times = [r['runtime']['planning_seconds'] + (r['runtime'].get('validation_seconds') or 0) for r in data['rows']]
    over = [d for d, (t, b) in enumerate(zip(times, budgets)) if t > b - 3]
    return {'label': label, 'gid': gid, 'run': str(path.relative_to(ROOT)), 'final': data['final'],
            'max_seconds': round(max(times), 2), 'over_budget_days': over,
            'min_slack': round(min(b - 3 - t for t, b in zip(times, budgets)), 2)}


def main():
    name = sys.argv[1]
    configs = sys.argv[2:]
    jobs = []
    with ThreadPoolExecutor(int(__import__('os').environ.get('WORKERS', '8'))) as pool:
        for config in configs:
            tag = Path(config).stem
            for label, gid in FIXTURES:
                jobs.append((tag, pool.submit(run, config, label, gid, f'{name}-{tag}')))
        results = [(tag, f.result()) for tag, f in jobs]
    table = {}
    for tag, r in results:
        table.setdefault(r['label'], {})[tag] = r
    out = ROOT / f'artifacts/goal4/{name}.json'
    out.write_text(json.dumps({'configs': configs, 'results': [r | {'config': t} for t, r in results]}, indent=1))
    tags = [Path(c).stem for c in configs]
    print('map'.ljust(10), *[t[-22:].rjust(24) for t in tags])
    for label in table:
        print(label.ljust(10), *[f"{table[label][t]['final'][2]:>6} max{table[label][t]['max_seconds']:>6}s over{len(table[label][t]['over_budget_days'])}".rjust(24) for t in tags])
    for t in tags:
        rows = [table[l][t] for l in table]
        print(t, 'sum', sum(r['final'][2] for r in rows), 'types', sum(r['final'][1] for r in rows),
              'over-budget days', sum(len(r['over_budget_days']) for r in rows),
              'min slack', min(r['min_slack'] for r in rows))


if __name__ == '__main__':
    main()
