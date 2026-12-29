"""Fleet brand cover: native solver exactness, route validity, day-start evaluation and the in-day repair."""
from __future__ import annotations

import json
from pathlib import Path
import random
import subprocess
from types import SimpleNamespace

import pytest

from hexudon.solvers.greedy import plan_day
from hexudon.solvers.hybrid import Decoder, HybridPlan
from hexudon.core.models import Board
from hexudon.core.simulator import simulate_day
from hexudon.cover.team_cover import ensure_native, refine
from hexudon.cover import team_cover

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'benchmarks/comparison-v1/inputs/c57bfe4b-55ef-416f-893f-1ccaf86a8b87.json'

STATE_LIMIT, NODE_LIMIT, MAX_SOLUTIONS = 1_000_000, 5_000_000, 8


# ---------------------------------------------------------------------------------------------------------
# Instances
# ---------------------------------------------------------------------------------------------------------

def make_network(rng, starts, n):
    """Shortest-time closure of a random road network on `starts` start cells followed by `n` points.

    The solver runs on the shortest-time closure of the pickup cells (see its header), so travel times obey
    the triangle inequality and the feasible point sets are downward closed. Raw edge times are 1..9 and
    roughly symmetric. Returns (point x point times, per start the start -> point times).
    """
    m = starts + n
    w = [[0] * m for _ in range(m)]
    for a in range(m):
        for b in range(a + 1, m):
            w[a][b] = rng.randint(1, 9)
            w[b][a] = max(1, min(9, w[a][b] + rng.choice((0, 0, 1, -1))))
    for k in range(m):
        for a in range(m):
            for b in range(m):
                if w[a][k] + w[k][b] < w[a][b]:
                    w[a][b] = w[a][k] + w[k][b]
    times = [[w[starts + i][starts + j] for j in range(n)] for i in range(n)]
    start_times = [[w[s][starts + j] for j in range(n)] for s in range(starts)]
    return times, start_times


def make_brands(rng, n):
    """One point per brand, or one or two brands with two points. Brands are bit indices 0..B-1."""
    if rng.random() < 0.5:
        labels = list(range(n))
    else:
        doubles = rng.choice((1, 2))
        labels = list(range(n - doubles)) + list(range(doubles))
    rng.shuffle(labels)
    return labels


def random_fuels(rng, rows):
    """Independent fuel costs 1..6 (0 on the diagonal of a square matrix)."""
    return [[0 if (len(rows) == len(row) and i == j) else rng.randint(1, 6) for j in range(len(row))]
            for i, row in enumerate(rows)]


def solve_payload(P, n, T, brands, times, fuels, start_times, start_fuels, modes, *, max_drop, levels=1):
    lines = [f'solve {P} {n} {T} {STATE_LIMIT} {NODE_LIMIT} {MAX_SOLUTIONS} {max_drop} {levels}',
             ' '.join(map(str, brands))]
    lines.extend(' '.join(map(str, row)) for row in times)
    lines.extend(' '.join(map(str, row)) for row in fuels)
    for p in range(P):
        lines.append(' '.join(map(str, start_times[p])))
        lines.append(' '.join(map(str, start_fuels[p])))
    lines.append(str(len(modes)))
    lines.extend(' '.join(f'{d} {b} {h}' for d, b, h in mode) for mode in modes)
    return '\n'.join(lines) + '\n'


def run_native(payload):
    out = subprocess.run([str(ensure_native())], input=payload, text=True, capture_output=True, timeout=30)
    assert out.returncode == 0, (out.returncode, out.stderr, payload)
    return out.stdout.splitlines()


def parse_solve(lines, P):
    enumeration = [tuple(map(int, line.split())) for line in lines[:P]]
    count, _nodes, complete = map(int, lines[P].split())
    solutions, cursor = [], P + 1
    for _ in range(count):
        mode, cost, dropped = map(int, lines[cursor].split())
        routes = []
        for k in range(P):
            time, fuel, size, *path = map(int, lines[cursor + 1 + k].split())
            assert size == len(path)
            routes.append((time, fuel, path))
        solutions.append({'mode': mode, 'cost': cost, 'dropped': dropped, 'routes': routes})
        cursor += 1 + P
    assert cursor == len(lines)
    return enumeration, bool(complete), solutions


