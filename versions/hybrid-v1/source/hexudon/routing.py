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

    def feasible(self, source: int, target: int, time: int, fuel: int) -> Route | None:
        fastest = self.route(source, target)
        if fastest and fastest.time <= time and fastest.fuel <= fuel:
            return fastest
        economical = self.route(source, target, economy=True)
        if economical and economical.time <= time and economical.fuel <= fuel:
            return economical
        return None
