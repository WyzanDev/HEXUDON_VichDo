"""Independent checks for Pareto feasibility and terminal-aware route selection."""
from itertools import product
import heapq
import json
from pathlib import Path
import random

from hexudon.core.models import Agent, Board, Kind, Spot
from hexudon.core.routing import ParetoRouter, Router
from hexudon.cover.route_master import select_routes, recombine
from hexudon.cover.terminal_access import AccessDecoder
from hexudon.solvers.hybrid import Plan
from hexudon.solvers.research_v3 import plan_day
from hexudon.core.simulator import simulate_day
from hexudon.patrol.patrol_beam import solve_pool
from hexudon.cover.terminal_polish import reposition
from hexudon.solvers.lookahead import choose
from hexudon.patrol.patrol_local import refine as local_refine


def resource_expanded_shortest(board, roads, source, target, capacity, horizon):
    queue, best = [(0, source, 0)], {(source, 0): 0}
    while queue:
        time, cell, fuel = heapq.heappop(queue)
        if time != best[cell, fuel]:
            continue
        if cell == target:
            return time
        dt, df = board.costs(cell, roads)
        if fuel+df > capacity or time+dt > horizon:
            continue
        for _, nxt in board.neighbors(cell):
            key = nxt, fuel+df
            if time+dt < best.get(key, 10**9):
                best[key] = time+dt
                heapq.heappush(queue, (time+dt, nxt, fuel+df))
    return None


def test_pareto_feasibility_matches_resource_expanded_dijkstra():
    for seed in range(3):
        rng = random.Random(seed)
        cells = [rng.randrange(3) for _ in range(20)]
        board = Board(5, 4, cells, {}, [], 16, [30], 3, 5)
        roads = {p: rng.randrange(3) for p, t in enumerate(cells) if t == 1}
        router = ParetoRouter(board, roads)
        for source in (0, 8, 19):
            for target, capacity in product((2, 11, 18), (3, 7, 12, 16)):
                expected = resource_expanded_shortest(board, roads, source, target, capacity, 30)
                route = router.feasible(source, target, 30, capacity)
                assert (None if route is None else route.time) == expected
                if route:
                    result = simulate_day(board, [Agent(Kind.PATROL, source, capacity)], roads,
                                          [list(route.directions)], route.time)
                    assert result.agents[0].pos == target
                    assert result.agents[0].fuel == capacity-route.fuel


def test_real_q08_intermediate_path_is_recovered():
    root = Path(__file__).resolve().parents[1]
    board = Board.from_json(json.loads((root/'benchmarks/comparison-v1/inputs/777d23b7-18c9-498d-a2b0-fb5e6bcfd0d6.json').read_text()))
    assert Router(board, {}).feasible(1, 139, 37, 40) is None
    route = ParetoRouter(board, {}).feasible(1, 139, 37, 40)
    assert (route.time, route.fuel) == (37, 40)


def test_beam_can_choose_intermediate_resource_edge():
    empty = [(0, 0, 0)]
    edges = [[empty, [(2, 4, 1), (4, 2, 1), (3, 3, 1)]], [empty, empty]]
    routes, _ = solve_pool([1], [0], edges, 3, 3)
    assert routes[0]['score'][:3] == [1, 1, 1]
    assert routes[0]['path'] == [(0, 2)]


def test_terminal_master_matches_exhaustive_combinations():
    for seed in range(5):
        rng = random.Random(seed)
        stocks, brands, old = [1, 2, 1, 2], [0, 0, 1, 2], [False, True, False]
        pools = [[dict(points=sorted(rng.sample(range(4), rng.randrange(5))),
                       fuel=rng.randrange(20), local=rng.randrange(30),
                       access=[rng.randrange(20) for _ in range(3)]) for _ in range(5)] for _ in range(3)]
        expected = None
        for combination in product(*pools):
            counts = [sum(p in route['points'] for route in combination) for p in range(4)]
            seen = {brands[p] for p in range(4) if counts[p]}
            cost = sum(route['local'] for route in combination)
            cost += 2*sum(min(route['access'][b] for route in combination) for b in range(3))
            key = [len(seen | {1}), len(seen), sum(min(s, c) for s, c in zip(stocks, counts)),
                   -cost, sum(route['fuel'] for route in combination)]
            expected = key if expected is None else max(expected, key)
        actual = select_routes(stocks, brands, pools, old, terminal=True)
        assert actual['score'] == expected
        assert actual['optimal_within_retained_pool']


