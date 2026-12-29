"""Exact next-day value tables for handoff positions.

For every day d with day_steps[d] <= --max-steps, V[d][p] is the exact number of pickups one patrol
can make on day d when it starts on spot p, using the road statuses that a reference plan produces for
day d. Patrols never compete for stock on Practice maps, so this is the single-patrol orienteering value.
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'experiments/goal2'))
from bounds import Day  # noqa: E402
from hexudon.core.models import Board  # noqa: E402
from hexudon.core.simulator import next_roads, simulate_day  # noqa: E402


def tables(board, plan, max_steps, limit, workers=4):
    agents, history, out = board.initial_agents(plan['roles']), [], {}
    jobs = {}
    with ThreadPoolExecutor(workers) as pool:
        for d, row in enumerate(plan['rows']):
            roads, T = next_roads(board, history), board.day_steps[d]
            if T <= max_steps:
                day = Day(board, roads, T, limit)
                for p in board.spots:
                    day.dist(p)
                jobs[d] = {p: pool.submit(day.from_start, p) for p in board.spots}
            result = simulate_day(board, agents, roads, row['actions'], T)
            agents = result.agents
            history.append(result.traffic)
        for d, futures in jobs.items():
            out[d] = {p: f.result() for p, f in futures.items()}
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--fixture', type=Path, required=True)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--max-steps', type=int, default=140)
    parser.add_argument('--limit', type=int, default=20_000_000)
    parser.add_argument('--workers', type=int, default=4)
    args = parser.parse_args()
    board = Board.from_json(json.loads(args.fixture.read_text()))
    plan = json.loads(args.plan.read_text())
    result = tables(board, plan, args.max_steps, args.limit, args.workers)
    payload = {'fixture': str(args.fixture), 'plan': str(args.plan), 'max_steps': args.max_steps,
               'tables': {str(d): {str(p): v for p, v in t.items()} for d, t in result.items()}}
    args.output.write_text(json.dumps(payload) + '\n')
    for d, t in result.items():
        vals = [v for v in t.values() if v is not None]
        print(d, board.day_steps[d], 'min', min(vals), 'max', max(vals), 'unsolved', sum(v is None for v in t.values()))


if __name__ == '__main__':
    main()
