"""Coverage-oriented deterministic portfolio, without learned or future rollouts.

All candidates are checked using the existing one-day simulator. Subsequent
days are never simulated during planning. Source snapshots of v1 are untouched.
"""
from __future__ import annotations

import os
import random
import math

from .greedy import plan_day as greedy_day
from .hybrid import CachedRouter, Decoder, HybridPlan, visits_from_actions, _SHARED
from .simulator import simulate_day


DEFAULT_SEARCH = {'coverage_seeds': 12, 'alns_iterations': 256, 'coverage_beam_width': 96,
                  'coverage_beam_branches': 16, 'destroy_fraction': .2,
                  'local_candidates': 32, 'rescue_candidates': 48,
                  'exchange_candidates': 48, 'exchange_rounds': 3}
DEFAULT_SEARCH.update(alns_acceptance='legacy', alns_temperature=3.0,
                      alns_weight_decay=0.0, alns_adaptive_destroy=False)


def accept_search(candidate, current, best, mode, temperature, rng):
    """Keep lexicographic coverage while exploring serving/access plateaus.

    The returned best is maintained separately by the caller. Legacy preserves
    the existing RNG consumption and policy exactly.
    """
    if candidate >= current:
        return True
    if mode == 'legacy':
        return rng.random() < .08
    if candidate[:2] < current[:2]:
        return False
    if mode == 'record':
        return candidate[:2] == best[:2] and best[2]-candidate[2] <= temperature
    loss = max(0, current[2]-candidate[2])
    if mode == 'threshold':
        return loss <= temperature
    return rng.random() < math.exp(-loss / max(.01, temperature))


def insertion_cost(decoder, rows, i, index, pos):
    router = decoder.router
    before = rows[i][index - 1] if index else decoder.agents[i].pos
    first = router.route(before, pos)
    if first is None:
        return None
    delta = first.time
    if index < len(rows[i]):
        after = rows[i][index]
        second, old = router.route(pos, after), router.route(before, after)
        if second is None or old is None:
            return None
        delta += second.time - old.time
    return delta


def _route_length_legacy(decoder, row, i):
    nodes = [decoder.agents[i].pos, *row]
    routes = [decoder.router.route(a, b) for a, b in zip(nodes, nodes[1:])]
    return sum(r.time for r in routes) if all(routes) else float('inf')


_RL_STATE = {'bytes': 0, 'verified': 0}
_RL_CAP = int(os.environ.get('HEXUDON_X9M_MB', '32')) << 20


def route_length(decoder, row, i):
    """x9m: HEXUDON_X9M_RL=1 (default) memoises the result per (start cell, row) in the router's shared state (the pair cache
    it reads is append-only and shared the same way, so a hit implies every pair was already cached: no route work is skipped
    or double counted); 0 = legacy; verify = compute legacy and compare with the memo. The memo is cleared past 32 MB."""
    mode = os.environ.get('HEXUDON_X9M_RL', '1')
    router = decoder.router
    lengths = router.__dict__.get('_x9m_lengths') if mode != '0' else None
    if lengths is None or type(router) is not CachedRouter:
        return _route_length_legacy(decoder, row, i)
    key = decoder.agents[i].pos, tuple(row)
    found = lengths.get(key)
    if found is not None and mode != 'verify':
        return found
    value = _route_length_legacy(decoder, row, i)
    if found is not None:
        if found != value or type(found) is not type(value):
            import sys; print('X9M VERIFY route_length mismatch', key, found, value, file=sys.stderr, flush=True)
            raise RuntimeError('X9M VERIFY route_length mismatch')
        _RL_STATE['verified'] += 1
        return value
    if _RL_STATE['bytes'] > _RL_CAP:
        for shared in list(_SHARED.values()):
            shared[4].clear()
        lengths.clear()
        _RL_STATE['bytes'] = 0
    lengths[key] = value
    _RL_STATE['bytes'] += 120 + 8 * len(key[1])
    return value


