"""Research prototype: SWAP* and layered cluster optimization after v2.

Paper-inspired neighborhoods are adapted to open, fuel-constrained fleet routes.
Every proposed fleet is checked by the existing current-day decoder/simulator.
There is no trained model, future-day rollout, or Reference lookup in this module.
"""
from __future__ import annotations

from collections import Counter

from .coordinated import DEFAULT_SEARCH as BASE_SEARCH
from .coordinated import insertion_cost, plan_day as coordinated_day, route_length
from .hybrid import Decoder, HybridPlan, visits_from_actions
from .simulator import simulate_day


DEFAULT_SEARCH = {**BASE_SEARCH, 'polish_rounds': 3, 'swap_star_candidates': 64,
                  'swap_star_insertions': 2, 'cluster_optimization': True,
                  'route_master': True, 'master_columns': 64, 'master_nodes': 2_000_000,
                  'master_work': 120_000_000, 'prefix_points': 32, 'prefix_variants': 2, 'solo_columns': 12,
                  'patrol_dp_rounds': 0, 'patrol_dp_targets': 14, 'patrol_dp_variants': 2,
                  'patrol_dp_keep': 4, 'patrol_dp_work': 20_000_000,
                  'fragment_windows': 0, 'fragment_steps': 80, 'base_restarts': 0,
                  'patrol_beam_rounds': 0, 'patrol_beam_width': 512, 'patrol_beam_keep': 8,
                  'patrol_beam_work': 5_000_000, 'terminal_access': False, 'master_backbones': 1}


def cluster_optimize_row(decoder, row, agent):
    """Exact shortest open path through permitted layers, not a fleet optimum.

    Brands occurring once in this row may choose another location. Repeated
    brands keep their original points, so distinct layers cannot choose the same
    point. Fuel, incidental rewards and shared stocks are checked after decoding.
    """
    if not row:
        return tuple(row)
    spots = decoder.board.spots
    counts = Counter(spots[p].brand for p in row)
    start = decoder.agents[agent].pos
    groups = {}
    for pos, spot in sorted(spots.items()):
        if spot.stocks > 0 and pos != start:
            groups.setdefault(spot.brand, []).append(pos)
    frontier = {start: (0, 0, ())}
    for original in row:
        brand = spots[original].brand
        layer = groups.get(brand, [original]) if counts[brand] == 1 else [original]
        updated = {}
        for target in layer:
            candidates = []
            for previous, (time, fuel, path) in frontier.items():
                route = decoder.router.route(previous, target)
                if route is not None:
                    candidates.append((time + route.time, fuel + route.fuel, path + (target,)))
            if candidates:
                updated[target] = min(candidates)
        if not updated:
            return tuple(row)
        frontier = updated
    return min(frontier.values())[2]


def cluster_candidates(decoder, goals):
    optimized = list(goals)
    candidates = []
    for i in decoder.patrols:
        optimized[i] = cluster_optimize_row(decoder, goals[i], i)
        if optimized[i] != goals[i]:
            individual = list(goals)
            individual[i] = optimized[i]
            candidates.append(tuple(individual))
    combined = tuple(optimized)
    if combined != goals:
        candidates.append(combined)
    return list(dict.fromkeys(candidates))


def swap_star_candidates(decoder, goals, limit, insertions=2):
    """Remove one goal from each route, reinsert each into its best NEW slots.

    We enumerate insertion slots explicitly rather than claiming the full HGS
    complexity theorem for this decoder with synchronization and shared stocks.
    Only a bounded subset is sent to the exact current-day validator.
    """
    if limit == 0 or insertions == 0:
        return []
    lengths = {i: route_length(decoder, goals[i], i) for i in decoder.patrols}
    by_pair = []
    for offset, i in enumerate(decoder.patrols):
        for j in decoder.patrols[offset + 1:]:
            candidates = {}
            for a, u in enumerate(goals[i]):
                for b, v in enumerate(goals[j]):
                    if u == v:
                        continue
                    left, right = goals[i][:a] + goals[i][a + 1:], goals[j][:b] + goals[j][b + 1:]
                    if v in left or u in right:
                        continue
                    rows = list(goals)
                    rows[i], rows[j] = left, right
                    left_length, right_length = route_length(decoder, left, i), route_length(decoder, right, j)
                    options_left, options_right = [], []
                    for index in range(len(left) + 1):
                        delta = insertion_cost(decoder, rows, i, index, v)
                        if delta is not None and left_length + delta <= decoder.steps:
                            options_left.append((delta, index))
                    for index in range(len(right) + 1):
                        delta = insertion_cost(decoder, rows, j, index, u)
                        if delta is not None and right_length + delta <= decoder.steps:
                            options_right.append((delta, index))
                    for delta_left, x in sorted(options_left)[:insertions]:
                        for delta_right, y in sorted(options_right)[:insertions]:
                            time_left, time_right = left_length + delta_left, right_length + delta_right
                            delta = time_left + time_right - lengths[i] - lengths[j]
                            balance = max(time_left, time_right) - max(lengths[i], lengths[j])
                            if delta >= 0 and balance >= 0:
                                continue
                            changed = list(goals)
                            changed[i] = left[:x] + (v,) + left[x:]
                            changed[j] = right[:y] + (u,) + right[y:]
                            signature = tuple(changed)
                            if signature != goals:
                                candidates[signature] = (delta, balance)
            by_pair.append(sorted(candidates, key=lambda g: (candidates[g], g)))
    # Preserve alternatives from different pairs instead of filling the entire
    # shortlist with moves affecting only the easiest pair.
    result = []
    for index in range(max(map(len, by_pair), default=0)):
        for group in by_pair:
            if index < len(group) and group[index] not in result:
                result.append(group[index])
                if len(result) >= limit:
                    return result
    return result


