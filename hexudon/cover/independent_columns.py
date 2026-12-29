"""Independent daily patrol columns, followed by tanker scheduling and fleet replay.

The relaxed native resource limit and traffic estimates select proposals only;
no estimate in this module is a certified score or feasibility bound.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import random
import subprocess

from hexudon.solvers.hybrid import HybridPlan
from hexudon.core.models import Kind, Terrain
from hexudon.native.native_metric import NativeMetric
from hexudon.patrol.patrol_ils import ensure_native
from hexudon.cover.route_master import observed_rendezvous
from hexudon.core.simulator import InvalidPlan, simulate_day
from hexudon.tanker.tanker_timeline import TankerScheduler, movement_timeline

POOL_LIMIT = 24


@dataclass
class Column:
    commands: list[int]
    portions: int
    brands: frozenset[int]
    traffic: Counter
    end_pos: int
    fuel: int


def _column(board, roads, agent, commands, steps):
    cells, spent, _ = movement_timeline(board, roads, agent, commands, steps)
    visits = {p for p in cells[1:] if p in board.spots and board.spots[p].stocks > 0}
    return Column(list(commands), len(visits), frozenset(board.spots[p].brand for p in visits),
                  Counter(p for p in cells[:-1] if board.cells[p] == Terrain.ROAD),
                  cells[-1], spent[-1])


def _pool(columns, incumbent, access):
    unique = {tuple(c.commands): c for c in columns}
    unique[tuple(incumbent.commands)] = incumbent
    ranked = sorted(unique.values(), key=lambda c: (-c.portions, access(c.end_pos), c.fuel))
    kept = ranked[:POOL_LIMIT]
    if incumbent not in kept:
        kept[-1] = incumbent
    return kept


def _road_penalty(traffic, old, busy, jammed):
    return sum((old[p] + count >= busy) + 3 * (old[p] + count >= jammed)
               for p, count in traffic.items() if count)


def _combinations(pools, old, busy, jammed, access, agents, *, seed, attempts):
    """Deterministic seeded coordinate search; return unique fleets and work count."""
    rng = random.Random(seed)
    fleets, seen, nodes = [], set(), 0
    for attempt in range(attempts):
        weight = attempt % 4
        chosen = [rng.choice(pool[:6]) if attempt else pool[0] for pool in pools]
        order = list(range(len(pools)))
        if attempt:
            rng.shuffle(order)
        for _ in range(2):
            for j in order:
                others = chosen[:j] + chosen[j + 1:]
                traffic = sum((c.traffic for c in others), Counter())
                covered = frozenset().union(*(c.brands for c in others))

                def score(col):
                    burden = _road_penalty(traffic + col.traffic, old, busy, jammed)
                    debt = max(0, col.fuel - agents[j].fuel)
                    return (len(covered | col.brands),
                            48 * col.portions - weight * burden
                            - (attempt % 3) * access(col.end_pos) - debt // 20,
                            col.portions)

                chosen[j] = max(pools[j], key=score)
                nodes += len(pools[j])
        signature = tuple(tuple(col.commands) for col in chosen)
        if signature not in seen:
            seen.add(signature)
            fleets.append(chosen)
    return fleets, nodes


def refine(board, agents, roads, steps, incumbent, decoder, *, seed, history,
           next_steps, iterations=90, combinations=8, toll=3, brand_priority='portions', fuel_profiles=False):
    """Return a nondecreasing actual daily plan and separately safe slack proposals."""
    for name, value in (('iterations', iterations), ('combinations', combinations), ('toll', toll)):
        if type(value) is not int or value < 0:
            raise ValueError(f'{name} must be a nonnegative integer')
    if type(fuel_profiles) is not bool:
        raise ValueError('fuel_profiles must be a boolean')
    if brand_priority not in ('portions', 'coverage'):
        raise ValueError("brand_priority must be 'portions' or 'coverage'")
    diag = {'status': 'unsupported fleet or map', 'nodes': 0, 'calls': 0,
            'native_calls': 0, 'scheduler_calls': 0, 'timeouts': 0,
            'raw_count': 0, 'accepted': 0, 'rejected_replay': 0,
            'highest_actual_score': list(decoder.key(incumbent)),
            'estimator': 'proposal ranking only; not a certified bound',
            'requested_combinations': combinations, 'pool_limit': POOL_LIMIT,
            'nodes_kind': 'coordinate column evaluations',
            'native_brand_priority': ('all stocked brands treated as covered (legacy)'
                                      if brand_priority == 'portions' else
                                      'prior collected plus other patrols; outside other patrols')}
    if not iterations or not combinations:
        diag['status'] = 'disabled'
        return incumbent, [], diag
    patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
    tankers = [i for i, a in enumerate(agents) if a.kind == Kind.REFUEL]
    points = sorted(p for p, spot in board.spots.items() if spot.stocks > 0)
    if (len(tankers) != 1 or not 1 <= len(patrols) <= 6 or
            len(patrols) + 1 != len(agents) or not 1 <= len(points) <= 63 or
            any(board.spots[p].stocks < len(patrols) for p in points)):
        return incumbent, [], diag
    index = {p: j for j, p in enumerate(points)}
    brands = {b: j for j, b in enumerate(sorted({board.spots[p].brand for p in points}))}

    def mask(cells):
        return sum(1 << index[p] for p in set(cells) if p in index)

    brand_row = ' '.join(str(1 << brands[board.spots[p].brand]) for p in points)
    covered = (1 << len(brands)) - 1
    # Observed counters include all teams, matching simulator.next_roads.
    players = board.players
    if players < 1:
        raise ValueError('players must be positive')
    old = Counter(history[-1]) if history else Counter()
    busy, jammed = board.busy_threshold * players, board.jammed_threshold * players
    road_cells = [p for p, terrain in enumerate(board.cells) if terrain == Terrain.ROAD]
    penalties = {p: 1 + int(old[p] >= (board.busy_threshold - 2) * players)
                 + int(old[p] >= (board.jammed_threshold - 2) * players) for p in road_cells}
    trace = simulate_day(board, agents, roads, incumbent.actions, steps, capture=True)
    orders = {i: list(dict.fromkeys(frame['agents'][i]['cell'] for frame in trace.frames
                                  if frame['agents'][i]['cell'] in index)) for i in patrols}
    incumbent_columns = [_column(board, roads, agents[i], incumbent.actions[i], steps) for i in patrols]
    pools = [[col] for col in incumbent_columns]
    base_metric = None
    binary = ensure_native()
    for profile, scale in enumerate((0, toll)):
        metric = NativeMetric(board, roads, {p: scale * amount for p, amount in penalties.items()})
        if base_metric is None:
            base_metric = metric
        matrices = {}

        def row(source):
            if source not in matrices:
                routes = [metric.route(source, p) for p in points]
                encoded = ' '.join(f'{r.time} {r.fuel} {mask(r.cells)}' if r else
                                   f'{steps + 1} 0 0' for r in routes)
                matrices[source] = routes, encoded
            return matrices[source]

        edges = [row(p)[1] for p in points]
        for j, i in enumerate(patrols):
            source = agents[i].pos
            warm = [index[p] for p in orders[i] if p != source]
            prior, outside = covered, covered
            if brand_priority == 'coverage':
                other_brands = frozenset().union(*(col.brands for k, col in
                                                  enumerate(incumbent_columns) if k != j))
                prior = sum(1 << brands[b] for b in set(decoder.brands) | other_brands if b in brands)
                outside = sum(1 << brands[b] for b in other_brands if b in brands)
            fuel_cap = 2 * steps
            if fuel_profiles and profile == 1:
                effective_fuel = (board.fuel_limit if any(agents[k].pos == source for k in tankers)
                                  else agents[i].fuel)
                if effective_fuel >= steps // 2:
                    fuel_cap = effective_fuel
            header = [len(points), steps, fuel_cap, iterations, 18, 1, mask([source]),
                      (1 << len(points)) - 1, prior, outside,
                      (seed + i + 1009 * profile) & ((1 << 64) - 1), len(warm)]
            payload = '\n'.join([' '.join(map(str, header)), brand_row, *edges,
                                 row(source)[1], ' '.join(map(str, warm))]) + '\n'
            diag['native_calls'] += 1
            diag['calls'] += 1
            try:
                output = subprocess.run([str(binary)], input=payload, text=True,
                                        capture_output=True, check=True, timeout=5).stdout
            except (subprocess.TimeoutExpired, TimeoutError):
                diag['timeouts'] += 1
                continue
            for line in output.splitlines():
                count, *path = map(int, line.split())
                if count != len(path) or any(not 0 <= target < len(points) for target in path):
                    raise RuntimeError('Invalid native independent patrol route')
                diag['raw_count'] += 1
                commands, pos = [], source
                for target in path:
                    route = row(pos)[0][target]
                    if route is None:
                        raise RuntimeError('Native independent route uses unreachable point')
                    commands.extend(route.directions)
                    pos = points[target]
                try:
                    pools[j].append(_column(board, roads, agents[i], commands, steps))
                except InvalidPlan:
                    diag['rejected_replay'] += 1

    access_cache = {}
    food_access = {p: sum(sorted(r.time for q in points if (r := base_metric.route(p, q)))[:5])
                   for p in points}

    def access(pos):
        if pos not in access_cache:
            access_cache[pos] = food_access.get(pos)
            if access_cache[pos] is None:
                access_cache[pos] = min((food_access[p] + 3 * r.time for p in points
                                         if (r := base_metric.route(p, pos))), default=1000)
        return access_cache[pos]

    pools = [_pool(pool, original, access) for pool, original in zip(pools, incumbent_columns)]
    fleets, diag['nodes'] = _combinations(pools, old, busy, jammed, access,
                                         [agents[i] for i in patrols], seed=seed,
                                         attempts=combinations)
    diag['pool_sizes'] = [len(pool) for pool in pools]
    scheduler = TankerScheduler(board, roads, steps, penalties)
    best, proposals = incumbent, []
    target = min(board.fuel_limit, next_steps * 6 // 5)
    for fleet in fleets:
        actions = [[] for _ in agents]
        for i, col in zip(patrols, fleet):
            actions[i] = list(col.commands)
        diag['scheduler_calls'] += 1
        diag['calls'] += 1
        try:
            planned = scheduler.plan(agents, actions, target_fuel=target, validate=False)
            if planned is None:
                continue
            result = simulate_day(board, agents, roads, planned, steps, capture=True)
        except (subprocess.TimeoutExpired, TimeoutError):
            diag['timeouts'] += 1
            continue
        except InvalidPlan:
            diag['rejected_replay'] += 1
            continue
        candidate = HybridPlan(planned, result, observed_rendezvous(result, agents))
        result.frames.clear()
        key = decoder.key(candidate)
        if key > tuple(diag['highest_actual_score']):
            diag['highest_actual_score'] = list(key)
        if not incumbent.result.brands <= result.brands:
            continue
        if result.servings >= incumbent.result.servings - 2:
            proposals.append(candidate)
            diag['accepted'] += 1
        if key > decoder.key(best):
            best = candidate
    diag['status'] = 'checked'
    return best, proposals, diag
