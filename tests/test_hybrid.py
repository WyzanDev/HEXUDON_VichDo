from copy import deepcopy
import random

from hexudon.solvers.greedy import plan_day as baseline
from hexudon.solvers.hybrid import plan_day
from hexudon.core.models import Agent, Board, Kind, Spot
from hexudon.solvers.planning import day_seed
from hexudon.core.simulator import simulate_day


SEARCH = {'beam_width': 2, 'beam_depth': 3, 'branch_factor': 3, 'alns_iterations': 8}


def score(p):
    return len(p.result.brands), p.result.servings


def test_fixed_seed_produces_identical_plans_and_diagnostics():
    b = Board(6, 4, [0]*24, {p: Spot(p, p % 3, 2) for p in [4, 7, 9, 12, 16, 19]},
              [0, 5, 23], 8, [24], 3, 5)
    agents = b.initial_agents([1, 0, 0])
    original = deepcopy(agents)
    first = plan_day(b, agents, {}, 24, seed=123, search=SEARCH)
    second = plan_day(b, agents, {}, 24, seed=123, search=SEARCH)
    assert first.actions == second.actions and first.diagnostics == second.diagnostics
    assert agents == original
    assert score(first) >= score(baseline(b, agents, {}, 24))


def test_cooperative_decoder_can_rescue_empty_patrols():
    b = Board(5, 3, [0]*15, {8: Spot(8, 2, 1)}, [5, 7, 10], 6, [18], 3, 5)
    agents = [Agent(Kind.REFUEL, 5), Agent(Kind.PATROL, 7, 0), Agent(Kind.PATROL, 10, 0)]
    p = plan_day(b, agents, {}, 18, seed=0, search=SEARCH)
    assert p.result.servings >= 1
    assert simulate_day(b, agents, {}, p.actions, 18).servings == p.result.servings


def test_random_small_boards_have_valid_incumbents():
    for seed in range(5):
        rng = random.Random(seed)
        cells = [rng.choice([0, 0, 1, 2]) for _ in range(30)]
        points = [7, 9, 13, 17, 22, 26]
        for p in [0, 5, 29] + points:
            cells[p] = 0
        b = Board(6, 5, cells, {p: Spot(p, p % 4, 2) for p in points}, [0, 5, 29], 9, [25], 3, 5)
        agents = b.initial_agents([1, 0, 0])
        p = plan_day(b, agents, {}, 25, seed=seed, search=SEARCH)
        checked = simulate_day(b, agents, {}, p.actions, 25)
        assert checked.servings == p.result.servings
        assert score(p) >= score(baseline(b, agents, {}, 25))


def test_seed_derivation_is_explicit_and_order_independent():
    board = Board(2, 1, [0, 0], {}, [0, 1], 10, [4] * 5, 3, 5)
    expected = day_seed(20261108, board, 3)
    day_seed(20261108, board, 10)
    assert day_seed(20261108, board, 3) == expected
    assert day_seed(20261108, board, 4) != expected
    assert day_seed(7, board, 3) != expected
