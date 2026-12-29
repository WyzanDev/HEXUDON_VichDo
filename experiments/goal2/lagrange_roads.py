"""Lagrangian road-capacity pricing over a whole Practice match (subgradient iterations).

A road cell stays clear on day k only if its traffic over days k-2 and k-1 stays below the busy
threshold. Each iteration re-plans the match with trajectory_vfa.py using per-day road tolls, then
raises the toll of cell r on day d by the excess traffic in the windows that day d feeds, weighted by
how much the plan wants to use r on the affected day (a Pigouvian weight). Tolls decay where there is
no excess. The best verified match over all iterations is kept.
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hexudon.core.models import Board, Terrain  # noqa: E402

TRAJ = ROOT / 'experiments/goal2/trajectory_vfa.py'


def key(score):
    return tuple(score)


def update(board, rows, tolls, demand, alpha, decay, cap):
    busy = math.ceil(board.busy_threshold)
    days = len(rows)
    use = [Counter({int(c): n for c, n in r['traffic'].items()}) for r in rows]
    for k in range(days):
        for r, n in use[k].items():
            demand[k][r] = max(n, decay * demand[k].get(r, 0))
    excess_total = 0
    for k in range(2, days):
        for r in set(use[k - 2]) | set(use[k - 1]):
            if board.cells[r] != Terrain.ROAD:
                continue
            excess = use[k - 2][r] + use[k - 1][r] - (busy - 1)
            want = demand[k].get(r, 0)
            for d in (k - 2, k - 1):
                old = tolls[d].get(r, 0.0)
                if excess > 0 and want > 0:
                    tolls[d][r] = min(cap, old + alpha * excess * want)
                    excess_total += excess
                elif old:
                    tolls[d][r] = old * decay
    return excess_total


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fixture', type=Path, required=True)
    p.add_argument('--warm-run', type=Path, required=True)
    p.add_argument('--output-dir', type=Path, required=True)
    p.add_argument('--rounds', type=int, default=6)
    p.add_argument('--alpha', type=float, default=1.5)
    p.add_argument('--decay', type=float, default=0.7)
    p.add_argument('--cap', type=float, default=36)
    p.add_argument('--vfa', type=Path)
    p.add_argument('--rewarm', action='store_true', help='Warm each round from the best plan so far')
    p.add_argument('--cold', action='store_true', help='Search from scratch each round (warm run only seeds demand)')
    p.add_argument('search', nargs=argparse.REMAINDER, help='Extra trajectory_vfa.py arguments after --')
    args = p.parse_args()
    board = Board.from_json(json.loads(args.fixture.read_text()))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    warm = json.loads(args.warm_run.read_text())
    best_path, best = args.warm_run, warm.get('score') or warm.get('final')
    days = len(board.day_steps)
    tolls = [dict() for _ in range(days)]
    demand = [dict() for _ in range(days)]
    update(board, warm['rows'], tolls, demand, args.alpha, args.decay, args.cap)
    extra = [a for a in args.search if a != '--']
    log = []
    for it in range(args.rounds):
        toll_file = args.output_dir / f'tolls-{it}.json'
        toll_file.write_text(json.dumps({str(d): {str(c): round(v) for c, v in t.items() if round(v) > 0}
                                         for d, t in enumerate(tolls)}))
        out = args.output_dir / f'round-{it}.json'
        warm_path = best_path if args.rewarm else args.warm_run
        cmd = [sys.executable, str(TRAJ), '--fixture', str(args.fixture), '--output', str(out),
               '--tolls', str(toll_file), *extra]
        if not args.cold:
            cmd[2:2] = ['--warm-run', str(warm_path)]
        if args.vfa:
            cmd += ['--vfa', str(args.vfa)]
        start = time.perf_counter()
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
        result = json.loads(out.read_text())
        excess = update(board, result['rows'], tolls, demand, args.alpha, args.decay, args.cap)
        row = {'round': it, 'score': result['score'], 'excess': excess, 'seconds': round(time.perf_counter() - start, 1),
               'tolled_cells': sum(1 for t in tolls for v in t.values() if v >= 1)}
        if key(result['score']) > key(best):
            best, best_path = result['score'], out
            row['new_best'] = True
        log.append(row)
        print(json.dumps(row), flush=True)
    (args.output_dir / 'summary.json').write_text(json.dumps({'best': best, 'best_path': str(best_path),
                                                             'rounds': log, 'args': {k: str(v) for k, v in vars(args).items()}},
                                                            indent=1))


if __name__ == '__main__':
    main()
