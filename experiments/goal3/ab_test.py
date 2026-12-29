"""A/B test of two rollout variants from identical elites, seeds and budgets on all Practice maps.

Both variants run at the same time (same CPU load). Every output is verified by full replay and
merged into the goal3 leaderboard afterwards.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments'))
sys.path.insert(0, str(ROOT / 'experiments/goal3'))
from audit_practice_goal import verify  # noqa: E402
from optimize_round import MAPS, elites, fixture, load_board, save_board  # noqa: E402

SCRIPTS = {'rollout-exact': 'experiments/goal3/rollout_exact.py', 'rollout-adp': 'experiments/goal3/rollout_adp.py',
           'rollout': 'experiments/legacy/practice_rollout.py'}


def run(variant, q, warm, out, seed, params, env):
    cmd = [sys.executable, str(ROOT / SCRIPTS[variant]), '--fixture', str(fixture(q)), '--output', str(out),
           '--seed', str(seed), *params]
    for w in warm:
        cmd += ['--warm-run', str(ROOT / w)]
    start = time.perf_counter()
    with out.with_suffix('.log').open('w') as log:
        result = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=env)
    if result.returncode:
        return {'variant': variant, 'question': q, 'error': result.returncode}
    proof = verify(out, fixture(q))
    return {'variant': variant, 'question': q, 'path': str(out.relative_to(ROOT)), 'score': proof['score'],
            'trajectory': proof['replay']['trajectory_sha256'], 'seconds': round(time.perf_counter() - start)}


def main():
    import os
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('name')
    p.add_argument('--a', default='rollout-exact')
    p.add_argument('--b', default='rollout-adp')
    p.add_argument('--seed', type=int, required=True)
    p.add_argument('--workers', type=int, default=16)
    argv = sys.argv[1:]
    cut = argv.index('--') if '--' in argv else len(argv)
    args = p.parse_args(argv[:cut])
    params = argv[cut + 1:]
    board = load_board()
    outdir = ROOT / 'artifacts/goal3' / args.name
    outdir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    jobs = []
    with ThreadPoolExecutor(args.workers) as pool:
        for i, q in enumerate(MAPS):
            warm = elites(board[q]['entries'], 3)
            for variant in (args.a, args.b):
                out = outdir / f'{q.lower()}-{variant}.json'
                jobs.append((q, variant, warm, pool.submit(run, variant, q, warm, out, args.seed + 1009 * i, params, env)))
        results = [(q, variant, warm, f.result()) for q, variant, warm, f in jobs]
    board = load_board()  # reload: other writers may have updated it meanwhile
    table = {}
    for q, variant, warm, r in results:
        before = max(tuple(e['score']) for e in board[q]['entries'])
        if 'score' in r:
            board[q]['entries'].append({'path': r['path'], 'score': r['score'], 'trajectory': r['trajectory'],
                                        'round': f'{args.name}-{variant}'})
        table.setdefault(q, {})[variant] = r.get('score', [None, None, None])[2]
        table[q]['start'] = max(tuple(e['score']) for e in board[q]['entries'] if e.get('round', '') != f'{args.name}-{args.a}'
                                and e.get('round', '') != f'{args.name}-{args.b}')[2]
    save_board(board)
    for q in MAPS:
        print(q, json.dumps(table[q]), flush=True)
    for variant in (args.a, args.b):
        print(variant, 'sum', sum(table[q][variant] or 0 for q in MAPS),
              'wins', sum((table[q][variant] or 0) > table[q]['start'] for q in MAPS))
    (outdir / 'ab.json').write_text(json.dumps({'a': args.a, 'b': args.b, 'seed': args.seed, 'params': params,
                                                'results': [r for *_, r in results], 'table': table}, indent=1))


if __name__ == '__main__':
    main()
