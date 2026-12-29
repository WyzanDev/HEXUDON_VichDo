from itertools import product
import random

import pytest

from hexudon.core.models import Agent, Board, Kind, Spot
from hexudon.solvers.hybrid import Plan
from hexudon.cover.route_master import recombine, select_routes
from hexudon.core.simulator import FixedTankerReplay, InvalidPlan, simulate_day


def brute(stocks, brands, pools, previous):
    best = None
    for choice in product(*[range(len(pool)) for pool in pools]):
        counts = [0] * len(stocks)
        fuel = 0
        for pool, index in zip(pools, choice):
            fuel += pool[index]['fuel']
            for p in pool[index]['points']:
                counts[p] += 1
        seen = {brands[p] for p, count in enumerate(counts) if count and stocks[p] > 0}
        old = {b for b, present in enumerate(previous) if present}
        key = [len(seen | old), len(seen), sum(min(s, c) for s, c in zip(stocks, counts)), fuel]
        if best is None or key > best:
            best = key
    return best


def test_native_master_matches_complete_enumeration_with_stock_caps():
    for seed in range(5):
        rng = random.Random(seed)
        stocks = [rng.randint(1, 3) for _ in range(6)]
        brands = [p % 3 for p in range(6)]
        previous = [True, False, bool(seed % 2)]
        pools = [[{'points': sorted(rng.sample(range(6), rng.randrange(5))), 'fuel': rng.randrange(20)}
                  for _ in range(4)] for _ in range(3)]
        result = select_routes(stocks, brands, pools, previous, node_limit=100_000)
        assert result['score'] == brute(stocks, brands, pools, previous)
        assert result['optimal_within_retained_pool']


def test_node_limit_is_reported_without_claiming_global_optimality():
    pools = [[{'points': [p], 'fuel': 1} for p in range(3)] for _ in range(2)]
    result = select_routes([1, 1, 1], [0, 1, 2], pools, [False]*3, node_limit=1)
    assert not result['optimal_within_retained_pool']
    assert result['score'] >= [0, 0, 0, 0]


def test_deterministic_work_limit_preserves_feasible_incumbent():
    pools = [[{'points': [], 'fuel': 0}, {'points': [0], 'fuel': 1}],
             [{'points': [], 'fuel': 0}, {'points': [1], 'fuel': 1}]]
    result = select_routes([1, 1], [0, 1], pools, [False, False], node_limit=100_000, work_limit=1)
    assert result['score'] == [0, 0, 0, 0]
    assert not result['optimal_within_retained_pool']
    assert result['work_units'] <= 1


def test_fixed_tanker_recombination_matches_refuelling_and_capped_pickups():
    board = Board(5, 2, [0] * 10,
                  {1: Spot(1, 0, 1), 2: Spot(2, 1, 1), 3: Spot(3, 1, 2)},
                  [0, 1, 4], 10, [8], 3, 5)
    agents = [Agent(Kind.REFUEL, 0, 0), Agent(Kind.PATROL, 1, 2), Agent(Kind.PATROL, 4, 2)]
    actions = [[2, 2, -4], [2, -6], [5, 5, -4]]
    result = simulate_day(board, agents, {}, actions, 8)
    assert result.servings == 3
    assert result.agents[1].fuel == result.agents[2].fuel == 10
    incumbent = Plan(actions, result, [])
    combined, metadata = recombine(board, agents, {}, 8, incumbent, [incumbent], set())
    assert metadata['score'] == [2, 2, 3, 20]
    assert combined[1] == result
    assert metadata['status'] == 'checked by full simulator'
    assert combined[2]  # observed tanker/patrol co-location is retained in logs


def test_cached_replay_refuels_during_move_but_checks_fuel_at_departure():
    board = Board(4, 1, [0, 1, 0, 0], {2: Spot(2, 0, 1)}, [0, 1], 10, [4], 3, 5)
    tanker, patrol = Agent(Kind.REFUEL, 0, 0), Agent(Kind.PATROL, 1, 2)
    replay = FixedTankerReplay(board, {1: 2}, [tanker], [[2]], 4)
    end, pickups = replay.patrol(patrol, [2])
    assert (end.pos, end.fuel, pickups) == (2, 8, {2})
    with pytest.raises(InvalidPlan):
        replay.patrol(Agent(Kind.PATROL, 1, 1), [2])


def test_cached_replay_matches_individual_simulations():
    board = Board(4, 2, [0, 1, 0, 2, 0, 1, 0, 0],
                  {p: Spot(p, p % 3, 1) for p in [0, 1, 2, 4, 6, 7]},
                  [0, 4, 7], 6, [12], 3, 5)
    tankers = [Agent(Kind.REFUEL, 0, 0), Agent(Kind.REFUEL, 4, 0)]
    tanker_actions = [[-1, 2, -3, 2], [2, -2, 2]]
    rng = random.Random(17)
    for roads in ({1: 0, 5: 2}, {1: 2, 5: 0}):
        replay = FixedTankerReplay(board, roads, tankers, tanker_actions, 12)
        for _ in range(250):
            patrol = Agent(Kind.PATROL, rng.randrange(8), rng.randrange(7))
            actions = rng.choices(range(-3, 6), k=rng.randrange(8))
            try:
                expected = simulate_day(board, tankers + [patrol], roads, tanker_actions + [actions], 12)
            except InvalidPlan:
                with pytest.raises(InvalidPlan):
                    replay.patrol(patrol, actions)
            else:
                end, pickups = replay.patrol(patrol, actions)
                assert end == expected.agents[-1]
                assert pickups == {p for p, stock in expected.stock.items() if stock == 0}