# ---------------------------------------------------------------------------------------------------------
# Brute force
# ---------------------------------------------------------------------------------------------------------

def feasible_sets(start_time, start_fuel, times, fuels, limit, budget):
    """Point sets (bit masks) one patrol can visit in some order within `limit` time and, when `budget` is
    not None, within `budget` fuel on the same order. Enumerates visiting orders (permutations) depth first;
    an order is cut once a prefix breaks a limit, which no positive extension can repair."""
    n = len(times)
    found = {0}

    def extend(mask, last, t, f):
        found.add(mask)
        for nxt in range(n):
            if mask >> nxt & 1:
                continue
            t2 = t + (start_time[nxt] if last < 0 else times[last][nxt])
            f2 = f + (start_fuel[nxt] if last < 0 else fuels[last][nxt])
            if t2 > limit or (budget is not None and f2 > budget):
                continue
            extend(mask | 1 << nxt, nxt, t2, f2)

    extend(0, -1, 0, 0)
    return found


def fewest_dropped(brands, per_patrol):
    """Fewest brands dropped when each brand goes to at most one patrol through one of its points.

    A fleet is a choice of at most one point per brand together with a split of the chosen points among the
    patrols where every patrol's share is in its feasible family. All such choices are enumerated."""
    n = len(brands)
    count = max(brands) + 1
    full = (1 << n) - 1
    # coverable[k]: point sets that patrols k.. can split among themselves.
    coverable = {0}
    for family in reversed(per_patrol):
        grown = set()
        for union in range(full + 1):
            sub = union
            while True:
                if sub in family and (union & ~sub) in coverable:
                    grown.add(union)
                    break
                if sub == 0:
                    break
                sub = (sub - 1) & union
        coverable = grown
    best = 0
    for union in coverable:
        labels = [brands[i] for i in range(n) if union >> i & 1]
        if len(labels) == len(set(labels)):
            best = max(best, len(labels))
    return count - best


def brute_force(brands, times, fuels, start_times, start_fuels, T, mode):
    families = [feasible_sets(start_times[p], start_fuels[p], times, fuels, T - delay,
                              budget if hard else None)
                for p, (delay, budget, hard) in enumerate(mode)]
    return fewest_dropped(brands, families)


# ---------------------------------------------------------------------------------------------------------
# Route checks
# ---------------------------------------------------------------------------------------------------------

def check_solution(solution, P, T, brands, times, fuels, start_times, start_fuels, mode):
    seen = set()
    covered = set()
    cost = 0
    for p, (time, fuel, path) in enumerate(solution['routes']):
        delay, budget, hard = mode[p]
        t = f = 0
        last = -1
        for point in path:
            assert 0 <= point < len(brands)
            assert point not in seen, f'point {point} visited twice'
            seen.add(point)
            covered.add(brands[point])
            t += start_times[p][point] if last < 0 else times[last][point]
            f += start_fuels[p][point] if last < 0 else fuels[last][point]
            last = point
        assert (time, fuel) == (t, f), f'patrol {p}: printed {(time, fuel)}, recomputed {(t, f)}'
        assert t <= T - delay
        if hard:
            assert f <= budget
        cost += f + (10000 + 20 * (f - budget) if not hard and f > budget else 0)
    assert len(set(brands)) - len(covered) == solution['dropped']
    assert solution['cost'] == cost


def random_instance(rng, *, proportional):
    P = rng.randint(2, 3)
    n = rng.randint(5, 8)
    brands = make_brands(rng, n)
    times, start_times = make_network(rng, P, n)
    if proportional:
        # Fuel equal to time: the fastest order of a set is also its leanest, so the solver's two kept
        # orders per set lose nothing and the comparison with the brute force is exact.
        fuels, start_fuels = times, start_times
    else:
        fuels, start_fuels = random_fuels(rng, times), random_fuels(rng, start_times)
    return P, n, brands, times, fuels, start_times, start_fuels


