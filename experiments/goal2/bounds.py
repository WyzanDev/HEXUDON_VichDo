"""Exact per-day upper bounds for the best saved Practice plans.

Stocks are >= the number of patrols on every Practice map, so patrols never compete for stock:
the team's daily pickups are bounded by the sum of independent single-patrol orienteering values.
Fuel is ignored, which keeps every bound valid.

  UB_state        each patrol keeps its actual start, the plan's road statuses
  UB_state_clear  actual starts, every road clear
  UB_start        every patrol may start on the best spot, the plan's road statuses
  UB_clear        best spot start, every road clear  (valid for any plan with this role count)

Days longer than --max-steps use the stock cap, which is still a valid bound.
"""
from __future__ import annotations

import argparse
import heapq
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hexudon.core.models import Board, Kind  # noqa: E402
from hexudon.core.simulator import next_roads, simulate_day  # noqa: E402

GOAL = json.loads((ROOT / 'artifacts/research-practice-goal/summary.json').read_text())
GAMES = json.loads((ROOT / 'configs/games.json').read_text())['practice']
BIN = ROOT / 'experiments/goal2/native/orienteer_ub2'


def times_from(board, roads, src):
    dist = {src: 0}
    queue = [(0, src)]
    while queue:
        d, p = heapq.heappop(queue)
        if d != dist[p]:
            continue
        dt = board.costs(p, roads)[0]
        for _, q in board.neighbors(p):
            if d + dt < dist.get(q, 1 << 30):
                dist[q] = d + dt
                heapq.heappush(queue, (d + dt, q))
    return dist


def solve(matrix, T, start_free, limit):
    payload = f"{len(matrix)} {T} {start_free}\n" + "\n".join(" ".join(map(str, r)) for r in matrix) + "\n"
    value, _, exact = subprocess.run([str(BIN), str(limit)], input=payload, text=True,
                                     capture_output=True, check=True).stdout.split()
    return int(value) if exact == '1' else None


class Day:
    def __init__(self, board, roads, T, limit):
        self.board, self.roads, self.T, self.limit = board, roads, T, limit
        self.spots = [p for p, s in board.spots.items() if s.stocks > 0]
        self.cache = {}

    def dist(self, p):
        if p not in self.cache:
            self.cache[p] = times_from(self.board, self.roads, p)
        return self.cache[p]

    def from_start(self, start):
        nodes = [start] + [p for p in self.spots if p != start]
        matrix = [[self.dist(a).get(b, 10**6) if a != b else 0 for b in nodes] for a in nodes]
        return solve(matrix, self.T, 1 if start in self.board.spots else 0, self.limit)

    def best_start(self):
        n = len(self.spots)
        matrix = [[0] * (n + 1)] + [[10**6] + [self.dist(a).get(b, 10**6) if a != b else 0
                                               for b in self.spots] for a in self.spots]
        return solve(matrix, self.T, 0, self.limit)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('question')
    parser.add_argument('--max-steps', type=int, default=140)
    parser.add_argument('--limit', type=int, default=60_000_000)
    args = parser.parse_args()
    q = args.question
    plan = json.loads((ROOT / GOAL['rows'][q]['best']['path']).read_text())
    board = Board.from_json(json.loads((ROOT / f"benchmarks/comparison-v1/inputs/{GAMES[q]}.json").read_text()))
    agents, history = board.initial_agents(plan['roles']), []
    patrols = plan['roles'].count(0)
    cap = sum(min(s.stocks, patrols) for s in board.spots.values())
    totals = dict(achieved=0, state=0, state_clear=0, start=0, clear=0)
    clear_cache = {}
    rows = []
    for d, row in enumerate(plan['rows']):
        roads, T = next_roads(board, history), board.day_steps[d]
        result = simulate_day(board, agents, roads, row['actions'], T)
        out = dict(day=d, T=T, achieved=result.servings, cap=cap)
        if T <= args.max_steps:
            actual, clear = Day(board, roads, T, args.limit), Day(board, {}, T, args.limit)
            starts = [a.pos for a in agents if a.kind == Kind.PATROL]
            per = [actual.from_start(s) for s in starts]
            per_clear = [clear.from_start(s) for s in starts]
            best = actual.best_start()
            if T not in clear_cache:
                clear_cache[T] = clear.best_start()
            best_clear = clear_cache[T]
            bound = lambda values: cap if None in values else min(cap, sum(values))
            out.update(state=bound(per), per=per, state_clear=bound(per_clear), per_clear=per_clear,
                       start=cap if best is None else min(cap, patrols * best),
                       clear=cap if best_clear is None else min(cap, patrols * best_clear))
        else:
            out.update(state=cap, state_clear=cap, start=cap, clear=cap, per=None, per_clear=None)
        for key in totals:
            totals[key] += out[key]
        rows.append(out)
        print(json.dumps(out), flush=True)
        agents = result.agents
        history.append(result.traffic)
    summary = dict(question=q, score=plan['score'], target=plan['score'][2] + 100, patrols=patrols,
                   cap=cap, max_steps=args.max_steps, totals=totals, rows=rows)
    (ROOT / f'artifacts/goal2/bounds/bounds-{q}.json').write_text(json.dumps(summary, indent=1) + '\n')
    print('RESULT', json.dumps(dict(question=q, target=summary['target'], **totals)), flush=True)


if __name__ == '__main__':
    main()
