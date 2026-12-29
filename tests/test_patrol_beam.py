import random

from hexudon.solvers.hybrid import Decoder
from hexudon.core.models import Board, Spot
from hexudon.patrol.patrol_beam import refine, solve_pool
from hexudon.core.simulator import simulate_day


def test_wide_beam_matches_exhaustive_small_pickup_graph_with_incidental_rewards():
    for seed in range(3):
        rng = random.Random(seed)
        n, budget, capacity = 5, 12, 10
        prizes, brands = [1, 1, 1, 1, 1], [0, 1, 1, 2, 3]
        edges = []
        for source in range(n+1):
            row = []
            for target in range(n+1):
                pickup = 0 if target == 0 else (1 << (target-1))
                if target and rng.random() < .3:
                    pickup |= 1 << rng.randrange(n)
                row.append([(rng.randrange(1, 5), rng.randrange(1, 4), pickup),
                            (rng.randrange(1, 5), rng.randrange(1, 4), pickup)])
            edges.append(row)
        best = (0, 0, 0, 0)

        def visit(last, mask, covered, parts, time, fuel):
            nonlocal best
            best = max(best, ((covered & ~1).bit_count(), (covered & ~2).bit_count(), parts, -fuel))
            for target in range(n):
                if mask & (1 << target):
                    continue
                for cost_time, cost_fuel, pickups in edges[last][target+1]:
                    if time+cost_time > budget or fuel+cost_fuel > capacity:
                        continue
                    new = [p for p in range(n) if pickups & (1 << p) and not mask & (1 << p)]
                    next_brands = covered
                    for p in new:
                        next_brands |= 1 << brands[p]
                    visit(target+1, mask | pickups, next_brands, parts+sum(prizes[p] for p in new),
                          time+cost_time, fuel+cost_fuel)
        visit(0, 0, 0, 0, 0, 0)
        routes, info = solve_pool(prizes, brands, edges, budget, capacity, width=4096,
                                 outside_global=1, outside_day=2)
        assert tuple(routes[0]['score']) == best
        assert not info['work_cutoff']
        assert not info['exact_pricing']


def test_beam_work_cutoff_keeps_a_valid_completed_route():
    edges = [[[(1, 1, 1 << max(0, j-1))]*2 for j in range(4)] for _ in range(4)]
    routes, info = solve_pool([1]*3, [0, 1, 2], edges, 10, 10, work_limit=1)
    assert info['work_cutoff'] and info['work_units'] <= 1
    assert routes[0]['time'] <= 10


def test_refuel_prefix_and_fleet_actions_remain_valid_and_deterministic():
    board = Board(6, 3, [0]*18, {p: Spot(p, p % 3, 1) for p in [1, 4, 6, 9, 12, 16]},
                  [0, 5, 17], 8, [32], 3, 5)
    agents = board.initial_agents([1, 0, 0])
    decoder = Decoder(board, agents, {}, 32, set(), .25)
    initial = decoder.decode(((), (), ()), fill=True).plan
    first, proposals, info = refine(board, agents, {}, 32, initial, decoder, width=64)
    second, _, other_info = refine(board, agents, {}, 32, initial, decoder, width=64)
    assert first.actions == second.actions and info == other_info
    assert proposals and decoder.key(first) >= decoder.key(initial)
    assert simulate_day(board, agents, {}, first.actions, 32) == first.result
    for proposal in proposals:
        simulate_day(board, agents, {}, proposal.actions, 32)
    assert not any(c.get('rejected_by_simulator', 0) for c in info['calls'])
    assert info['future_day_rollouts'] == 0
