from hexudon.cover.coverage_repair import refine
from hexudon.solvers.hybrid import Decoder, HybridPlan
from hexudon.core.models import Board, Spot
from hexudon.core.simulator import simulate_day


def test_coverage_repair_prefers_one_missing_brand_to_an_extra_serving():
    # Both patrols can reach brand 0. The second patrol can instead visit
    # brand 1 and brand 2 via the opposite direction, losing one serving.
    board = Board(7, 1, [0] * 7, {0: Spot(0, 1, 2), 1: Spot(1, 2, 2),
                                  4: Spot(4, 0, 2), 5: Spot(5, 0, 2), 6: Spot(6, 0, 2)},
                  [4, 3], 10, [6], 1, 2)
    agents = board.initial_agents([0, 0])
    steps = board.day_steps[0]
    actions = [[2, 2], [2, 2, 2]]
    incumbent = HybridPlan(actions, simulate_day(board, agents, {}, actions, steps), [])
    decoder = Decoder(board, agents, {}, steps, {0, 1, 2}, .25)

    improved, _ = refine(board, agents, {}, steps, incumbent, decoder, rounds=2)

    result = simulate_day(board, agents, {}, improved.actions, steps)
    assert incumbent.result.brands == {0}
    assert result.brands == {0, 1, 2}
    assert result.servings == 5 < incumbent.result.servings == 6
    assert decoder.key(improved)[:3] > decoder.key(incumbent)[:3]
