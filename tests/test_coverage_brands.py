import pytest

bridge = pytest.importorskip('experiments.legacy.coverage_bridge', exc_type=ImportError)
from experiments.legacy.coverage_daily import covering_actions
from hexudon.solvers.hybrid import CachedRouter
from hexudon.core.models import Board, Spot
from hexudon.core.simulator import simulate_day


def test_brand_routing_can_skip_an_unreachable_duplicate_shop():
    board = Board(5, 1, [0] * 5, {1: Spot(1, 0, 1), 2: Spot(2, 1, 1), 4: Spot(4, 0, 1)},
                  [0], 10, [4], 1, 2)
    agents = board.initial_agents([0])
    assert bridge.routes(board, {}, agents, 4, starts=[0], seconds=.1) is None
    tours = bridge.routes(board, {}, agents, 4, starts=[0], seconds=.1, cover_brands=True)
    assert tours is not None
    actual = simulate_day(board, agents, {}, [tours[0][2]], 4)
    assert actual.brands == {0, 1}


def test_brand_repair_prefers_a_missing_type_over_two_duplicate_servings():
    board = Board(7, 1, [0] * 7, {1: Spot(1, 1, 1), 3: Spot(3, 0, 1),
                                  4: Spot(4, 0, 1), 5: Spot(5, 0, 1)},
                  [3], 10, [4], 1, 2)
    agents = board.initial_agents([0])
    incumbent = [[2, 2]]
    assert simulate_day(board, agents, {}, incumbent, 4).brands == {0}
    plans = covering_actions(board, agents, {}, 4, CachedRouter(board, {}), incumbent,
                             variant=3, seconds=.1, cover_brands=True)
    assert plans
    best = max((simulate_day(board, agents, {}, plan, 4) for plan in plans), key=lambda result: len(result.brands))
    assert best.brands == {0, 1}
    assert best.servings == 2


def test_routing_accepts_a_partial_target_for_an_infeasible_full_day():
    board = Board(5, 1, [0] * 5, {1: Spot(1, 0, 1), 2: Spot(2, 1, 1), 4: Spot(4, 2, 1)},
                  [0], 10, [4], 1, 2)
    agents = board.initial_agents([0])
    assert bridge.routes(board, {}, agents, 4, starts=[0], seconds=.1, cover_brands=True) is None
    tours = bridge.routes(board, {}, agents, 4, starts=[0], seconds=.1,
                          cover_brands=True, minimum_brands=2)
    assert tours is not None
    assert simulate_day(board, agents, {}, [tours[0][2]], 4).brands == {0, 1}
