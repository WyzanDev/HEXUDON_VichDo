"""Independently re-verify the best plan of every Practice map on the goal3 leaderboard.

Each plan is replayed from day 0 with the frozen coordinated-v2 simulator (fixture hash, every day's
actions, fuel, traffic and score). Q02 shares Q01's fixture bytes, so Q01's plan is also replayed on it.
Writes artifacts/goal3/summary.json.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments'))
from audit_practice_goal import verify  # noqa: E402

GAMES = json.loads((ROOT / 'configs/games.json').read_text())['practice']


def fixture(q):
    return ROOT / f'benchmarks/comparison-v1/inputs/{GAMES[q]}.json'


def main():
    board = json.loads((ROOT / 'artifacts/goal3/leaderboard.json').read_text())
    rows, total, start = {}, 0, 0
    for q, value in board.items():
        best = max(value['entries'], key=lambda e: tuple(e['score']))
        proof = verify(ROOT / best['path'], fixture(q))
        if proof['score'][:2] != value['start'][:2]:
            raise ValueError(f'{q}: a coverage criterion changed')
        rows[q] = {'start': value['start'], 'best': proof, 'gain': proof['score'][2] - value['start'][2],
                   'round': best.get('round', 'previous')}
        total += proof['score'][2]
        start += value['start'][2]
    q01, q02 = fixture('Q01'), fixture('Q02')
    if hashlib.sha256(q01.read_bytes()).digest() != hashlib.sha256(q02.read_bytes()).digest():
        raise ValueError('Q01 and Q02 fixtures differ')
    duplicate = verify(ROOT / rows['Q01']['best']['path'], q02)
    summary = {'scope': 'Practice offline, byte-identical Q01/Q02 counted once', 'start_total': start,
               'best_total': total, 'gain': total - start, 'verified_maps': len(rows),
               'verified_days': 10 * (len(rows) + 1), 'rows': rows, 'Q02_replay_of_Q01_plan': duplicate}
    (ROOT / 'artifacts/goal3/summary.json').write_text(json.dumps(summary, indent=1) + '\n')
    for q, row in rows.items():
        print(q, row['start'][2], '->', row['best']['score'][2], f"(+{row['gain']})", row['best']['path'])
    print('Q02 replay of Q01 plan', duplicate['score'])
    print('total', start, '->', total, f'(+{total - start})')


if __name__ == '__main__':
    main()
