import pytest

from hexudon.solvers.hybrid import Decoder, HybridPlan
from hexudon.core.models import Agent, Board, Kind, Spot
from hexudon.patrol.patrol_beam import refine
from hexudon.patrol.patrol_local import refine as local_refine
from hexudon.patrol.patrol_ils import refine as ils_refine
from hexudon.patrol.patrol_select import refine as select_refine
from hexudon.patrol.patrol_dp import refuel_boundaries
from hexudon.core.simulator import simulate_day


def test_refill_is_detected_when_it_refunds_the_arrival_cost():
    board = Board(3, 1, [0, 0, 0], {}, [0, 1], 2, [4], 1, 2)
    agents = board.initial_agents([0, 1])
    actions = [[2, 2], []]
    result = simulate_day(board, agents, {}, actions, 4, capture=True)
    assert [frame['agents'][0]['fuel'] for frame in result.frames] == [2, 2, 2, 2, 1]
    assert refuel_boundaries(board, agents[0], {}, actions[0], result.frames, 0) == [(1, 2, 1)]
    assert refuel_boundaries(board, agents[0], {}, actions[0], result.frames, 0,
                             account_for_spending=False) == []


def test_mid_move_refill_is_anchored_after_the_move_finishes():
    board = Board(4, 1, [0, 2, 0, 0], {}, [0, 3], 4, [5], 1, 2)
    agents = [Agent(Kind.PATROL, 1, 3), Agent(Kind.REFUEL, 0, 0)]
    actions = [[2], [2]]
    result = simulate_day(board, agents, {}, actions, 5, capture=True)
    assert result.frames[2]['agents'][0]['fuel'] == 4
    assert result.frames[3]['agents'][0]['fuel'] == 2
    expected = [(1, 3, 2)]
    assert refuel_boundaries(board, agents[0], {}, actions[0], result.frames, 0) == expected
    assert refuel_boundaries(board, agents[0], {}, actions[0], result.frames, 0,
                             account_for_spending=False) == expected


def test_beam_uses_the_refunded_fuel_to_collect_an_additional_type():
    board = Board(4, 1, [0] * 4, {1: Spot(1, 0, 1), 3: Spot(3, 1, 1)},
                  [0, 1], 2, [6], 1, 2)
    agents = board.initial_agents([0, 1])
    actions = [[2, 2], []]
    incumbent = HybridPlan(actions, simulate_day(board, agents, {}, actions, 6), [])
    decoder = Decoder(board, agents, {}, 6, set(), .25)
    legacy, _, _ = refine(board, agents, {}, 6, incumbent, decoder,
                          width=64, keep=4, work_limit=20_000)
    improved, _, diagnostics = refine(board, agents, {}, 6, incumbent, decoder,
                                      width=64, keep=4, work_limit=20_000,
                                      refuel_boundary_detection=True)
    assert legacy.result.brands == {0}
    assert improved.result.brands == {0, 1}
    assert any(call['prefix_time'] == 2 for call in diagnostics['calls'])


@pytest.mark.parametrize('refiner,options', [
    (refine, {'width': 64, 'keep': 4, 'work_limit': 20_000}),
    (local_refine, {'iterations': 2}),
    (ils_refine, {'iterations': 4, 'seed': 20261114}),
    (select_refine, {'orders': 2, 'width': 32, 'keep': 4}),
])
@pytest.mark.parametrize('patrol_actions', [[2], [2, -6]])
def test_refinement_can_depart_after_a_refill_during_wait(refiner, options, patrol_actions):
    board = Board(4, 1, [0] * 4, {1: Spot(1, 0, 1), 3: Spot(3, 1, 1)},
                  [0, 3], 2, [8], 1, 2)
    agents = board.initial_agents([0, 1])
    agents[0].fuel = 1
    actions = [list(patrol_actions), [5, 5]]
    incumbent = HybridPlan(actions, simulate_day(board, agents, {}, actions, 8), [])
    decoder = Decoder(board, agents, {}, 8, set(), .25)
    legacy = refiner(board, agents, {}, 8, incumbent, decoder, **options)[0]
    improved = refiner(board, agents, {}, 8, incumbent, decoder,
                       refuel_boundary_detection=True, **options)[0]
    assert legacy.result.brands == {0}
    assert improved.result.brands == {0, 1}