def destroy(goals, decoder, rng, operator, fraction):
    rows = [list(row) for row in goals]
    entries = [(i, j, p) for i in decoder.patrols for j, p in enumerate(rows[i])]
    if not entries:
        return rows, []
    number = max(1, round(len(entries) * fraction))
    if operator == 0:
        chosen = rng.sample(entries, min(number, len(entries)))
    elif operator == 1:
        anchor = rng.choice(entries)[2]

        def proximity(entry):
            route = decoder.router.route(anchor, entry[2])
            return (route.time if route else float('inf')), entry

        chosen = sorted(entries, key=proximity)[:number]
    elif operator == 2:
        car = rng.choice([i for i in decoder.patrols if rows[i]])
        start = rng.randrange(len(rows[car]))
        chosen = [(car, j, rows[car][j]) for j in range(start, min(len(rows[car]), start + number))]
    else:
        brand = decoder.board.spots[rng.choice(entries)[2]].brand
        chosen = [entry for entry in entries if decoder.board.spots[entry[2]].brand == brand]
    removed = [p for i, j, p in chosen]
    for i, j, p in sorted(chosen, reverse=True):
        del rows[i][j]
    return rows, removed


def repair(rows, removed, decoder, rng):
    remaining = list(removed)
    extra = [p for p in sorted(decoder.board.spots) if all(p not in row for row in rows)]
    if extra:
        remaining.extend(rng.sample(extra, min(2, len(extra))))
    if decoder.native_search is not None:
        repaired = decoder.native_search.repair(rows, remaining)
        for original, result in zip(rows, repaired):
            original[:] = result
        return repaired
    while remaining:
        choices = []
        existing = {decoder.board.spots[p].brand for row in rows for p in row}
        counts = {}
        for row in rows:
            for pos in row:
                counts[pos] = counts.get(pos, 0) + 1
        lengths = {i: route_length(decoder, rows[i], i) for i in decoder.patrols}
        for job, pos in enumerate(remaining):
            if counts.get(pos, 0) >= decoder.board.spots[pos].stocks:
                continue
            insertions = []
            for i in decoder.patrols:
                if pos in rows[i]:
                    continue
                for index in range(len(rows[i]) + 1):
                    delta = insertion_cost(decoder, rows, i, index, pos)
                    if delta is not None and lengths[i] + delta <= decoder.steps:
                        insertions.append((delta, i, index))
            if not insertions:
                continue
            insertions.sort()
            best = insertions[0]
            regret = insertions[1][0] - best[0] if len(insertions) > 1 else decoder.steps
            rank = (decoder.board.spots[pos].brand not in existing, regret, -best[0], -pos, -job)
            choices.append((rank, job, best))
        if not choices:
            break
        _, job, (_, i, index) = max(choices, key=lambda x: x[0])
        rows[i].insert(index, remaining.pop(job))
    return tuple(tuple(row) for row in rows)


def coverage_seed(decoder, rng, mode):
    """Build one representative visit per brand by joint regret insertion.

    A route-length bound is a construction filter, not a feasibility certificate;
    the cooperative decoder and simulator check fuel, meetings and actual pickup.
    """
    if _NATIVE_SEED:  # step 3 (pkg-cpp2): C++ port, same rows and rng draws; None -> Python reference below
        from . import native_seed, workclock
        workclock.add('seed')
        found = native_seed.run(decoder, rng, mode)
        if found is not None:
            return found
    return coverage_seed_reference(decoder, rng, mode)


_NATIVE_SEED = os.environ.get('HEXUDON_NATIVE_SEED', '1') != '0'