def test_terminal_wrapper_uses_full_team_minimum_brand_access():
    board = Board(5, 2, [0]*10, {1: Spot(1, 0, 1), 8: Spot(8, 1, 2)}, [0, 2, 4], 20, [10], 3, 5)
    agents = board.initial_agents([1, 0, 0])
    decoder = AccessDecoder(board, agents, {}, 10, set(), .25)
    initial = decoder.decode(((), (), ()), fill=True).plan
    combined, metadata = recombine(board, agents, {}, 10, initial, [initial], set(), terminal_decoder=decoder)
    checked = Plan(combined[0], combined[1], combined[2])
    assert metadata['score'] == list(decoder.key(checked))


def test_idle_suffix_can_collect_more_without_removing_completed_prefix():
    board = Board(6, 1, [0]*6, {1: Spot(1, 0, 1), 3: Spot(3, 1, 1)}, [5, 0], 8, [10], 3, 5)
    agents = board.initial_agents([1, 0])
    actions = [[-10], [2, -8]]
    initial = Plan(actions, simulate_day(board, agents, {}, actions, 10), [])
    decoder = AccessDecoder(board, agents, {}, 10, set(), .25)
    result, info = reposition(board, agents, {}, 10, initial, decoder)
    assert result.result.servings == 2 > initial.result.servings
    assert result.actions[1][0] == 2
    assert result.result == simulate_day(board, agents, {}, result.actions, 10)
    assert info['improvements'] > 0 and info['future_day_rollouts'] == 0


def test_one_day_rollout_uses_generated_states_and_known_next_day_steps():
    board = Board(6, 1, [0]*6, {0: Spot(0, 0, 2), 1: Spot(1, 0, 2), 4: Spot(4, 1, 2)},
                  [0], 20, [6, 2], 3, 5)
    agents = board.initial_agents([0])
    left_actions, right_actions = [[2, -4]], [[2, 2, 2]]
    left = Plan(left_actions, simulate_day(board, agents, {}, left_actions, 6), [])
    right = Plan(right_actions, simulate_day(board, agents, {}, right_actions, 6), [])
    assert left.result.servings == right.result.servings == 2
    decoder = AccessDecoder(board, agents, {}, 6, set(), .25)
    selected, info = choose(board, agents, {}, 6, left, [right], decoder,
                            day=0, history=[], seed=4, keep=2)
    assert selected.actions == right.actions
    assert info['calls'] == 2
    assert info['evaluations'][1]['window_score'][0] == 2
    unchanged, final_info = choose(board, agents, {}, 2, right, [], decoder,
                                  day=1, history=[], seed=4)
    assert unchanged is right and final_info['calls'] == 0


def test_patrol_ruin_repair_preserves_valid_fleet_and_uses_spare_route_budget():
    board = Board(6, 1, [0]*6, {1: Spot(1, 0, 2), 3: Spot(3, 1, 2)}, [5, 0], 20, [10], 3, 5)
    agents = board.initial_agents([1, 0])
    actions = [[-10], [2, -8]]
    initial = Plan(actions, simulate_day(board, agents, {}, actions, 10), [])
    decoder = AccessDecoder(board, agents, {}, 10, set(), .25)
    first, metadata = local_refine(board, agents, {}, 10, initial, decoder, iterations=3, seed=4)
    second, other = local_refine(board, agents, {}, 10, initial, decoder, iterations=3, seed=4)
    assert first.actions == second.actions and metadata == other
    assert first.result.servings == 2
    assert first.result == simulate_day(board, agents, {}, first.actions, 10)
    assert first.actions[0] == initial.actions[0]


def test_combined_research_is_valid_and_deterministic():
    board = Board(6, 3, [0]*18, {p: Spot(p, p % 3, 2) for p in [1, 4, 6, 9, 12, 16]},
                  [0, 5, 17], 8, [32], 3, 5)
    agents = board.initial_agents([1, 0, 0])
    options = dict(coverage_seeds=2, alns_iterations=4, coverage_beam_width=8,
                   coverage_beam_branches=4, local_candidates=4, rescue_candidates=4,
                   exchange_candidates=4, exchange_rounds=1, polish_rounds=1,
                   swap_star_candidates=4, prefix_points=4, solo_columns=2,
                   terminal_access=True, master_terminal=True, post_beam_master=1,
                   patrol_beam_rounds=1, patrol_beam_width=32, pareto_routes=True, refuel_points=2)
    first = plan_day(board, agents, {}, 32, search=options, seed=8)
    second = plan_day(board, agents, {}, 32, search=options, seed=8)
    assert first.actions == second.actions
    assert first.diagnostics == second.diagnostics
    assert first.result == simulate_day(board, agents, {}, first.actions, 32)
    assert first.diagnostics['post_beam_master']
