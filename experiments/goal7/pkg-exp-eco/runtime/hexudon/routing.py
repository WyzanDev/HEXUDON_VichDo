"""Dijkstra with costs charged on departure, cached for one day's roads."""
from __future__ import annotations

from dataclasses import dataclass
import heapq

from .models import Board


@dataclass(frozen=True)
class Route:
    directions: tuple[int, ...]
    cells: tuple[int, ...]  # includes source
    time: int
    fuel: int


class Router:
    def __init__(self, board: Board, roads: dict[int, int]):
        self.board, self.roads = board, roads
        self.cache: dict[tuple[int, bool], tuple[dict, dict]] = {}

    def route(self, source: int, target: int, *, economy: bool = False) -> Route | None:
        key = source, economy
        if key not in self.cache:
            dist = {source: (0, 0)}
            prev = {}
            queue = [(0, 0, source)]
            while queue:
                primary, secondary, pos = heapq.heappop(queue)
                if dist[pos] != (primary, secondary):
                    continue
                time, fuel = self.board.costs(pos, self.roads)
                cost = (fuel, time) if economy else (time, fuel)
                for direction, dest in self.board.neighbors(pos):
                    candidate = primary + cost[0], secondary + cost[1]
                    if candidate < dist.get(dest, (float("inf"), float("inf"))):
                        dist[dest] = candidate
                        prev[dest] = pos, direction
                        heapq.heappush(queue, (*candidate, dest))
            self.cache[key] = dist, prev
        dist, prev = self.cache[key]
        if target not in dist:
            return None
        directions, cells = [], [target]
        while cells[-1] != source:
            pos, direction = prev[cells[-1]]
            directions.append(direction)
            cells.append(pos)
        primary, secondary = dist[target]
        time, fuel = (secondary, primary) if economy else (primary, secondary)
        return Route(tuple(reversed(directions)), tuple(reversed(cells)), time, fuel)

    eco_slack = -1  # research: prefer the economy route when it is at most this many steps slower and saves fuel

    def feasible(self, source: int, target: int, time: int, fuel: int) -> Route | None:
        if Router.eco_slack >= 0:
            fastest = self.route(source, target)
            economical = self.route(source, target, economy=True)
            if (fastest and economical and economical.fuel < fastest.fuel
                    and economical.time <= fastest.time + Router.eco_slack
                    and economical.time <= time and economical.fuel <= fuel):
                return economical
        fastest = self.route(source, target)
        if fastest and fastest.time <= time and fastest.fuel <= fuel:
            return fastest
        economical = self.route(source, target, economy=True)
        if economical and economical.time <= time and economical.fuel <= fuel:
            return economical
        return None


class ParetoRouter(Router):
    """Exact bounded time/fuel labels, built lazily for each source.

    A label with the same arrival cell and no more time/fuel dominates another
    for movement feasibility. Pickup rewards are deliberately not part of this
    oracle: alternative pickup sets require separate route generation.
    """
    def __init__(self, board, roads, *, horizon=None):
        super().__init__(board, roads)
        self.horizon = max(board.day_steps) if horizon is None else horizon
        self.pairs, self.frontiers = {}, {}
        self.adjacency = {p: tuple(board.neighbors(p)) for p, t in enumerate(board.cells) if t != 3}
        self.costs = {p: board.costs(p, roads) for p in self.adjacency}
        self.stats = {'sources': 0, 'labels': 0, 'resource_queries': 0, 'rescued_queries': 0}

    def route(self, source, target, *, economy=False):
        key = source, target, economy
        if key not in self.pairs:
            self.pairs[key] = super().route(source, target, economy=economy)
        return self.pairs[key]

    def _labels(self, source):
        if source not in self.frontiers:
            nodes, labels, least_fuel = [], {}, {}
            queue = [(0, 0, source, -1, -1)]
            while queue:
                time, fuel, pos, parent, direction = heapq.heappop(queue)
                if fuel >= least_fuel.get(pos, 10**9):
                    continue
                least_fuel[pos] = fuel
                index = len(nodes)
                nodes.append((time, fuel, pos, parent, direction))
                labels.setdefault(pos, []).append(index)
                dt, df = self.costs[pos]
                nt, nf = time + dt, fuel + df
                if nt > self.horizon or nf > self.board.fuel_limit:
                    continue
                for heading, target in self.adjacency[pos]:
                    if nf < least_fuel.get(target, 10**9):
                        heapq.heappush(queue, (nt, nf, target, index, heading))
            self.frontiers[source] = nodes, labels
            self.stats['sources'] += 1
            self.stats['labels'] += len(nodes)
        return self.frontiers[source]

    @staticmethod
    def _recover(nodes, index):
        time, fuel = nodes[index][:2]
        cells, directions = [], []
        while index >= 0:
            _, _, pos, parent, direction = nodes[index]
            cells.append(pos)
            if parent >= 0:
                directions.append(direction)
            index = parent
        return Route(tuple(reversed(directions)), tuple(reversed(cells)), time, fuel)

    def alternatives(self, source, target, *, limit=0):
        nodes, labels = self._labels(source)
        indexes = labels.get(target, [])
        if limit and len(indexes) > limit:
            # Keep endpoints and evenly spread intermediate resource tradeoffs.
            indexes = [indexes[round(i*(len(indexes)-1)/(limit-1))] for i in range(limit)] if limit > 1 else indexes[:1]
        return [self._recover(nodes, index) for index in indexes]

    def feasible(self, source, target, time, fuel):
        fastest = self.route(source, target)
        if fastest is None or fastest.time > time:
            return None
        if fastest.fuel <= fuel:
            return fastest
        self.stats['resource_queries'] += 1
        nodes, labels = self._labels(source)
        for index in labels.get(target, []):
            duration, consumed = nodes[index][:2]
            if duration > time:
                break
            if consumed <= fuel:
                self.stats['rescued_queries'] += 1
                return self._recover(nodes, index)
        return None