def coverage_seed_reference(decoder, rng, mode):
    """Python reference of coverage_seed (fallback and equivalence tests)."""
    rows = [[] for _ in decoder.agents]
    groups = {}
    for pos, spot in sorted(decoder.board.spots.items()):
        if spot.stocks > 0:
            groups.setdefault(spot.brand, []).append(pos)
    remaining = set(groups)
    while remaining:
        lengths = {i: route_length(decoder, rows[i], i) for i in decoder.patrols}
        choices = []
        for brand in sorted(remaining):
            insertions = []
            for pos in groups[brand]:
                for i in decoder.patrols:
                    for index in range(len(rows[i]) + 1):
                        delta = insertion_cost(decoder, rows, i, index, pos)
                        if delta is not None and lengths[i] + delta <= decoder.steps:
                            load = lengths[i] / max(1, decoder.steps)
                            penalty = delta * (1 + .3 * load)
                            if mode >= 3:
                                penalty *= rng.uniform(.65, 1.35)
                            insertions.append((penalty, delta, i, index, pos))
            if not insertions:
                continue
            insertions.sort()
            best = insertions[0]
            regret = insertions[1][0] - best[0] if len(insertions) > 1 else decoder.steps
            rarity = 1 / len(groups[brand])
            if mode % 3 == 0:
                rank = (brand not in decoder.brands, rarity, regret, -best[0], -brand)
            elif mode % 3 == 1:
                rank = (brand not in decoder.brands, regret, rarity, -best[0], -brand)
            else:
                rank = (brand not in decoder.brands, -best[0], rarity, regret, -brand)
            choices.append((rank, brand, best))
        if not choices:
            break
        _, brand, (_, _, i, index, pos) = max(choices)
        rows[i].insert(index, pos)
        remaining.remove(brand)
    return tuple(tuple(row) for row in rows)


def relocate_neighborhood(decoder, goals, limit):
    """Prioritize cheap one/two-stop transfers and within-route reversals."""
    if limit == 0:
        return []
    candidates = {}
    lengths = {i: route_length(decoder, goals[i], i) for i in decoder.patrols}
    for i in decoder.patrols:
        for start in range(len(goals[i])):
            for size in (1, 2):
                block = goals[i][start:start + size]
                if len(block) != size:
                    continue
                base = [list(row) for row in goals]
                del base[i][start:start + size]
                for j in decoder.patrols:
                    if j != i and any(pos in base[j] for pos in block):
                        continue
                    for index in range(len(base[j]) + 1):
                        rows = [row[:] for row in base]
                        rows[j][index:index] = block
                        signature = tuple(tuple(row) for row in rows)
                        if signature == goals:
                            continue
                        affected = {i, j}
                        costs = {k: route_length(decoder, rows[k], k) for k in affected}
                        if any(t > decoder.steps for t in costs.values()):
                            continue
                        delta = sum(costs[k] - lengths[k] for k in affected)
                        if delta < 0:
                            candidates[signature] = delta
        for a in range(len(goals[i])):
            for b in range(a + 2, len(goals[i]) + 1):
                row = goals[i][:a] + tuple(reversed(goals[i][a:b])) + goals[i][b:]
                delta = route_length(decoder, row, i) - lengths[i]
                if delta < 0:
                    rows = list(goals)
                    rows[i] = row
                    candidates[tuple(rows)] = delta
    return [signature for signature, _ in sorted(candidates.items(), key=lambda x: (x[1], x[0]))[:limit]]


def rescue_coverage(decoder, decoded, limit):
    """Insert missing brands, allowing redundant goals to be sacrificed."""
    missing = set(s.brand for s in decoder.board.spots.values()) - decoded.plan.result.brands
    if not missing:
        return []
    candidates = {}
    original = decoded.goals
    brand_counts = {}
    for row in original:
        for p in row:
            brand = decoder.board.spots[p].brand
            brand_counts[brand] = brand_counts.get(brand, 0) + 1
    for pos, spot in sorted(decoder.board.spots.items()):
        if spot.brand not in missing or spot.stocks <= 0:
            continue
        for i in decoder.patrols:
            alternatives = [list(original[i])]
            # Free time by removing visits to brands still represented elsewhere.
            for j, p in enumerate(original[i]):
                if brand_counts[decoder.board.spots[p].brand] > 1:
                    alternatives.append(list(original[i][:j] + original[i][j + 1:]))
            for row in alternatives:
                base = [list(g) for g in original]
                base[i] = row
                length = route_length(decoder, row, i)
                for index in range(len(row) + 1):
                    delta = insertion_cost(decoder, base, i, index, pos)
                    if delta is None or length + delta > decoder.steps:
                        continue
                    changed = [g[:] for g in base]
                    changed[i].insert(index, pos)
                    signature = tuple(tuple(g) for g in changed)
                    candidates[signature] = (length + delta, delta, i, pos, index)
    return [g for g, _ in sorted(candidates.items(), key=lambda x: (x[1], x[0]))[:limit]]


