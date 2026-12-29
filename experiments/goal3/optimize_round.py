"""One improvement round over the distinct Practice maps.

For every map, the round takes up to --elites best verified plans (highest score first, distinct
trajectories) from the leaderboard, runs one optimizer with a fresh seed, verifies the result by an
independent full replay with the frozen coordinated-v2 simulator, and updates the leaderboard.

Leaderboard: artifacts/goal3/leaderboard.json, seeded from the Practice goal summary.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments'))
from audit_practice_goal import verify  # noqa: E402

GAMES = json.loads((ROOT / 'configs/games.json').read_text())['practice']
MAPS = ['Q01', 'Q03', 'Q04', 'Q06', 'Q07', 'Q08', 'Q09', 'Q10']
BOARD = ROOT / 'artifacts/goal3/leaderboard.json'
SEED_SUMMARY = ROOT / 'artifacts/research-practice-goal/summary.json'


def fixture(q):
    return ROOT / f'benchmarks/comparison-v1/inputs/{GAMES[q]}.json'


def load_board():
    if BOARD.exists():
        return json.loads(BOARD.read_text())
    summary = json.loads(SEED_SUMMARY.read_text())
    board = {}
    for q in MAPS:
        row = summary['rows'][q]
        entries = {c['path']: c['score'] for c in [row['best'], row['baseline'], *row['candidates']]}
        board[q] = {'start': row['best']['score'],
                    'entries': [{'path': p, 'score': s} for p, s in entries.items()]}
    return board


def save_board(board):
    BOARD.parent.mkdir(parents=True, exist_ok=True)
    BOARD.write_text(json.dumps(board, indent=1) + '\n')


def elites(entries, count):
    chosen, seen = [], set()
    for e in sorted(entries, key=lambda e: tuple(e['score']), reverse=True):
        digest = e.get('trajectory') or e['path']
        if digest in seen:
            continue
        seen.add(digest)
        chosen.append(e['path'])
        if len(chosen) == count:
            break
    return chosen


def command(tool, q, warm, out, seed, extra):
    fix = str(fixture(q))
    if tool in ('rollout', 'rollout-exact', 'rollout-adp'):
        script = {'rollout': 'experiments/legacy/practice_rollout.py', 'rollout-exact': 'experiments/goal3/rollout_exact.py',
                  'rollout-adp': 'experiments/goal3/rollout_adp.py'}[tool]
        cmd = [sys.executable, str(ROOT / script), '--fixture', fix,
               '--output', str(out), '--seed', str(seed), *extra]
        for w in warm:
            cmd += ['--warm-run', str(ROOT / w)]
        return cmd
    script = {'patrol': 'experiments/legacy/practice_patrol_beam.py', 'window': 'experiments/legacy/practice_window.py',
              'trajectory': 'experiments/legacy/practice_trajectory.py'}[tool]
    return [sys.executable, str(ROOT / script), '--fixture', fix, '--warm-run', str(ROOT / warm[0]),
            '--output', str(out), '--seed', str(seed), *extra]


def run_map(tool, q, warm, out, seed, extra, timeout):
    log = out.with_suffix('.log')
    start = time.perf_counter()
    with log.open('w') as handle:
        try:
            subprocess.run(command(tool, q, warm, out, seed, extra), stdout=handle, stderr=subprocess.STDOUT,
                           timeout=timeout, check=True)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            return {'question': q, 'error': type(exc).__name__, 'seconds': round(time.perf_counter() - start)}
    proof = verify(out, fixture(q))
    return {'question': q, 'path': str(out.relative_to(ROOT)), 'score': proof['score'],
            'trajectory': proof['replay']['trajectory_sha256'], 'seconds': round(time.perf_counter() - start)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('name')
    p.add_argument('tool', choices=('rollout', 'rollout-exact', 'rollout-adp', 'patrol', 'window', 'trajectory'))
    p.add_argument('--seed', type=int, required=True)
    p.add_argument('--elites', type=int, default=3)
    p.add_argument('--maps', nargs='*', default=MAPS)
    p.add_argument('--workers', type=int, default=8)
    p.add_argument('--timeout', type=int, default=3600)
    argv = sys.argv[1:]
    cut = argv.index('--') if '--' in argv else len(argv)
    args = p.parse_args(argv[:cut])
    extra = argv[cut + 1:]
    board = load_board()
    outdir = ROOT / 'artifacts/goal3' / args.name
    outdir.mkdir(parents=True, exist_ok=True)
    jobs = {}
    with ThreadPoolExecutor(args.workers) as pool:
        for i, q in enumerate(args.maps):
            warm = elites(board[q]['entries'], args.elites if args.tool.startswith('rollout') else 1)
            jobs[q] = (warm, pool.submit(run_map, args.tool, q, warm, outdir / f'{q.lower()}.json',
                                         args.seed + 1009 * i, extra, args.timeout))
        results = []
        for q, (warm, future) in jobs.items():
            result = future.result()
            result['warm'] = warm
            before = max(tuple(e['score']) for e in board[q]['entries'])
            if 'score' in result:
                board[q]['entries'].append({'path': result['path'], 'score': result['score'],
                                            'trajectory': result['trajectory'], 'round': args.name})
                result['gain'] = result['score'][2] - before[2] if tuple(result['score'][:2]) == before[:2] else None
                result['improved'] = tuple(result['score']) > before
            results.append(result)
            print(json.dumps(result), flush=True)
    save_board(board)
    total = sum(max(tuple(e['score']) for e in board[q]['entries'])[2] for q in MAPS)
    start = sum(board[q]['start'][2] for q in MAPS)
    (outdir / 'round.json').write_text(json.dumps({'name': args.name, 'tool': args.tool, 'seed': args.seed,
                                                   'extra': extra, 'results': results,
                                                   'total_after': total, 'total_start': start}, indent=1) + '\n')
    print(json.dumps({'round': args.name, 'total_after': total, 'gain_vs_start': total - start}), flush=True)


if __name__ == '__main__':
    main()
