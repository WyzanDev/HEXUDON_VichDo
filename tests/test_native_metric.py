from pathlib import Path

from hexudon.core.models import Board, Terrain
from hexudon.native.native_metric import NativeMetric


def test_native_metric_preserves_the_weighted_grid_paths(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'experiments'))
    from practice_trajectory import Metric

    board = Board(4, 3, [Terrain.PLAIN, Terrain.ROAD, Terrain.ROAD, Terrain.PLAIN,
                         Terrain.MOUNTAIN, Terrain.POND, Terrain.ROAD, Terrain.PLAIN,
                         Terrain.PLAIN, Terrain.PLAIN, Terrain.ROAD, Terrain.PLAIN],
                  {}, [0], 20, [15], 2, 4)
    roads = {1: 0, 2: 1, 6: 2, 10: 0}
    for tolls in ({}, {1: 20, 2: 7, 10: 5}):
        python = Metric(board, roads, tolls)
        native = NativeMetric(board, roads, tolls)
        for start in range(len(board.cells)):
            for end in range(len(board.cells)):
                assert native.route(start, end) == python.route(start, end)