def exchange_neighborhood(decoder, goals, limit):
    """Swap route tails or individual visits between two patrols.

    Preserve multiple ranking criteria: total travel reduction and balancing the
    two route lengths. The exact cooperative decoder validates the candidates.
    """
    if limit == 0:
        return []
    lengths = {i: route_length(decoder, goals[i], i) for i in decoder.patrols}
    candidates = {}
    for offset, i in enumerate(decoder.patrols):
        for j in decoder.patrols[offset + 1:]:
            changes = []
            for a in range(len(goals[i]) + 1):
                for b in range(len(goals[j]) + 1):
                    changes.append((goals[i][:a] + goals[j][b:], goals[j][:b] + goals[i][a:]))
            for a in range(len(goals[i])):
                for b in range(len(goals[j])):
                    if goals[i][a] == goals[j][b]:
                        continue
                    x, y = list(goals[i]), list(goals[j])
                    x[a], y[b] = y[b], x[a]
                    changes.append((tuple(x), tuple(y)))
            for x, y in changes:
                if (x, y) == (goals[i], goals[j]) or len(set(x)) != len(x) or len(set(y)) != len(y):
                    continue
                a, b = route_length(decoder, x, i), route_length(decoder, y, j)
                if max(a, b) > decoder.steps:
                    continue
                delta = a + b - lengths[i] - lengths[j]
                balance = max(a, b) - max(lengths[i], lengths[j])
                if delta >= 0 and balance >= 0:
                    continue
                rows = list(goals)
                rows[i], rows[j] = x, y
                candidates[tuple(rows)] = (delta, balance)
    by_total = sorted(candidates, key=lambda g: (candidates[g], g))
    by_balance = sorted(candidates, key=lambda g: (candidates[g][1], candidates[g][0], g))
    result = []
    for a, b in zip(by_total, by_balance):
        for candidate in (a, b):
            if candidate not in result:
                result.append(candidate)
                if len(result) == limit:
                    return result
    return result


def coverage_beam(decoder, width, branches):
    """Joint macro assignment for missing coverage in the CURRENT day only.

    The beam tracks travel time/fuel analytically. A state is discarded when a
    still-missing brand cannot be reached even by its earliest-arriving patrol.
    Incidental pickups are optimistic here; decoding checks actual shared stock.
    """
    if _NATIVE_BEAM:  # step 3 (pkg-cpp2): C++ port, same outputs; None -> Python reference below
        from . import native_beam, workclock
        workclock.add('beam', width * branches)
        found = native_beam.run(decoder, width, branches)
        if found is not None:
            return found
    return coverage_beam_reference(decoder, width, branches)


_NATIVE_BEAM = os.environ.get('HEXUDON_NATIVE_BEAM', '1') != '0'


