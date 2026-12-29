from itertools import permutations, product
import random

from hexudon.solvers.hybrid import Decoder
from hexudon.core.models import Board, Spot
from hexudon.patrol.patrol_dp import refine, refine_fragments, solve_pool
from hexudon.core.simulator import simulate_day


def test_resource_dp_matches_exhaustive_routes_with_time_fuel_and_group_rewards():
    # Nonmetric edges and different time/fuel tradeoffs exercise Pareto labels,
    # rather than comparing two implementations of the same recurrence.
    for seed in range(4):
        rng = random.Random(seed)
        n, steps, fuel = 5, 13, 12
        prizes = [rng.randrange(3) for _ in range(n)]
        brands = [rng.randrange(3) for _ in range(n)]
        edges = [[[(0, 0), (0, 0)] if i == j else
                  [(rng.randrange(1, 7), rng.randrange(1, 6)),
                   (rng.randrange(1, 7), rng.randrange(1, 6))]
                  for j in range(n+1)] for i in range(n+1)]
        outside_global, outside_day = 1, 2
        expected = (0, 0, 0, 0)
        for length in range(1, n+1):
            for path in permutations(range(n), length):
                covered = sum(1 << b for b in set(brands[p] for p in path))
                head = ((covered & ~outside_global).bit_count(),
                        (covered & ~outside_day).bit_count(), sum(prizes[p] for p in path))
                for modes in product(range(2), repeat=length):
                    time = consumed = previous = 0
                    for target, mode in zip(path, modes):
                        cost = edges[previous][target+1][mode]
                        time += cost[0]
                        consumed += cost[1]
                        previous = target+1
                    if time <= steps and consumed <= fuel:
                        expected = max(expected, (*head, -consumed))
        routes, diagnostic = solve_pool(prizes, brands, edges, steps, fuel,
                                        outside_global=outside_global, outside_day=outside_day)
        assert tuple(routes[0]['score']) == expected
        assert diagnostic['complete_on_retained_graph']
        for route in routes:
            previous = time = consumed = 0
            for target, mode in route['path']:
                cost = edges[previous][target+1][mode]
                time += cost[0]
                consumed += cost[1]
                previous = target+1
            assert time == route['time'] <= steps
            assert consumed == -route['score'][3] <= fuel


def test_work_limit_reports_incomplete_with_a_feasible_route():
    edges = [[[(1, 1), (2, 0)] for _ in range(5)] for _ in range(5)]
    routes, info = solve_pool([1]*4, list(range(4)), edges, 20, 20, work_limit=1)
    assert info['work_units'] <= 1
    assert not info['complete_on_retained_graph']
    assert routes[0]['time'] <= 20


def test_fixed_endpoint_is_mandatory_and_cannot_be_used_before_other_targets():
    edges = [[[(1, 1), (2, 0)] for _ in range(5)] for _ in range(5)]
    routes, info = solve_pool([1, 1, 1, 0], [0, 1, 2, 3], edges, 4, 4,
                             required_end=3, outside_global=8, outside_day=8, keep=16)
    assert info['complete_on_retained_graph']
    assert routes[0]['score'][:3] == [3, 3, 3]
    for route in routes:
        assert route['path'][-1][0] == 3
        assert route['time'] <= 4 and -route['score'][3] <= 4


def test_fleet_rewrite_respects_shared_stock_refuelling_and_is_reproducible():
    board = Board(7, 3, [0]*21, {p: Spot(p, p % 3, 1) for p in [1, 4, 6, 8, 12, 18]},
                  [0, 0, 20], 20, [24], 3, 5)
    agents = board.initial_agents([1, 0, 0])
    agents[1].fuel = 0  # guaranteed refill at starting tanker
    decoder = Decoder(board, agents, {}, 24, set(), .25)
    initial = decoder.decode(((), (), ()), fill=True).plan
    first, _, info = refine(board, agents, {}, 24, initial, decoder, targets=6)
    second, _, other_info = refine(board, agents, {}, 24, initial, decoder, targets=6)
    assert first.actions == second.actions and info == other_info
    assert decoder.key(first) >= decoder.key(initial)
    assert simulate_day(board, agents, {}, first.actions, 24) == first.result
    assert info['future_day_rollouts'] == 0


def test_fragment_splicing_preserves_endpoints_suffix_and_fuel_feasibility():
    board = Board(9, 3, [0]*27, {p: Spot(p, p % 4, 1) for p in [2, 4, 6, 8, 10, 16, 18, 22, 26]},
                  [0, 5, 24], 100, [48], 3, 5)
    agents = board.initial_agents([1, 0, 0])
    decoder = Decoder(board, agents, {}, 48, set(), .25)
    initial = decoder.decode(((), (8, 18, 4), (2, 26, 10)), fill=True).plan
    first, proposals, info = refine_fragments(board, agents, {}, 48, initial, decoder,
                                             windows=3, window_steps=24, targets=10)
    second, _, _ = refine_fragments(board, agents, {}, 48, initial, decoder,
                                    windows=3, window_steps=24, targets=10)
    assert proposals and info['calls']
    assert first.actions == second.actions
    assert decoder.key(first) >= decoder.key(initial)
    assert [a.pos for a in first.result.agents] == [a.pos for a in initial.result.agents]
    assert all(a.fuel >= old.fuel for a, old in zip(first.result.agents, initial.result.agents))
    assert not any(c.get('rejected_by_simulator', 0) for c in info['calls'])
    for proposal in proposals:
        result = simulate_day(board, agents, {}, proposal.actions, 48)
        assert [a.pos for a in result.agents] == [a.pos for a in initial.result.agents]
