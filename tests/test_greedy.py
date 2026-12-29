import random

from hexudon.solvers.greedy import plan_day, select_kinds
from hexudon.core.models import Agent, Board, Kind, Spot, Terrain
from hexudon.core.simulator import next_roads, simulate_day


def test_tanker_coordination_enables_empty_patrol_to_collect():
    b = Board(5, 3, [0] * 15, {8: Spot(8, 2, 1)}, [5, 7, 10], 6, [18], 3, 5)
    agents = [Agent(Kind.REFUEL, 5), Agent(Kind.PATROL, 7, 0), Agent(Kind.PATROL, 10, 0)]
    p = plan_day(b, agents, {}, 18)
    assert p.rendezvous
    assert p.result.servings >= 1
    assert all(a.fuel >= 0 for a in p.result.agents)


def test_variety_before_repeated_brand():
    b = Board(5, 3, [0] * 15,
              {6: Spot(6, 1, 1), 7: Spot(7, 1, 1), 3: Spot(3, 2, 1)}, [5], 20, [20], 3, 5)
    p = plan_day(b, b.initial_agents([0]), {}, 20, collected_brands={1})
    assert p.result.brands == {1, 2}


def test_randomized_multi_day_plans_remain_valid():
    for seed in range(12):
        rng = random.Random(seed)
        cells = [rng.choice([0, 0, 1, 2]) for _ in range(36)]
        starts = [0, 5, 30]
        spots = {p: Spot(p, p % 4, rng.randint(1, 3)) for p in [7, 10, 14, 20, 26, 29]}
        for p in starts + list(spots):
            cells[p] = Terrain.PLAIN
        b = Board(6, 6, cells, spots, starts, rng.randint(4, 14), [23, 17, 25], 3, 5)
        agents = b.initial_agents(select_kinds(b))
        history, brands = [], set()
        for steps in b.day_steps:
            roads = next_roads(b, history)
            p = plan_day(b, agents, roads, steps, collected_brands=brands)
            check = simulate_day(b, agents, roads, p.actions, steps)
            assert check.servings == p.result.servings
            assert check.servings <= sum(s.stocks for s in spots.values())
            assert all(a.fuel >= 0 for a in check.agents)
            history.append(check.traffic)
            brands.update(check.brands)
            agents = check.agents