def coverage_beam_reference(decoder, width, branches):
    """Python reference of coverage_beam (kept for fallback and equivalence tests)."""
    brands = sorted({s.brand for s in decoder.board.spots.values() if s.stocks > 0})
    bits = {b: 1 << i for i, b in enumerate(brands)}
    full = (1 << len(brands)) - 1
    points = [p for p, s in sorted(decoder.board.spots.items()) if s.stocks > 0]
    targets = {brand: [p for p in points if decoder.board.spots[p].brand == brand] for brand in brands}
    patrols = decoder.patrols
    legs = {}

    def leg(source, target, fuel):
        key = source, target, fuel
        if key not in legs:
            route = decoder.router.feasible(source, target, decoder.steps, fuel)
            if route:
                mask = 0
                for p in route.cells:
                    if p in decoder.board.spots and decoder.board.spots[p].stocks > 0:
                        mask |= bits[decoder.board.spots[p].brand]
                legs[key] = route.time, route.fuel, mask
            else:
                legs[key] = None
        return legs[key]

    near = {}  # R3: (cell, brand) -> least route time to a spot of that brand; min over (j, p) splits exactly

    def nearest(pos, brand):
        key = pos, brand
        if key in near:
            return near[key]
        value = near[key] = min((route.time for p in targets[brand]
                                     if (route := decoder.router.route(pos, p)) is not None), default=None)
        return value

    def bound(mask, positions, times):
        worst, total = 0, 0
        for brand in brands:
            if mask & bits[brand]:
                continue
            earliest = min((times[j] + d for j in range(len(patrols))
                            if (d := nearest(positions[j], brand)) is not None),
                           default=decoder.steps + 1)
            if earliest > decoder.steps:
                return None
            worst = max(worst, earliest)
            total += earliest
        return mask.bit_count(), -worst, -total, -sum(times)

    positions = tuple(decoder.agents[i].pos for i in patrols)
    fuels = tuple(decoder.agents[i].fuel for i in patrols)
    mask = 0
    for p in positions:
        if p in decoder.board.spots and decoder.board.spots[p].stocks > 0:
            mask |= bits[decoder.board.spots[p].brand]
    initial = mask, positions, (0,) * len(patrols), fuels, tuple(() for _ in decoder.agents)
    beam, terminal = [initial], []
    for _ in brands:
        children = {}
        for mask, positions, times, fuels, goals in beam:
            if mask == full:
                terminal.append((mask, positions, times, fuels, goals))
                continue
            expansions = []
            for j, i in enumerate(patrols):
                for pos in points:
                    if mask & bits[decoder.board.spots[pos].brand]:
                        continue
                    route = leg(positions[j], pos, fuels[j])
                    if route is None or times[j] + route[0] > decoder.steps:
                        continue
                    ps, ts, fs, gs = list(positions), list(times), list(fuels), list(goals)
                    ps[j], ts[j], fs[j] = pos, times[j] + route[0], fuels[j] - route[1]
                    gs[i] = goals[i] + (pos,)
                    new_mask = mask | route[2]
                    score = bound(new_mask, ps, ts)
                    if score is None:
                        continue
                    state = new_mask, tuple(ps), tuple(ts), tuple(fs), tuple(gs)
                    expansions.append((score, state))
            for score, state in sorted(expansions, reverse=True)[:branches]:
                key = state[:4]
                if key not in children:
                    children[key] = score, state
        if terminal or not children:
            break
        beam = [s for _, s in sorted(children.values(), reverse=True)[:width]]
    candidates = terminal + beam
    candidates.sort(key=lambda s: (s[0].bit_count(), -sum(s[2]), s[4]), reverse=True)
    return list(dict.fromkeys(s[4] for s in candidates))[:8]


