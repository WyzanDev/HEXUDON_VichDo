"""Price route columns by their marginal traffic impact on a saved continuation."""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
from math import ceil

from practice_traffic import Grid, marginal_prices
from hexudon.core.models import Terrain


class RoadForecast:
    def __init__(self, board, roads, today, yesterday, tomorrow, tomorrow_uses, later_uses, *, scale):
        # For the second day, the saved traffic from tomorrow is a forecast.
        busy, jammed = ceil(board.busy_threshold), ceil(board.jammed_threshold)
        self.crossings = {}
        for pos in tomorrow_uses.keys() | later_uses.keys():
            if board.cells[pos] != Terrain.ROAD:
                continue
            near = 2 * tomorrow_uses[pos]
            later = later_uses[pos]
            terms = (
                (busy - yesterday[pos], near),
                (jammed - yesterday[pos], 2 * near),
                (busy - tomorrow[pos], later),
                (jammed - tomorrow[pos], 2 * later),
            )
            self.crossings[pos] = tuple((threshold, cost) for threshold, cost in terms
                                        if threshold > 0 and cost)
        grid = Grid(board, roads)
        prices = marginal_prices(board, grid, today, yesterday, tomorrow, tomorrow_uses, later_uses, scale)
        self.tolls = {pos: value // (3 * grid.duration[pos]) for pos, value in prices.items()}

    @lru_cache(maxsize=16_384)
    def cost(self, pos, traffic):
        return sum(cost for threshold, cost in self.crossings[pos] if traffic >= threshold)

    def marginal(self, other: Counter, route: Counter):
        return sum(self.cost(pos, other[pos] + duration) - self.cost(pos, other[pos])
                   for pos, duration in route.items() if pos in self.crossings)