def plan_day(board, agents, roads, steps, *, collected_brands=None,
             refuel_threshold=.25, seed=0, search=None):
    options = {**DEFAULT_SEARCH, **(search or {})}
    for key in ('polish_rounds', 'swap_star_candidates', 'swap_star_insertions', 'master_columns', 'master_nodes',
                'prefix_points', 'prefix_variants', 'solo_columns', 'master_work',
                'patrol_dp_rounds', 'patrol_dp_targets', 'patrol_dp_variants', 'patrol_dp_keep', 'patrol_dp_work',
                'fragment_windows', 'fragment_steps', 'base_restarts',
                'patrol_beam_rounds', 'patrol_beam_width', 'patrol_beam_keep', 'patrol_beam_work', 'master_backbones'):
        if type(options[key]) is not int or options[key] < 0:
            raise ValueError('Research work budgets must be non-negative integers')
    if type(options['cluster_optimization']) is not bool:
        raise ValueError('cluster_optimization must be a boolean')
    if type(options['terminal_access']) is not bool:
        raise ValueError('terminal_access must be a boolean')
    plans = []
    base = coordinated_day(board, agents, roads, steps, collected_brands=collected_brands,
                           refuel_threshold=refuel_threshold, seed=seed,
                           search={key: options[key] for key in BASE_SEARCH}, candidate_sink=plans)
    restart_scores = []
    for restart in range(options['base_restarts']):
        alternative = coordinated_day(
            board, agents, roads, steps, collected_brands=collected_brands,
            refuel_threshold=refuel_threshold, seed=seed ^ ((restart+1)*0x9E3779B97F4A7C15),
            search={key: options[key] for key in BASE_SEARCH}, candidate_sink=plans)
        ranking = lambda p: (len(set(collected_brands or ()) | p.result.brands),
                             len(p.result.brands), p.result.servings,
                             sum(a.fuel for a in p.result.agents if a.kind == 0))
        restart_scores.append(list(ranking(alternative)[:3]))
        if ranking(alternative) > ranking(base):
            base = alternative
    decoder_type = Decoder
    if options['terminal_access']:
        from .terminal_access import AccessDecoder
        decoder_type = AccessDecoder
    decoder = decoder_type(board, agents, roads, steps, collected_brands or (), refuel_threshold)
    best, history = max([base, *plans], key=decoder.key), []
    initial_goals = visits_from_actions(board, agents, best.actions)
    missing = {s.brand for s in board.spots.values()} - best.result.brands
    ordered_points = sorted(board.spots, key=lambda p: (board.spots[p].brand not in missing, p))[:options['prefix_points']]
    for i in decoder.patrols:
        for pos in ordered_points:
            direct = decoder.router.route(agents[i].pos, pos)
            if direct is None or direct.time > steps:
                continue
            tails = [initial_goals[i], ()][:options['prefix_variants']]
            for tail in tails:
                rows = list(initial_goals)
                rows[i] = (pos,) + tuple(p for p in tail if p != pos)
                candidate = decoder.decode(tuple(rows), fill=True)
                plans.append(candidate.plan)
                if decoder.key(candidate.plan) > decoder.key(best):
                    best = candidate.plan
                    history.append({'origin': 'prefix_route_generation', 'score': list(decoder.key(best)[:3])})
    for iteration in range(options['polish_rounds']):
        before = decoder.key(best)
        goals = visits_from_actions(board, agents, best.actions)
        proposals = []
        if options['cluster_optimization']:
            proposals.extend(('cluster_dp', g) for g in cluster_candidates(decoder, goals))
        proposals.extend(('swap_star', g) for g in swap_star_candidates(
            decoder, goals, options['swap_star_candidates'], options['swap_star_insertions']))
        for origin, proposal in proposals:
            candidate = decoder.decode(proposal, fill=True)
            plans.append(candidate.plan)
            if decoder.key(candidate.plan) > decoder.key(best):
                best = candidate.plan
                history.append({'round': iteration, 'origin': origin, 'score': list(decoder.key(best)[:3])})
        if decoder.key(best) == before:
            break
    master_diagnostics = {'status': 'disabled'}
    if options['route_master'] and options['master_columns'] and options['master_nodes'] and options['master_work']:
        if options['solo_columns']:
            from .column_generation import generate_columns
            plans.extend(generate_columns(board, agents, roads, steps, best, decoder.router,
                                          seed, options['solo_columns']))
        from .route_master import recombine
        # Keep each tanker schedule internally consistent. Alternative tanker
        # backbones are evaluated separately, never mixed without validation.
        tankers = decoder.tankers
        backbones, signatures = [best], {tuple(tuple(best.actions[j]) for j in tankers)}
        for plan in sorted([p for p in plans if hasattr(p, 'result')], key=decoder.key, reverse=True):
            signature = tuple(tuple(plan.actions[j]) for j in tankers)
            if signature not in signatures:
                signatures.add(signature)
                backbones.append(plan)
            if len(backbones) >= options['master_backbones']:
                break
        backbones = backbones[:options['master_backbones']]
        trials = []
        for backbone in backbones:
            combined, diagnostic = recombine(board, agents, roads, steps, backbone, plans,
                                             set(collected_brands or ()),
                                             max_columns=options['master_columns'], node_limit=options['master_nodes'],
                                             work_limit=options['master_work'])
            trials.append(diagnostic)
            if not master_diagnostics.get('binary'):
                master_diagnostics = diagnostic
            if combined is not None:
                actions, result, meetings = combined
                candidate = HybridPlan(actions, result, meetings)
                if decoder.key(candidate) > decoder.key(best):
                    best = candidate
                    master_diagnostics = diagnostic
                    history.append({'origin': 'route_master', 'score': list(decoder.key(best)[:3])})
        master_diagnostics = {**master_diagnostics, 'backbone_trials': trials}
    dp_diagnostics = {'status': 'disabled'}
    if options['patrol_dp_rounds']:
        from .patrol_dp import refine
        before = decoder.key(best)
        best, _, dp_diagnostics = refine(board, agents, roads, steps, best, decoder,
                                        rounds=options['patrol_dp_rounds'], targets=options['patrol_dp_targets'],
                                        variants=options['patrol_dp_variants'], keep=options['patrol_dp_keep'],
                                        work_limit=options['patrol_dp_work'])
        if decoder.key(best) > before:
            history.append({'origin': 'patrol_dp', 'score': list(decoder.key(best)[:3])})
    fragment_diagnostics = {'status': 'disabled'}
    if options['fragment_windows']:
        from .patrol_dp import refine_fragments
        before = decoder.key(best)
        best, _, fragment_diagnostics = refine_fragments(
            board, agents, roads, steps, best, decoder, windows=options['fragment_windows'],
            window_steps=options['fragment_steps'], targets=options['patrol_dp_targets'],
            keep=options['patrol_dp_keep'], work_limit=options['patrol_dp_work'])
        if decoder.key(best) > before:
            history.append({'origin': 'fragment_dp', 'score': list(decoder.key(best)[:3])})
    beam_diagnostics = {'status': 'disabled'}
    if options['patrol_beam_rounds']:
        from .patrol_beam import refine
        before = decoder.key(best)
        best, _, beam_diagnostics = refine(
            board, agents, roads, steps, best, decoder, rounds=options['patrol_beam_rounds'],
            width=options['patrol_beam_width'], keep=options['patrol_beam_keep'],
            work_limit=options['patrol_beam_work'])
        if decoder.key(best) > before:
            history.append({'origin': 'patrol_beam', 'score': list(decoder.key(best)[:3])})
    result = simulate_day(board, agents, roads, best.actions, steps)
    return HybridPlan(best.actions, result, best.rendezvous, {
        'seed': seed, 'search': options, 'base': base.diagnostics,
        'restart_scores': restart_scores,
        'base_score': list(decoder.key(base)[:3]), 'selected_score': list(decoder.key(best)[:3]),
        'improvements': history, 'post_decodes': decoder.evaluations,
        'route_master': master_diagnostics,
        'patrol_dp': dp_diagnostics,
        'fragment_dp': fragment_diagnostics,
        'patrol_beam': beam_diagnostics,
        'fixed_work_budget': True, 'future_day_rollouts': 0, 'learned_model': False,
        'status': 'research prototype; not promoted to production'})