def plan_day(board, agents, roads, steps, *, collected_brands=None,
             refuel_threshold=.25, seed=0, search=None, candidate_sink=None, router=None, refuel_points=0,
             native_search=False):
    options = dict(DEFAULT_SEARCH)
    options.update({k: v for k, v in (search or {}).items() if k in options})
    for k in ('coverage_seeds', 'alns_iterations', 'coverage_beam_width',
              'coverage_beam_branches', 'local_candidates', 'rescue_candidates',
              'exchange_candidates', 'exchange_rounds'):
        if type(options[k]) is not int or options[k] < 0:
            raise ValueError('Search counts must be non-negative integers')
    if not 0 < options['destroy_fraction'] <= 1:
        raise ValueError('Invalid destroy_fraction')
    if options['alns_acceptance'] not in ('legacy', 'sa', 'threshold', 'record'):
        raise ValueError('Unknown ALNS acceptance criterion')
    if not 0 <= options['alns_weight_decay'] <= 1 or options['alns_temperature'] < 0:
        raise ValueError('Invalid ALNS adaptation parameters')
    rng = random.Random(seed)
    baseline = greedy_day(board, agents, roads, steps, collected_brands=collected_brands,
                          refuel_threshold=refuel_threshold)
    decoder = Decoder(board, agents, roads, steps, collected_brands or (), refuel_threshold,
                      router=router, refuel_points=refuel_points)
    if native_search:
        from .native_search import NativeSearch
        decoder.native_search = NativeSearch(decoder)
    best = baseline
    if candidate_sink is not None:
        candidate_sink.append(baseline)
    best_goals = visits_from_actions(board, agents, baseline.actions)
    history, archive = [], {}

    def consider(candidate, origin):
        nonlocal best, best_goals
        signature = candidate.goals
        archive[signature] = candidate
        if candidate_sink is not None:
            candidate_sink.append(candidate.plan)
        if decoder.key(candidate.plan) > decoder.key(best):
            best, best_goals = candidate.plan, candidate.goals
            history.append({'origin': origin, 'score': list(decoder.key(best)[:3])})

    consider(decoder.decode(best_goals, fill=True), 'baseline_seed')
    for mode in range(options['coverage_seeds']):
        goals = coverage_seed(decoder, rng, mode)
        consider(decoder.decode(goals, fill=True), 'coverage_seed')

    total_brands = len({s.brand for s in board.spots.values() if s.stocks > 0})
    if len(best.result.brands) < total_brands and options['coverage_beam_width'] and options['coverage_beam_branches']:
        for goals in coverage_beam(decoder, options['coverage_beam_width'], options['coverage_beam_branches']):
            consider(decoder.decode(goals, fill=True), 'coverage_beam')

    weights = [1, 1, 1, 1]
    current = max(archive.values(), key=lambda x: decoder.key(x.plan))
    accepted, stagnant = 0, 0
    for iteration in range(options['alns_iterations']):
        if iteration % 16 == 0:
            pool = sorted(archive.values(), key=lambda x: (decoder.key(x.plan), x.goals), reverse=True)[:6]
            current = pool[(iteration // 16) % len(pool)]
        operator = rng.choices(range(4), weights=weights, k=1)[0]
        fraction = options['destroy_fraction'] if iteration % 4 else min(.5, options['destroy_fraction'] * 2)
        if options['alns_adaptive_destroy']:
            fraction = min(.65, fraction * (1 + min(stagnant, 64)/64))
        rows, removed = destroy(current.goals, decoder, rng, operator, fraction)
        goals = repair(rows, removed, decoder, rng)
        candidate = decoder.decode(goals, fill=True)
        before = decoder.key(best)
        consider(candidate, f'alns_{operator}')
        improved = decoder.key(best) > before
        stagnant = 0 if improved else stagnant+1
        candidate_key, current_key = decoder.key(candidate.plan), decoder.key(current.plan)
        temperature = options['alns_temperature'] * (1-iteration/max(1, options['alns_iterations']))
        accept = accept_search(candidate_key, current_key, decoder.key(best),
                               options['alns_acceptance'], temperature, rng)
        if options['alns_weight_decay']:
            decay = options['alns_weight_decay']
            reward = 8 if improved else 3 if candidate_key > current_key else 1 if accept else .2
            weights[operator] = (1-decay)*weights[operator]+decay*reward
        elif improved:
            weights[operator] += 4
        if accept:
            current = candidate
            accepted += 1
        if iteration % 32 == 31:
            top = decoder.decode(best_goals, fill=True)
            for goals in rescue_coverage(decoder, top, options['rescue_candidates']):
                consider(decoder.decode(goals, fill=True), 'coverage_rescue')

    for _ in range(2):
        before = decoder.key(best)
        for goals in relocate_neighborhood(decoder, best_goals, options['local_candidates']):
            consider(decoder.decode(goals, fill=True), 'local_transfer')
        if decoder.key(best) == before:
            break
    for _ in range(options['exchange_rounds']):
        before = decoder.key(best)
        for goals in exchange_neighborhood(decoder, best_goals, options['exchange_candidates']):
            consider(decoder.decode(goals, fill=True), 'joint_route_exchange')
        if decoder.key(best) == before:
            break
    result = simulate_day(board, agents, roads, best.actions, steps)
    return HybridPlan(best.actions, result, best.rendezvous, {
        'seed': seed, 'search': options, 'evaluated_candidates': decoder.evaluations,
        'improvements': history, 'selected_score': list(decoder.key(best)[:3]),
        'baseline_score': list(decoder.key(baseline)[:3]), 'operator_weights': weights,
        'accepted_alns_moves': accepted,
        'native_search': {'enabled': decoder.native_search is not None,
                          'binary': decoder.native_search.binary if decoder.native_search else None,
                          'repair_calls': decoder.native_search.calls if decoder.native_search else 0},
        'fixed_work_budget': True, 'learned_model': False, 'future_day_rollouts': 0})
