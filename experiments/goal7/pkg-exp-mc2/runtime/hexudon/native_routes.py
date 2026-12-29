"""Route queries through the native Dijkstra kernel (same routes, faster).

Packaged copy of `use_native_routes` from the goal7 research harness (experiments/native_router_eval.py), without
the experiment-only fuel pricing. It patches `Router.route` for the duration of the context.
"""
from contextlib import contextmanager
from threading import Lock

from .models import Terrain
from .native_metric import NativeMetric
from .routing import Route, Router


@contextmanager
def use_native_routes():
    original = Router.route
    initialization = Lock()

    def route(self, source, target, *, economy=False):
        cells = self.board.cells
        if not (0 <= source < len(cells) and 0 <= target < len(cells)) or cells[source] == Terrain.POND:
            return original(self, source, target, economy=economy)
        modes = self.__dict__.setdefault('_native_route_metrics', {})
        metric = modes.get(economy)
        if metric is None:
            with initialization:
                metric = modes.get(economy)
                if metric is None:
                    metric = NativeMetric(self.board, self.roads, {})
                    if economy:
                        metric.time, metric.fuel = metric.fuel, metric.time
                    modes[economy] = metric
        result = metric.route(source, target)
        key = source, economy
        if key not in self.cache:
            primary, secondary, parents, directions = metric.trees[source]
            distances = {cell: (value, secondary[cell])
                         for cell, value in enumerate(primary) if value >= 0}
            previous = {cell: (parent, directions[cell])
                        for cell, parent in enumerate(parents) if parent >= 0}
            self.cache.setdefault(key, (distances, previous))
        if result is None or not economy:
            return result
        return Route(result.directions, result.cells, result.fuel, result.time)

    Router.route = route
    try:
        yield original
    finally:
        Router.route = original
