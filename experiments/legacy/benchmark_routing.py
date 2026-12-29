"""Offline cost-oracle experiment. This does not replace the production solver.

Run: .venv/bin/python experiments/legacy/benchmark_routing.py
"""
from __future__ import annotations

import argparse
import heapq
import statistics
import time

import hexudon.solvers.greedy as greedy
from hexudon.core.models import Agent, Board, road_statuses
from hexudon.core.records import read, save
from hexudon.core.routing import Route, Router


class CachedDijkstra(Router):
    def __init__(self, board, roads):
        super().__init__(board, roads)
        self.pairs = {}

    def route(self, source, target, *, economy=False):
        key = source, target, economy
        if key not in self.pairs:
            self.pairs[key] = super().route(source, target, economy=economy)
        return self.pairs[key]


class CachedAStar:
    def __init__(self, board, roads):
        self.board, self.roads = board, roads
        self.pairs = {}

    def distance(self, source, target):
        r1, c1 = divmod(source, self.board.width)
        r2, c2 = divmod(target, self.board.width)
        q1 = c1 - (r1 + (r1 & 1)) // 2
        q2 = c2 - (r2 + (r2 & 1)) // 2
        dq, dr = q1 - q2, r1 - r2
        return (abs(dq) + abs(dr) + abs(dq + dr)) // 2

    def route(self, source, target, *, economy=False):
        key = source, target, economy
        if key not in self.pairs:
            self.pairs[key] = self.search(source, target, economy)
        return self.pairs[key]

    def search(self, source, target, economy):
        # Each edge costs at least one step and one fuel in the movement oracle.
        h = self.distance(source, target)
        queue = [(h, h, 0, 0, source)]
        dist = {source: (0, 0)}
        prev = {}
        while queue:
            _, _, primary, secondary, pos = heapq.heappop(queue)
            if dist[pos] != (primary, secondary):
                continue
            if pos == target:
                directions, cells = [], [target]
                while cells[-1] != source:
                    before, direction = prev[cells[-1]]
                    directions.append(direction)
                    cells.append(before)
                time_cost, fuel_cost = (secondary, primary) if economy else (primary, secondary)
                return Route(tuple(reversed(directions)), tuple(reversed(cells)), time_cost, fuel_cost)
            duration, fuel = self.board.costs(pos, self.roads)
            first, second = (fuel, duration) if economy else (duration, fuel)
            for direction, dest in self.board.neighbors(pos):
                candidate = primary + first, secondary + second
                if candidate < dist.get(dest, (float('inf'), float('inf'))):
                    dist[dest] = candidate
                    prev[dest] = pos, direction
                    lower = self.distance(dest, target)
                    heapq.heappush(queue, (candidate[0] + lower, candidate[1] + lower, *candidate, dest))
        return None


def trace_queries(board, observation):
    calls = []
    class TracedRouter(Router):
        def route(self, source, target, *, economy=False):
            calls.append((source, target, economy))
            return super().route(source, target, economy=economy)
    original = greedy.Router
    greedy.Router = TracedRouter
    try:
        greedy.plan_day(board, [Agent.from_json(a) for a in observation['agents']],
                        road_statuses(observation), observation['steps_today'])
    finally:
        greedy.Router = original
    return calls


def replay_calls(cls, board, roads, calls):
    router = cls(board, roads)
    values = []
    started = time.perf_counter()
    for source, target, economy in calls:
        result = router.route(source, target, economy=economy)
        values.append(None if result is None else (result.time, result.fuel))
    return time.perf_counter() - started, values


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--output', default='artifacts/research/router-benchmark.json')
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error('--repeats must be positive')
    suite = read('artifacts/baseline-batch/summary.json')
    examples = [('practice', 'Q01'), ('practice', 'Q07'), ('mock_test', 'Q18')]
    report = {'purpose': 'Cost-oracle timing, not a score comparison or a full A* solver.',
              'heuristic': 'Exact geometric hex distance times unit lower bounds (time, fuel).',
              'notes': ['Every strategy starts with an empty cache for each timing repeat.',
                        'Pair caching changes reconstruction cost independently of A*.',
                        'Only cost-pair equivalence is asserted; equal-cost paths may collect different incidental udon.',
                        'These are three day-0 traces, not all maps or query patterns.'], 'cases': []}
    for group, question in examples:
        item = next(r for r in suite['runs'] if r['group'] == group and r['question'] == question)
        config = read(item['run'] + '/result.json')['config']
        observation = read(item['run'] + '/days/day00/observation.json')
        board = Board.from_json(config)
        calls = trace_queries(board, observation)
        case = {'group': group, 'question': question, 'day': 0,
                'grid': [board.width, board.height], 'calls': len(calls),
                'unique_sources_and_modes': len({(s, e) for s, t, e in calls}),
                'unique_pairs_and_modes': len(set(calls)), 'timings': {}}
        expected = None
        for name, cls in [('dijkstra_source_cache', Router),
                          ('dijkstra_source_and_pair_cache', CachedDijkstra),
                          ('astar_pair_cache', CachedAStar)]:
            times = []
            for _ in range(args.repeats):
                seconds, values = replay_calls(cls, board, road_statuses(observation), calls)
                if expected is None:
                    expected = values
                assert values == expected, (question, name, 'costs differ')
                times.append(seconds)
            case['timings'][name] = {'median_seconds': statistics.median(times),
                                     'samples': times, 'same_costs_as_dijkstra': True}
        report['cases'].append(case)
        save(args.output, report)
        print(case, flush=True)


if __name__ == '__main__':
    main()
