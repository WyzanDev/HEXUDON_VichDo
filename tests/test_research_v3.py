from copy import deepcopy
from itertools import product
import pytest

from hexudon.solvers.coordinated import plan_day as coordinated_day, route_length
from hexudon.solvers.hybrid import Decoder
from hexudon.core.models import Board, Spot
from hexudon.solvers.research_v3 import cluster_optimize_row, plan_day, swap_star_candidates
from hexudon.core.simulator import simulate_day


def test_cluster_dp_matches_exhaustive_layer_choice():
    board = Board(8, 2, [0] * 16,
                  {1: Spot(1, 0, 1), 7: Spot(7, 0, 1), 8: Spot(8, 1, 1), 14: Spot(14, 1, 1)},
                  [15, 0], 100, [50], 3, 5)
    decoder = Decoder(board, board.initial_agents([1, 0]), {}, 50, set(), .25)
    selected = cluster_optimize_row(decoder, (7, 8), 1)
    expected = min(route_length(decoder, row, 1) for row in product([1, 7], [8, 14]))
    assert route_length(decoder, selected, 1) == expected
    assert [board.spots[p].brand for p in selected] == [0, 1]


def test_repeated_brand_layers_do_not_reuse_one_location():
    board = Board(4, 2, [0] * 8,
                  {1: Spot(1, 0, 2), 6: Spot(6, 0, 2), 2: Spot(2, 1, 2), 7: Spot(7, 1, 2)},
                  [3, 0], 100, [40], 3, 5)
    decoder = Decoder(board, board.initial_agents([1, 0]), {}, 40, set(), .25)
    selected = cluster_optimize_row(decoder, (1, 6, 2), 1)
    assert selected[:2] == (1, 6)
    assert len(set(selected)) == len(selected)


def test_swap_star_reinserts_at_new_position_instead_of_swapping_in_place():
    board = Board(12, 1, [0] * 12, {p: Spot(p, p, 2) for p in [2, 3, 8, 9]},
                  [0, 1, 10], 100, [50], 3, 5)
    decoder = Decoder(board, board.initial_agents([1, 0, 0]), {}, 50, set(), .25)
    goals = ((), (9, 2), (3, 8))
    assert ((), (2, 3), (9, 8)) in swap_star_candidates(decoder, goals, 64)
    assert swap_star_candidates(decoder, goals, 0) == []
    assert swap_star_candidates(decoder, goals, 64, insertions=0) == []


@pytest.mark.parametrize('terminal_access', [False, True])
def test_prototype_is_deterministic_valid_and_keeps_daily_incumbent(terminal_access):
    board = Board(6, 4, [0] * 24, {p: Spot(p, p % 3, 2) for p in [4, 7, 9, 12, 16, 19]},
                  [0, 5, 23], 8, [24], 3, 5)
    agents = board.initial_agents([1, 0, 0])
    initial = deepcopy(agents)
    options = {'coverage_seeds': 3, 'alns_iterations': 8, 'coverage_beam_width': 16,
               'coverage_beam_branches': 8, 'local_candidates': 4, 'rescue_candidates': 8,
               'exchange_candidates': 4, 'exchange_rounds': 1, 'polish_rounds': 2,
               'swap_star_candidates': 8, 'terminal_access': terminal_access}
    base = coordinated_day(board, agents, {}, 24, seed=7, search=options)
    first = plan_day(board, agents, {}, 24, seed=7, search=options)
    second = plan_day(board, agents, {}, 24, seed=7, search=options)
    assert first.actions == second.actions and first.diagnostics == second.diagnostics
    assert agents == initial
    key = lambda p: (len(p.result.brands), p.result.servings)
    assert key(first) >= key(base)
    assert simulate_day(board, agents, {}, first.actions, 24) == first.result
    assert first.diagnostics['future_day_rollouts'] == 0
