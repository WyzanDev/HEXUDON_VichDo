from collections import Counter
from pathlib import Path

from hexudon.core.models import Board, Terrain


def test_forecast_counts_only_congestion_thresholds_crossed_by_the_route(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'experiments'))
    from practice_forecast import RoadForecast

    board = Board(3, 1, [Terrain.PLAIN, Terrain.ROAD, Terrain.PLAIN], {}, [0],
                  20, [12, 12, 12], 3, 5)
    forecast = RoadForecast(board, {}, Counter({1: 2}), Counter({1: 1}), Counter({1: 2}),
                            Counter({1: 2}), Counter({1: 3}), scale=1)
    assert forecast.marginal(Counter({1: 1}), Counter({1: 3, 2: 10})) == 18
    assert forecast.marginal(Counter({1: 4}), Counter({1: 3})) == 0
