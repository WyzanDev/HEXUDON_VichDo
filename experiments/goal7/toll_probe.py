"""Whole-match probe: the unmodified live planner routing with a 'do not re-arm a jam' toll.

Usage: .venv/bin/python experiments/goal7/toll_probe.py BUSY_TOLL JAM_TOLL Q01 [Q03 ...]   (CPU-heavy)
Entering a jammed road cell costs 4 steps today and adds 4 cell-steps of own traffic, which on boards whose
jam threshold is <= 4 keeps the cell jammed for two more days. The live router sees only the 4 steps.
Here the router (hexudon.solvers.hybrid.CachedRouter, replaced inside this process only; nothing under hexudon/ is
edited) orders paths by time + toll, with a toll of BUSY_TOLL steps per busy road cell left and JAM_TOLL
per jammed one, and reports the path's TRUE time and fuel, so every plan is still validated at real cost.
Router.feasible falls back to the true fastest path when the tolled one does not fit. No toll on the last
day. Same config and seed as the live run (Stage 3 Exact, 20261108); offline, own-traffic forecast.
Writes artifacts/goal7/toll_probe/b<BUSY>j<JAM>-<map>.json.
"""
from __future__ import annotations

import heapq
import json
import sys
import time

from common import GAMES, LIVE_RUN, LIVE_TOTALS, OUT, ROOT, fixture
import hexudon.solvers.hybrid as hybrid
from hexudon.core.models import Board, Terrain
from hexudon.solvers.planning import day_seed
from hexudon.solvers.research_v3 import plan_day
from hexudon.core.routing import Router
from hexudon.core.simulator import next_roads

ORIGINAL = hybrid.CachedRouter


class TollRouter(ORIGINAL):
    tolls = {}  # road status -> extra ordering cost; set per day by run()

    def __init__(self, board, roads):
        super().__init__(board, roads)
        self.plain = Router(board, roads)

    def route(self, source, target, *, economy=False):
        if not economy and self.tolls and (source, False) not in self.cache:
            best, previous, queue = {source: (0, 0, 0)}, {}, [(0, 0, 0, source)]
            while queue:
                price, elapsed, fuel, pos = heapq.heappop(queue)
                if best[pos] != (price, elapsed, fuel):
                    continue
                dt, df = self.board.costs(pos, self.roads)
                toll = self.tolls.get(self.roads.get(pos, 0), 0) if self.board.cells[pos] == Terrain.ROAD else 0
                for direction, dest in self.board.neighbors(pos):
                    candidate = price + dt + toll, elapsed + dt, fuel + df
                    if dest not in best or candidate < best[dest]:
                        best[dest] = candidate
                        previous[dest] = pos, direction
                        heapq.heappush(queue, (*candidate, dest))
            self.cache[source, False] = ({p: (t, f) for p, (_, t, f) in best.items()}, previous)
        return super().route(source, target, economy=economy)

    def feasible(self, source, target, time, fuel):
        found = super().feasible(source, target, time, fuel)
        if found is None and self.tolls:
            fastest = self.plain.route(source, target)
            if fastest and fastest.time <= time and fastest.fuel <= fuel:
                return fastest
        return found


def run(busy, jam, q):
    data = json.loads((ROOT / 'runs' / GAMES[q] / LIVE_RUN / 'result.json').read_text())
    board = Board.from_json(fixture(q))
    agents = board.initial_agents(data['agent_types'])
    hybrid.CachedRouter = TollRouter
    history, brands, continuation, rows = [], set(), None, []
    for day, steps in enumerate(board.day_steps):
        TollRouter.tolls = {} if day + 1 == len(board.day_steps) else {1: busy, 2: jam}
        roads = next_roads(board, history)
        started = time.perf_counter()
        plan = plan_day(board, agents, roads, steps, collected_brands=brands,
                        refuel_threshold=data['planner'].get('refuel_threshold', .25),
                        seed=day_seed(data['seed'], board, day), search=data['planner'].get('search', {}),
                        day=day, traffic_history=history, continuation=continuation)
        agents = plan.result.agents
        brands.update(plan.result.brands)
        history.append(plan.result.traffic)
        continuation = getattr(plan, 'continuation', None)
        rows.append({'day': day, 'steps': steps, 'servings': plan.result.servings, 'types': len(plan.result.brands),
                     'live_servings': data['rows'][day]['result']['parts_today'],
                     'busy_cells': list(roads.values()).count(1), 'jam_cells': list(roads.values()).count(2),
                     'seconds': round(time.perf_counter() - started, 1), 'actions': plan.actions})
    score = [len(brands), sum(r['types'] for r in rows), sum(r['servings'] for r in rows)]
    out = {'map': q, 'busy_toll': busy, 'jam_toll': jam, 'score': score, 'live_score': data['final'],
           'delta_servings': score[2] - LIVE_TOTALS[q], 'max_day_seconds': max(r['seconds'] for r in rows),
           'rows': rows}
    (OUT / 'toll_probe').mkdir(parents=True, exist_ok=True)
    (OUT / 'toll_probe' / f'b{busy}j{jam}-{q}.json').write_text(json.dumps(out) + '\n')
    print(f'toll b{busy}j{jam}', q, 'score', score, 'live', data['final'], 'delta', out['delta_servings'],
          'per-day', [(r['servings'], r['live_servings']) for r in rows], flush=True)


if __name__ == '__main__':
    for name in sys.argv[3:]:
        run(int(sys.argv[1]), int(sys.argv[2]), name)