def pick_horizon(rng, P, brands, times, fuels, start_times, start_fuels):
    """A day length with some but not all brands coverable by the unconstrained fleet."""
    count = len(set(brands))
    candidates = list(range(2, 40))
    rng.shuffle(candidates)
    for T in candidates:
        dropped = brute_force(brands, times, fuels, start_times, start_fuels, T, [(0, 0, 0)] * P)
        if 0 < dropped < count:
            return T
    return None


def make_case(seed, *, proportional):
    rng = random.Random(seed)
    while True:
        P, n, brands, times, fuels, start_times, start_fuels = random_instance(rng, proportional=proportional)
        T = pick_horizon(rng, P, brands, times, fuels, start_times, start_fuels)
        if T is not None:
            break
    hard = [(0, rng.randint(T // 3, T), 1) for _ in range(P)]
    soft = [(rng.randint(0, min(3, T)), rng.randint(0, T), 0) for _ in range(P)]
    return P, n, T, brands, times, fuels, start_times, start_fuels, hard, soft


# ---------------------------------------------------------------------------------------------------------
# solve
# ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('seed', range(36))
@pytest.mark.parametrize('kind', ['hard', 'soft'])
def test_solve_fewest_dropped_matches_brute_force(seed, kind):
    P, n, T, brands, times, fuels, start_times, start_fuels, hard, soft = make_case(seed, proportional=True)
    mode = hard if kind == 'hard' else soft
    count = len(set(brands))
    payload = solve_payload(P, n, T, brands, times, fuels, start_times, start_fuels, [mode], max_drop=count)
    enumeration, complete, solutions = parse_solve(run_native(payload), P)
    assert all(row[1] == 1 and row[4] == 1 for row in enumeration), payload  # complete, resource_exact
    assert complete, payload
    assert solutions, payload
    expected = brute_force(brands, times, fuels, start_times, start_fuels, T, mode)
    got = min(s['dropped'] for s in solutions)
    assert got == expected, f'native {got}, brute force {expected}\n{payload}'
    # With levels=1 every reported fleet sits at the fewest drops.
    assert all(s['dropped'] == expected for s in solutions), payload


@pytest.mark.parametrize('seed', range(24))
@pytest.mark.parametrize('proportional', [True, False])
def test_solve_routes_are_valid(seed, proportional):
    P, n, T, brands, times, fuels, start_times, start_fuels, hard, soft = make_case(
        1000 + seed, proportional=proportional)
    count = len(set(brands))
    modes = [hard, soft]
    payload = solve_payload(P, n, T, brands, times, fuels, start_times, start_fuels, modes,
                            max_drop=count, levels=2)
    _, complete, solutions = parse_solve(run_native(payload), P)
    assert complete, payload
    assert solutions, payload
    for solution in solutions:
        assert 0 <= solution['mode'] < len(modes)
        check_solution(solution, P, T, brands, times, fuels, start_times, start_fuels, modes[solution['mode']])


# ---------------------------------------------------------------------------------------------------------
# evaluate
# ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('seed', range(16))
def test_evaluate_matches_brute_force(seed):
    rng = random.Random(2000 + seed)
    P = rng.randint(2, 3)
    n = rng.randint(5, 7)
    brands = make_brands(rng, n)
    S = rng.randint(2, 4)
    times, start_times = make_network(rng, S, n)
    fuels, start_fuels = times, start_times  # proportional fuel keeps the comparison exact
    count = len(set(brands))
    T = rng.randint(8, 24)
    fuel_limit = rng.randint(T // 2, T + 4)
    queries = [[(rng.randrange(S), rng.randint(0, fuel_limit)) for _ in range(P)] for _ in range(6)]
    lines = [f'evaluate {P} {n} {T} {STATE_LIMIT} {NODE_LIMIT} {count} {fuel_limit}',
             ' '.join(map(str, brands))]
    lines.extend(' '.join(map(str, row)) for row in times)
    lines.extend(' '.join(map(str, row)) for row in fuels)
    lines.append(str(S))
    for s in range(S):
        lines.append(' '.join(map(str, start_times[s])))
        lines.append(' '.join(map(str, start_fuels[s])))
    lines.append(str(len(queries)))
    lines.extend(' '.join(f'{start} {fuel}' for start, fuel in query) for query in queries)
    payload = '\n'.join(lines) + '\n'
    output = run_native(payload)
    assert len(output) == len(queries), payload

    def optimum(query, budgets):
        rows_t = [start_times[start] for start, _ in query]
        rows_f = [start_fuels[start] for start, _ in query]
        return brute_force(brands, times, fuels, rows_t, rows_f, T, [(0, b, 1) for b in budgets])

    for q, (query, line) in enumerate(zip(queries, output)):
        plain, helped, exact = map(int, line.split())
        budgets = [fuel for _, fuel in query]
        expected_plain = optimum(query, budgets)
        expected_helped = min([expected_plain] + [
            optimum(query, budgets[:i] + [fuel_limit] + budgets[i + 1:]) for i in range(P)])
        context = f'query {q}: native {(plain, helped)}, brute force {(expected_plain, expected_helped)}\n{payload}'
        assert exact == 1, context
        assert plain == expected_plain, context
        assert helped == expected_helped, context
        assert helped <= plain, context


def test_nonproportional_resources_do_not_certify_infeasibility():
    # The fastest start->A needs six fuel, but start->B->A needs only three. The fleet search drops A
    # before assigning B; completing that compressed search cannot certify that full cover is impossible.
    brands = [0, 1]
    times, fuels = [[0, 2], [2, 0]], [[0, 1], [1, 0]]
    starts, start_fuels = [[3, 4]], [[6, 2]]
    mode = [(0, 3, 1)]
    assert brute_force(brands, times, fuels, starts, start_fuels, 6, mode) == 0
    payload = solve_payload(1, 2, 6, brands, times, fuels, starts, start_fuels, [mode], max_drop=2)
    enumeration, complete, solutions = parse_solve(run_native(payload), 1)
    assert complete and enumeration[0][1] == 1
    assert enumeration[0][4] == 0
    for solution in solutions:
        check_solution(solution, 1, 6, brands, times, fuels, starts, start_fuels, mode)
    evaluation = ('evaluate 1 2 6 1000000 5000000 2 3\n0 1\n0 2\n2 0\n0 1\n1 0\n'
                  '1\n3 4\n6 2\n1\n0 3\n')
    assert int(run_native(evaluation)[0].split()[2]) == 0


def test_solve_rejects_delay_past_the_day():
    payload = solve_payload(1, 1, 2, [0], [[0]], [[0]], [[1]], [[1]], [[(3, 1, 0)]],
                            max_drop=1)
    out = subprocess.run([str(ensure_native())], input=payload, text=True, capture_output=True, timeout=5)
    assert out.returncode == 2


@pytest.mark.parametrize('own_value, wins', [((4, 3, 0), False), ((1, 0, 0), True), (None, False)])
def test_handoff_rechecks_the_candidates_own_traffic(monkeypatch, own_value, wins):
    board = SimpleNamespace(day_steps=[10, 5], fuel_limit=10)
    decoder = SimpleNamespace(patrols=[0], tankers=[], brands=set())

    def plan(traffic):
        return SimpleNamespace(result=SimpleNamespace(
            agents=[SimpleNamespace(pos=7, fuel=5)], brands={0}, servings=1, traffic={4: traffic}))

    incumbent, alternative = plan(1), plan(2)
    calls = []
    monkeypatch.setattr(team_cover, 'next_roads', lambda board, history: history[-1])
    monkeypatch.setattr(team_cover, 'CachedRouter', lambda board, roads: roads)

    def evaluate(board, router, steps, fleets, **kwargs):
        calls.append((router, fleets))
        if router == {4: 1}:
            assert len(fleets) == 2  # equal positions/fuel with different traffic must survive dedup
            return [(3, 2, 0), (1, 0, 0)]
        assert router == {4: 2} and len(fleets) == 1
        return None if own_value is None else [own_value]

    monkeypatch.setattr(team_cover, 'evaluate', evaluate)
    chosen, diagnostic, applied = team_cover.choose_handoff(
        board, [], {}, 10, incumbent, [alternative], decoder, day=0, history=[], next_limit=5,
        keep=2, top_up=0, states=100, nodes=100, verify=2)
    assert chosen is (alternative if wins else incumbent)
    assert applied == wins
    assert len(calls) == 2
    assert diagnostic['road_models'] == 2


@pytest.mark.parametrize('incumbent_full,current_full', [(True, True), (False, True), (True, False)])
def test_handoff_uses_replayed_cover_instead_of_an_unproved_estimate(
        monkeypatch, incumbent_full, current_full):
    from hexudon.solvers import coordinated

    board = SimpleNamespace(day_steps=[10, 5], fuel_limit=10,
                            spots={0: SimpleNamespace(brand=0, stocks=1),
                                   1: SimpleNamespace(brand=1, stocks=1)})
    decoder = SimpleNamespace(patrols=[0], tankers=[], brands=set(), threshold=.25)

    def plan(traffic):
        return SimpleNamespace(result=SimpleNamespace(
            agents=[SimpleNamespace(pos=7, fuel=5)], brands={0, 1}, servings=2, traffic={4: traffic}))

    incumbent, alternative = plan(1), plan(2)
    if not current_full:
        incumbent.result.brands = {0}
    monkeypatch.setattr(team_cover, 'next_roads', lambda board, history: history[-1])
    monkeypatch.setattr(team_cover, 'CachedRouter', lambda board, roads: roads)
    screens = []

    def screen(board, router, steps, fleets, **kwargs):
        screens.append(router)
        return [(3, 2, 0), (1, 0, 0)] if len(fleets) == 2 else [(1, 0, 0)]

    monkeypatch.setattr(team_cover, 'evaluate', screen)
    monkeypatch.setattr(coordinated, 'plan_day',
                        lambda board, cars, roads, steps, **kwargs:
                        SimpleNamespace(actions=[[roads[4]]]))

    def replay(board, cars, roads, actions, steps):
        assert actions == [[roads[4]]]
        full = incumbent_full or roads[4] == 2
        return SimpleNamespace(brands={0, 1} if full else {0}, servings=2 if full else 1)

    monkeypatch.setattr(team_cover, 'simulate_day', replay)
    chosen, diagnostic, applied = team_cover.choose_handoff(
        board, [], {}, 10, incumbent, [alternative], decoder, day=0, history=[], next_limit=5,
        keep=2, top_up=0, states=100, nodes=100, verify=2, rollout=32, seed=42)
    keep_incumbent = incumbent_full and current_full
    assert chosen is (incumbent if keep_incumbent else alternative)
    assert applied
    assert diagnostic['rollout_calls'] == (1 if keep_incumbent else 2)
    assert diagnostic['continuation'] == {'day': 1, 'actions': [[1 if keep_incumbent else 2]]}
    assert bool(screens) != keep_incumbent


# ---------------------------------------------------------------------------------------------------------
# refine on a real board
# ---------------------------------------------------------------------------------------------------------

def check_refined(board, agents, steps, incumbent, decoder):
    best, diagnostic = refine(board, agents, {}, steps, incumbent, decoder, states=400_000, nodes=300_000,
                              solutions=8, tries=8, levels=2, next_steps=0, history=None)
    assert decoder.key(best) >= decoder.key(incumbent)
    replay = simulate_day(board, agents, {}, best.actions, steps)
    assert (replay.brands, replay.servings) == (best.result.brands, best.result.servings)
    return best, diagnostic


def test_refine_never_lowers_the_planning_key():
    if not FIXTURE.exists():
        pytest.skip('benchmark fixture not available')
    board = Board.from_json(json.loads(FIXTURE.read_text()))
    agents = board.initial_agents([1, 0, 0, 0])
    steps = board.day_steps[5]  # a short day
    decoder = Decoder(board, agents, {}, steps, (), 0.25)
    available = {spot.brand for spot in board.spots.values() if spot.stocks > 0}

    incumbent = plan_day(board, agents, {}, steps)
    check_refined(board, agents, steps, incumbent, decoder)

    # An incumbent that only waits misses every brand, so the native search and the replay always run.
    actions = [[] for _ in agents]
    idle = HybridPlan(actions, simulate_day(board, agents, {}, actions, steps), [])
    assert available - idle.result.brands
    best, diagnostic = check_refined(board, agents, steps, idle, decoder)
    assert diagnostic['status'] == 'checked', diagnostic
    assert diagnostic['replayed'] > 0, diagnostic
    assert decoder.key(best) > decoder.key(idle), diagnostic
