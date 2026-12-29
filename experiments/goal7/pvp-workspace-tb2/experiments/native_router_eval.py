"""Measure a native Dijkstra backend without changing the planning policy."""
from contextlib import contextmanager
import hashlib
from pathlib import Path
from threading import Lock

import balance_eval
import bounded_eval
from hexudon.models import Terrain
from hexudon.native_metric import NativeMetric, ensure_native, kernel
from hexudon.routing import Route, Router


FUEL_PRICE = 0.0  # goal7: steps charged per unit of patrol fuel in the fastest-route metric (0 = time only)


def fuel_tolls(board, roads):
    # metric_paths prices a step on a cell as duration * (12 + toll); add FUEL_PRICE steps per fuel unit.
    tolls = {}
    for pos, terrain in enumerate(board.cells):
        if terrain == Terrain.POND:
            continue
        time, fuel = board.costs(pos, roads)
        if time and fuel:
            tolls[pos] = int(round(12 * FUEL_PRICE * fuel / time))
    return tolls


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
                    metric = NativeMetric(self.board, self.roads,
                                          fuel_tolls(self.board, self.roads) if FUEL_PRICE and not economy else {})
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


def main():
    binary = ensure_native()
    kernel()
    original = balance_eval.source_hashes
    path = Path(__file__).resolve()

    def hashes():
        return {**original(), str(path.relative_to(balance_eval.ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()}

    prepare = balance_eval.prepare_solver

    def prepare_with_route_kernel(settings):
        return {**prepare(settings), 'native_router': {
            'binary': binary.name, 'sha256': hashlib.sha256(binary.read_bytes()).hexdigest()}}

    balance_eval.source_hashes = hashes
    balance_eval.prepare_solver = prepare_with_route_kernel
    try:
        with use_native_routes():
            return bounded_eval.main()
    finally:
        balance_eval.source_hashes = original
        balance_eval.prepare_solver = prepare


if __name__ == '__main__':
    raise SystemExit(main())
