from itertools import product

from hexudon.solvers.hybrid import Decoder, HybridPlan
from hexudon.core.models import Board, Spot
from hexudon.cover.short_routes import refine
from hexudon.core.simulator import InvalidPlan, simulate_day


def test_short_route_joint_search_matches_exhaustive_full_coverage():
    spots = {p: Spot(p, brand, 3) for p, brand in [(1, 0), (2, 0), (3, 1), (4, 1), (5, 2)]}
    board = Board(7, 1, [0] * 7, spots, [6, 0, 5], 20, [6], 3, 5)
    agents = board.initial_agents([1, 0, 0])
    actions = [[], [2, 2], [5, 5]]
    current = HybridPlan(actions, simulate_day(board, agents, {}, actions, 6), [])
    decoder = Decoder(board, agents, {}, 6, set(), .25)

    rows = [list(row) for length in range(4) for row in product((2, 5), repeat=length)]
    expected = 0
    for left, right in product(rows, repeat=2):
        try:
            replay = simulate_day(board, agents, {}, [[], left, right], 6)
        except InvalidPlan:
            continue
        if replay.brands == current.result.brands:
            expected = max(expected, replay.servings)

    best, diagnostic = refine(board, agents, {}, 6, current, decoder, work_limit=20_000)
    assert expected == best.result.servings == 7
    assert diagnostic['gain'] == 2
    assert diagnostic['time_upper'] >= expected
    assert best.result.brands == current.result.brands
    assert simulate_day(board, agents, {}, best.actions, 6) == best.result


def test_short_route_declines_when_tighter_stock_can_bind():
    spots = {1: Spot(1, 0, 1)}
    board = Board(3, 1, [0] * 3, spots, [0, 2], 10, [4], 3, 5)
    agents = board.initial_agents([0, 0])
    current = HybridPlan([[], []], simulate_day(board, agents, {}, [[], []], 4), [])
    decoder = Decoder(board, agents, {}, 4, set(), .25)
    best, diagnostic = refine(board, agents, {}, 4, current, decoder, work_limit=100)
    assert best is current
    assert diagnostic['status'] == 'shared stock can bind'


def test_short_route_values_new_brand_above_servings():
    spots = {p: Spot(p, int(p == 0), 1) for p in (0, 3, 4, 5, 6)}
    board = Board(7, 1, [0] * 7, spots, [3], 10, [6], 3, 5)
    agents = board.initial_agents([0])
    actions = [[2, 2, 2]]
    current = HybridPlan(actions, simulate_day(board, agents, {}, actions, 6), [])
    decoder = Decoder(board, agents, {}, 6, {0}, .25)
    best, diagnostic = refine(board, agents, {}, 6, current, decoder, work_limit=10_000)
    assert current.result.servings == 4
    assert best.result.servings == 2
    assert best.result.brands == {0, 1}
    assert diagnostic['types_gain'] == 1
