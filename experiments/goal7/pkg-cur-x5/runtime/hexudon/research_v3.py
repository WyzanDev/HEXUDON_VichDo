"""Research prototype: SWAP* and layered cluster optimization after v2.

Paper-inspired neighborhoods are adapted to open, fuel-constrained fleet routes.
Every proposed fleet is checked by the existing current-day decoder/simulator.
Optional bounded rollouts use simulated future states only. There is no trained
model or Reference lookup in this module.
"""
from __future__ import annotations

from collections import Counter

from .coordinated import DEFAULT_SEARCH as BASE_SEARCH
from .coordinated import insertion_cost, plan_day as coordinated_day, route_length
from .hybrid import Decoder, HybridPlan, visits_from_actions
from .simulator import InvalidPlan, simulate_day
from . import workclock as _wc


DEFAULT_SEARCH = {**BASE_SEARCH, 'polish_rounds': 3, 'swap_star_candidates': 64,
                  'swap_star_insertions': 2, 'cluster_optimization': True,
                  'route_master': True, 'master_columns': 64, 'master_nodes': 2_000_000,
                  'master_work': 120_000_000, 'prefix_points': 32, 'prefix_variants': 2, 'solo_columns': 12,
                  'patrol_dp_rounds': 0, 'patrol_dp_targets': 14, 'patrol_dp_variants': 2,
                  'patrol_dp_keep': 4, 'patrol_dp_work': 20_000_000,
                  'fragment_windows': 0, 'fragment_steps': 80, 'base_restarts': 0,
                  'patrol_beam_rounds': 0, 'patrol_beam_width': 512, 'patrol_beam_keep': 8,
                  'patrol_beam_work': 5_000_000, 'terminal_access': False, 'master_backbones': 1,
                  'pareto_routes': False, 'master_terminal': False, 'post_beam_master': 0,
                  'refuel_points': 0, 'beam_pareto_edges': 0, 'beam_all_refuel_prefixes': False,
                  'tail_reposition_rounds': 0, 'lookahead_candidates': 0, 'lookahead_slack': 2,
                  'patrol_local_iterations': 0, 'native_search': False}
DEFAULT_SEARCH.update(patrol_select_orders=0, patrol_select_width=128, patrol_select_keep=4)
DEFAULT_SEARCH.update(beam_forecast=0, beam_quota=False)
DEFAULT_SEARCH.update(lookahead_strength=0, lookahead_horizon=1, lookahead_state_diversity=False)
DEFAULT_SEARCH.update(rendezvous_width=0, rendezvous_keep=8, rendezvous_service_points=12)
DEFAULT_SEARCH.update(alns_legacy_seed=False, beam_portfolio=False)
DEFAULT_SEARCH.update(short_route_steps=0, short_route_work=4_000_000)
DEFAULT_SEARCH.update(handoff_candidates=0, handoff_steps=105, handoff_slack=1, handoff_work=300_000)
DEFAULT_SEARCH.update(joint_tanker_alternatives=0, joint_tanker_max_fuel=96, joint_tanker_width=128)
DEFAULT_SEARCH.update(patrol_ils_iterations=0, patrol_ils_min_steps=106)
DEFAULT_SEARCH.update(patrol_ils_relocate=False)
DEFAULT_SEARCH.update(handoff_reuse=False)
DEFAULT_SEARCH.update(handoff_single_player=False)
DEFAULT_SEARCH.update(route_polish_last_day=False)
DEFAULT_SEARCH.update(route_polish_guard=False, patrol_ils_final_iterations=0)
DEFAULT_SEARCH.update(route_polish_guard_selective=False)
DEFAULT_SEARCH.update(final_restarts=0)
DEFAULT_SEARCH.update(timeline_tanker=False)
DEFAULT_SEARCH.update(exact_route_steps=0, exact_route_nodes=1_500_000, exact_route_slack=1, exact_route_top=3)
DEFAULT_SEARCH.update(exact_route_unguarded=False, coverage_repair_rounds=0)
DEFAULT_SEARCH.update(refuel_boundary_detection=False)
DEFAULT_SEARCH.update(team_cover_steps=0, team_cover_states=400_000, team_cover_nodes=300_000,
                      team_cover_solutions=12, team_cover_tries=24, team_cover_levels=3)
DEFAULT_SEARCH.update(cover_handoff_steps=0, cover_handoff_keep=160, cover_handoff_top_up=6,
                      cover_handoff_verify=0, cover_handoff_rollout=0)
DEFAULT_SEARCH.update(single_source_skips_short_routes=False)
DEFAULT_SEARCH.update(refuel_start_cover_steps=0)
DEFAULT_SEARCH.update(multiplayer_topup=False)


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


def guard_early_polish(board, options, steps):
    if not options.get('route_polish_guard'):
        return False
    fuel_limited = 4 * board.fuel_limit < 3 * max(board.day_steps, default=steps)
    high_coordination = len(board.starts) > 5 or len(board.spots) <= 20
    multiplayer_guard = board.players > 1 and (
        not options.get('route_polish_guard_selective') or high_coordination)
    return fuel_limited or multiplayer_guard


def plan_day(board, agents, roads, steps, *, collected_brands=None,
             refuel_threshold=.25, seed=0, search=None, day=None, traffic_history=None,
             continuation=None, checkpoint=None):
    from time import monotonic as _monotonic
    _plan_started = _monotonic()
    options = {**DEFAULT_SEARCH, **(search or {})}
    for key in ('polish_rounds', 'swap_star_candidates', 'swap_star_insertions', 'master_columns', 'master_nodes',
                'prefix_points', 'prefix_variants', 'solo_columns', 'master_work',
                'patrol_dp_rounds', 'patrol_dp_targets', 'patrol_dp_variants', 'patrol_dp_keep', 'patrol_dp_work',
                'fragment_windows', 'fragment_steps', 'base_restarts',
                'patrol_beam_rounds', 'patrol_beam_width', 'patrol_beam_keep', 'patrol_beam_work', 'master_backbones',
                'post_beam_master', 'refuel_points', 'beam_pareto_edges', 'tail_reposition_rounds',
                'lookahead_candidates', 'lookahead_slack', 'patrol_local_iterations',
                'patrol_select_orders', 'patrol_select_width', 'patrol_select_keep', 'beam_forecast',
                'lookahead_strength', 'lookahead_horizon', 'rendezvous_width',
                'rendezvous_keep', 'rendezvous_service_points', 'short_route_steps', 'short_route_work',
                'handoff_candidates', 'handoff_steps', 'handoff_slack', 'handoff_work',
                'joint_tanker_alternatives', 'joint_tanker_max_fuel', 'joint_tanker_width',
                'patrol_ils_iterations', 'patrol_ils_min_steps', 'patrol_ils_final_iterations',
                'final_restarts', 'exact_route_steps', 'exact_route_nodes', 'exact_route_slack', 'exact_route_top',
                'coverage_repair_rounds', 'team_cover_steps', 'team_cover_states', 'team_cover_nodes',
                'team_cover_solutions', 'team_cover_tries', 'team_cover_levels', 'cover_handoff_steps',
                'cover_handoff_keep', 'cover_handoff_top_up', 'cover_handoff_verify',
                'cover_handoff_rollout', 'refuel_start_cover_steps'):
        if type(options[key]) is not int or options[key] < 0:
            raise ValueError('Research work budgets must be non-negative integers')
    if type(options['cluster_optimization']) is not bool:
        raise ValueError('cluster_optimization must be a boolean')
    if type(options['terminal_access']) is not bool:
        raise ValueError('terminal_access must be a boolean')
    for key in ('pareto_routes', 'master_terminal', 'beam_all_refuel_prefixes', 'native_search', 'beam_quota',
                'lookahead_state_diversity'):
        if type(options[key]) is not bool:
            raise ValueError(key + ' must be a boolean')
    for key in ('alns_legacy_seed', 'beam_portfolio', 'handoff_reuse', 'handoff_single_player',
                'patrol_ils_relocate', 'route_polish_last_day', 'route_polish_guard',
                'route_polish_guard_selective', 'timeline_tanker', 'exact_route_unguarded', 'refuel_boundary_detection',
                'single_source_skips_short_routes', 'multiplayer_topup'):
        if type(options[key]) is not bool:raise ValueError(key+' must be a boolean')
    if options['master_terminal'] and not options['terminal_access']:
        raise ValueError('master_terminal requires terminal_access')
    if options['cover_handoff_rollout'] and (not options['handoff_reuse']
                                             or not options['cover_handoff_verify']):
        raise ValueError('cover_handoff_rollout requires handoff_reuse and cover_handoff_verify')
    def publish(candidate, stage):
        if checkpoint is not None:
            checkpoint(candidate, stage)
            # step 4 (pkg-wb): deterministic cutoff of the outermost planner once the day's hard work limit is passed
            if _wc.ENABLED and _wc.LIMITS.get('hard') is not None and _wc.day_units() > _wc.LIMITS['hard']:
                raise _wc.WorkCut(stage)

    router = None
    if options['pareto_routes']:
        from .routing import ParetoRouter
        router = ParetoRouter(board, roads, horizon=steps)
    plans = []
    base = coordinated_day(board, agents, roads, steps, collected_brands=collected_brands,
                           refuel_threshold=refuel_threshold, seed=seed,
                           search={key: options[key] for key in BASE_SEARCH}, candidate_sink=plans,
                           router=router, refuel_points=options['refuel_points'], native_search=options['native_search'])
    publish(base, 'coordinated')
    # R4 (TC4): the base plan already takes every stocked brand and all stock today, so no later stage can raise
    # today's score; return it at once (stock-one maps). Later stages only reshape the handoff.
    if (steps and len(base.result.brands) == len({s.brand for s in board.spots.values() if s.stocks > 0})
            and base.result.servings == sum(s.stocks for s in board.spots.values())):
        result = simulate_day(board, agents, roads, base.actions, steps)
        return HybridPlan(base.actions, result, base.rendezvous, {
            'seed': seed, 'status': 'day ceiling reached by the base search', 'base_score': list(Decoder(
                board, agents, roads, steps, collected_brands or (), refuel_threshold).key(base)[:3])})
    restart_scores = []
    if options['alns_legacy_seed']:
        legacy = {key: options[key] for key in BASE_SEARCH}
        legacy.update(alns_acceptance='legacy', alns_weight_decay=0.0, alns_adaptive_destroy=False)
        alternative = coordinated_day(board, agents, roads, steps, collected_brands=collected_brands,
            refuel_threshold=refuel_threshold, seed=seed, search=legacy, candidate_sink=plans,
            router=router, refuel_points=options['refuel_points'], native_search=options['native_search'])
        ranking = lambda p: (len(set(collected_brands or ()) | p.result.brands), len(p.result.brands),
                              p.result.servings, sum(a.fuel for a in p.result.agents if a.kind == 0))
        if ranking(alternative)>ranking(base):base=alternative
    for restart in range(options['base_restarts']):
        alternative = coordinated_day(
            board, agents, roads, steps, collected_brands=collected_brands,
            refuel_threshold=refuel_threshold, seed=seed ^ ((restart+1)*0x9E3779B97F4A7C15),
            search={key: options[key] for key in BASE_SEARCH}, candidate_sink=plans,
            router=router, refuel_points=options['refuel_points'], native_search=options['native_search'])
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
    decoder = decoder_type(board, agents, roads, steps, collected_brands or (), refuel_threshold,
                           router=router, refuel_points=options['refuel_points'])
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
    publish(best, 'route_pool')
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
                                             work_limit=options['master_work'],
                                             terminal_decoder=decoder if options['master_terminal'] else None)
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
        publish(best, 'route_master')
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
    legacy_beam_diagnostics = {'status': 'disabled'}
    if options['patrol_beam_rounds']:
        from .patrol_beam import refine
        before = decoder.key(best)
        if options['beam_portfolio']:
            best, legacy_proposals, legacy_beam_diagnostics = refine(
                board, agents, roads, steps, best, decoder, rounds=options['patrol_beam_rounds'],
                width=options['patrol_beam_width'],keep=options['patrol_beam_keep'],
                work_limit=options['patrol_beam_work'],pareto_edges=options['beam_pareto_edges'],
                all_refuel_prefixes=options['beam_all_refuel_prefixes'],
                refuel_boundary_detection=options['refuel_boundary_detection'])
            plans.extend(legacy_proposals)
        best, beam_proposals, beam_diagnostics = refine(
            board, agents, roads, steps, best, decoder, rounds=options['patrol_beam_rounds'],
            width=options['patrol_beam_width'], keep=options['patrol_beam_keep'],
            work_limit=options['patrol_beam_work'], pareto_edges=options['beam_pareto_edges'],
            all_refuel_prefixes=options['beam_all_refuel_prefixes'],
            forecast=options['beam_forecast'], quota=options['beam_quota'],
            refuel_boundary_detection=options['refuel_boundary_detection'])
        if decoder.key(best) > before:
            history.append({'origin': 'patrol_beam', 'score': list(decoder.key(best)[:3])})
        plans.extend(beam_proposals)
        publish(best, 'patrol_beam')
    post_master = []
    for iteration in range(options['post_beam_master']):
        from .route_master import recombine
        before = decoder.key(best)
        combined, diagnostic = recombine(
            board, agents, roads, steps, best, plans, set(collected_brands or ()),
            max_columns=options['master_columns'], node_limit=options['master_nodes'],
            work_limit=options['master_work'],
            terminal_decoder=decoder if options['master_terminal'] else None)
        post_master.append(diagnostic)
        if combined is not None:
            actions, result, meetings = combined
            candidate = HybridPlan(actions, result, meetings)
            if decoder.key(candidate) > decoder.key(best):
                best = candidate
                history.append({'origin': 'post_beam_master', 'score': list(decoder.key(best)[:3])})
        if decoder.key(best) == before or iteration + 1 == options['post_beam_master']:
            break
        from .patrol_beam import refine
        best, proposals, diagnostic = refine(
            board, agents, roads, steps, best, decoder, rounds=1,
            width=options['patrol_beam_width'], keep=options['patrol_beam_keep'],
            work_limit=options['patrol_beam_work'], pareto_edges=options['beam_pareto_edges'],
            all_refuel_prefixes=options['beam_all_refuel_prefixes'],
            forecast=options['beam_forecast'], quota=options['beam_quota'],
            refuel_boundary_detection=options['refuel_boundary_detection'])
        plans.extend(proposals)
        beam_diagnostics.setdefault('calls', []).extend(diagnostic.get('calls', []))
    local_diagnostics = {'status': 'disabled'}
    if options['patrol_local_iterations']:
        from .patrol_local import refine
        plans.append(best)
        best, local_diagnostics = refine(board, agents, roads, steps, best, decoder,
                                         iterations=options['patrol_local_iterations'], seed=seed,
                                         refuel_boundary_detection=options['refuel_boundary_detection'])
        publish(best, 'patrol_local')
    tail_diagnostics = {'status': 'disabled'}
    rendezvous_diagnostics = {'status': 'disabled'}
    if options['rendezvous_width']:
        from .patrol_rendezvous import refine
        best, rendezvous_diagnostics = refine(
            board, agents, roads, steps, best, decoder, width=options['rendezvous_width'],
            keep=options['rendezvous_keep'], service_points=options['rendezvous_service_points'])
    joint_diagnostics = {'status': 'disabled or fuel capacity above threshold'}
    if (options['joint_tanker_alternatives'] and options['joint_tanker_width']
            and board.fuel_limit <= options['joint_tanker_max_fuel']):
        from .joint_tanker import refine
        best, joint_diagnostics = refine(
            board, agents, roads, steps, best, decoder, alternatives=options['joint_tanker_alternatives'],
            width=options['joint_tanker_width'], keep=options['rendezvous_keep'])
    select_diagnostics = {'status': 'disabled'}
    if options['patrol_select_orders']:
        from .patrol_select import refine
        best, select_diagnostics = refine(
            board, agents, roads, steps, best, decoder, orders=options['patrol_select_orders'],
            width=options['patrol_select_width'], keep=options['patrol_select_keep'], seed=seed,
            refuel_boundary_detection=options['refuel_boundary_detection'])
    refuel_start_diagnostics = {'status': 'disabled or outside multiplayer window'}
    if board.players > 1 and 0 < steps <= options['refuel_start_cover_steps']:
        from .refuel_start_cover import refine as refuel_start_refine
        publish(best, 'before_refuel_start_cover')
        best, refuel_start_diagnostics = refuel_start_refine(board, agents, roads, steps, best, decoder)
        plans.append(best)
        # A process cutoff must keep a fully replayed gain immediately.
        publish(best, 'refuel_start_cover')
    cover_diagnostics = {'status': 'disabled or day too long'}
    if options['team_cover_steps'] and steps <= options['team_cover_steps']:
        from .team_cover import refine as cover_refine
        next_steps = board.day_steps[day + 1] if day is not None and day + 1 < len(board.day_steps) else 0
        plans.append(best)
        best, cover_diagnostics = cover_refine(
            board, agents, roads, steps, best, decoder, states=options['team_cover_states'],
            nodes=options['team_cover_nodes'], solutions=options['team_cover_solutions'],
            tries=options['team_cover_tries'], levels=options['team_cover_levels'], next_steps=next_steps,
            history=traffic_history)
        publish(best, 'team_cover')
    # With one stocked spot per brand, the day's types need the fleet to reach nearly every spot. The
    # cover steps are built for that case; elsewhere the planner keeps its earlier behaviour.
    sources = Counter(spot.brand for spot in board.spots.values() if spot.stocks > 0)
    single_source = bool(sources) and max(sources.values()) == 1
    short_diagnostics = {'status': 'disabled or day too long'}
    final_day = day == len(board.day_steps) - 1
    guarded = guard_early_polish(board, options, steps)
    can_polish = final_day or not (options['route_polish_last_day'] or guarded)
    if single_source and options['single_source_skips_short_routes']:
        # Its fleet cover table handles at most 20 brands; on these boards it cost seconds for no types.
        short_diagnostics = {'status': 'skipped on a single-source board'}
    elif can_polish and steps <= options['short_route_steps'] and options['short_route_work']:
        from .short_routes import refine
        best, short_diagnostics = refine(board, agents, roads, steps, best, decoder,
                                         work_limit=options['short_route_work'])
        publish(best, 'short_routes')
    ils_diagnostics = {'status': 'disabled or day too short'}
    iterations = options['patrol_ils_iterations'] if steps >= options['patrol_ils_min_steps'] else 0
    final_iterations = options['patrol_ils_final_iterations'] if final_day else 0
    if can_polish and max(iterations, final_iterations):
        from .patrol_ils import refine
        best, proposals, ils_diagnostics = refine(
            board, agents, roads, steps, best, decoder, iterations=max(iterations, final_iterations),
            seed=seed, relocate=options['patrol_ils_relocate'] or bool(final_iterations),
            refuel_boundary_detection=options['refuel_boundary_detection'])
        plans.extend(proposals)
        publish(best, 'patrol_ils')
    exact_diagnostics = {'status': 'disabled or day too long'}
    if ((can_polish or options['exact_route_unguarded']) and options['exact_route_steps']
            and steps <= options['exact_route_steps']):
        from .exact_routes import refine as exact_refine
        next_steps = board.day_steps[day + 1] if day is not None and day + 1 < len(board.day_steps) else 0
        plans.append(best)
        best, exact_diagnostics = exact_refine(
            board, agents, roads, steps, best, decoder, nodes=options['exact_route_nodes'],
            slack=options['exact_route_slack'], top=options['exact_route_top'], next_steps=next_steps,
            history=traffic_history)
        publish(best, 'exact_routes')
    plans.append(best)
    if options['tail_reposition_rounds']:
        from .terminal_polish import reposition
        best, tail_diagnostics = reposition(board, agents, roads, steps, best, decoder,
                                            rounds=options['tail_reposition_rounds'])
    rollout_diagnostics = {'calls': 0, 'status': 'disabled'}
    if options['lookahead_candidates']:
        from .lookahead import choose
        best, rollout_diagnostics = choose(
            board, agents, roads, steps, best, plans, decoder, day=day, history=traffic_history,
            seed=seed, keep=options['lookahead_candidates'], slack=options['lookahead_slack'],
            strength=options['lookahead_strength'], horizon=options['lookahead_horizon'],
            state_diversity=options['lookahead_state_diversity'])
    warm_diagnostics = {'status': 'no continuation'}
    if options['handoff_reuse'] and continuation is not None and continuation['day'] == day:
        from .route_master import observed_rendezvous
        actions = continuation['actions']
        try:
            warm = simulate_day(board, agents, roads, actions, steps, capture=True)
        except InvalidPlan:
            warm_diagnostics = {'status': 'invalid under current observation'}
        else:
            warm_plan = HybridPlan(actions, warm, observed_rendezvous(warm, agents))
            warm.frames.clear()
            plans.append(warm_plan)
            if decoder.key(warm_plan)[:3] > decoder.key(best)[:3]:
                best = warm_plan
                warm_diagnostics = {'status': 'selected', 'score': list(decoder.key(best)[:3])}
            else:
                warm_diagnostics = {'status': 'checked', 'score': list(decoder.key(warm_plan)[:3])}
    coverage_repair = None
    if options['coverage_repair_rounds']:
        from .coverage_repair import refine
        best, coverage_repair = refine(board, agents, roads, steps, best, decoder,
                                       rounds=options['coverage_repair_rounds'])
        plans.append(best)
        publish(best, 'coverage_repair')
    tanker_timeline = {'status': 'disabled'}
    if (options['timeline_tanker'] and board.players == 1 and day is not None
            and day + 1 < len(board.day_steps)):
        from .tanker_timeline import refine
        best, tanker_timeline = refine(board, agents, roads, steps, best, history=traffic_history,
                                        next_steps=board.day_steps[day + 1])
        plans.append(best)
        publish(best, 'tanker_timeline')
    handoff_diagnostics = {'calls': 0, 'status': 'disabled'}
    next_continuation = None
    cover_handoff, cover_applied = {'status': 'disabled'}, False
    if (options['cover_handoff_steps'] and single_source
            and (board.players == 1 or not options['handoff_single_player'])):
        from .team_cover import choose_handoff
        publish(best, 'before_cover_handoff')
        best, cover_handoff, cover_applied = choose_handoff(
            board, agents, roads, steps, best, plans, decoder, day=day, history=traffic_history,
            next_limit=options['cover_handoff_steps'], keep=options['cover_handoff_keep'],
            top_up=options['cover_handoff_top_up'], states=options['team_cover_states'],
            nodes=options['team_cover_nodes'], verify=options['cover_handoff_verify'],
            rollout=options['cover_handoff_rollout'], seed=seed,
            fuel_repair=float(options.get('fuel_repair', 0.0)))
        next_continuation = cover_handoff.pop('continuation', None)
    if (options['handoff_candidates'] and (not guarded or options.get('handoff_when_guarded'))
            and not cover_applied
            and (board.players == 1 or not options['handoff_single_player'])):
        from .handoff import choose
        publish(best, 'before_handoff')
        best, handoff_diagnostics, next_continuation = choose(
            board, agents, roads, steps, best, plans, decoder, day=day, history=traffic_history,
            seed=seed, keep=options['handoff_candidates'], slack=options['handoff_slack'],
            next_limit=options['handoff_steps'], route_work=options['handoff_work'],
            any_length=bool(options.get('handoff_any_length')))
    final_trials = []
    if final_day and options['final_restarts'] and not guarded:
        upper = sum(min(spot.stocks, len(decoder.patrols)) for spot in board.spots.values())
        publish(best, 'before_final_restarts')
        limits = {'alns_iterations': 160, 'prefix_points': 16, 'solo_columns': 6,
                  'polish_rounds': 2, 'master_backbones': 1, 'patrol_beam_rounds': 1,
                  'patrol_local_iterations': 8, 'patrol_ils_iterations': 160,
                  'patrol_ils_final_iterations': 160}
        retry = {**options, **{key: min(options[key], limit) for key, limit in limits.items()},
                 'base_restarts': 0, 'final_restarts': 0, 'alns_acceptance': 'legacy',
                 'alns_adaptive_destroy': False, 'alns_weight_decay': 0.0,
                 'beam_forecast': 0, 'beam_quota': False}
        for restart in range(options['final_restarts']):
            if best.result.servings == upper:
                break
            alternative = plan_day(
                board, agents, roads, steps, collected_brands=collected_brands,
                refuel_threshold=refuel_threshold,
                seed=seed ^ (((restart + 1) * 0xD1B54A32D192ED03) & ((1 << 64) - 1)),
                search=retry, day=day, traffic_history=traffic_history, continuation=continuation)
            chosen = decoder.key(alternative)[:3] > decoder.key(best)[:3]
            final_trials.append({'score': list(decoder.key(alternative)[:3]), 'selected': chosen})
            if chosen:
                best = alternative
                publish(best, 'final_restart')
    topup_diagnostics = {'status': 'disabled'}
    if options['multiplayer_topup'] and board.players > 1 and day is not None and not final_day:
        from .multiplayer_topup import refine as topup_refine
        publish(best, 'before_multiplayer_topup')
        best, topup_diagnostics = topup_refine(board, agents, roads, steps, best,
                                               next_steps=board.day_steps[day+1],
                                               floor_share=float(options.get('topup_floor', 0.0)))
        publish(best, 'multiplayer_topup')
    if options.get('topup_last_leg') and board.players > 1 and day is not None and not final_day:
        from .multiplayer_topup import last_leg
        best, leg = last_leg(board, agents, roads, steps, best, next_steps=board.day_steps[day+1])
        topup_diagnostics = {**topup_diagnostics, 'last_leg': leg}
        publish(best, 'topup_last_leg')
    if options.get('truncate_meet') and board.players > 1 and day is not None and not final_day:
        from .multiplayer_topup import truncate_meet
        best, meet, meet_continuation = truncate_meet(
            board, agents, roads, steps, best, decoder, day=day, history=traffic_history, seed=seed,
            max_loss=int(options.get('truncate_meet_loss', 6)),
            max_brand_loss=int(options.get('truncate_meet_brands', 0)))
        topup_diagnostics = {**topup_diagnostics, 'truncate_meet': meet}
        if meet_continuation is not None:
            next_continuation = meet_continuation
        publish(best, 'truncate_meet')
    pool_diagnostics = {'status': 'disabled'}
    if options.get('pool_report'):
        # H-TB step 0: how many pool plans tie with the chosen plan today but hand over a different end state?
        def end_sig(p):
            return tuple((a.pos, a.fuel) for a in p.result.agents)
        target = decoder.key(best)[:3]
        ties, near, sigs = 0, 0, {end_sig(best)}
        for p in plans:
            if not hasattr(p, 'result'):
                continue
            k = decoder.key(p)[:3]
            if k[:2] == target[:2] and k[2] >= target[2] - 2:
                near += 1
            if k == target:
                ties += 1
                sigs.add(end_sig(p))
        pool_diagnostics = {'status': 'checked', 'pool': len(plans), 'ties': ties, 'distinct_tie_handoffs': len(sigs) - 1,
                            'near_ties_within_2': near}
    tie_diagnostics = {'status': 'disabled', 'calls': 0}
    # R4 (TC4): today's plan already takes every stocked brand and all stock; no tie can beat it today, so skip the
    # time-guarded tie rollout (it only uses the budget). Fires on stock-one maps (m4 of 18/11: 10/10 days, no other map).
    stocked = {s.brand for s in board.spots.values() if s.stocks > 0}
    at_ceiling = (len(best.result.brands) == len(stocked)
                  and best.result.servings == sum(s.stocks for s in board.spots.values()))
    if at_ceiling:
        tie_diagnostics = {'status': 'skipped at day ceiling', 'calls': 0}
    if not at_ceiling and options.get('tie_rollout') and board.players > 1 and day is not None and not final_day:
        from .tie_rollout import choose as tie_choose
        publish(best, 'before_tie_rollout')
        tie_topup = None
        if options['multiplayer_topup']:
            from .multiplayer_topup import refine as topup_refine
            from .multiplayer_topup import memoized_topup
            tie_topup = memoized_topup(board, agents, roads, steps, next_steps=board.day_steps[day+1],
                                       floor_share=float(options.get('topup_floor', 0.0)))
        chosen, tie_diagnostics = tie_choose(
            board, agents, roads, steps, best, plans, decoder, day=day, collected=collected_brands,
            history=traffic_history, refuel_threshold=refuel_threshold, seed=seed, options=options,
            plan_day=plan_day, topup=tie_topup, publish=publish, started=_plan_started)
        if chosen is not best:
            best, next_continuation = chosen, None
    lambda_diagnostics = {'status': 'disabled', 'calls': 0}
    if options.get('lambda_rollout') and board.players > 1 and day is not None and not final_day:
        # Goal H-E1 (BR12): lambda=0 incumbent vs station re-decode, chosen by a short next-day rollout.
        from .lambda_rollout import choose as lambda_choose
        topup = None
        if options['multiplayer_topup']:
            from .multiplayer_topup import refine as topup_refine
            topup = lambda plan: topup_refine(board, agents, roads, steps, plan, next_steps=board.day_steps[day+1],
                                              floor_share=float(options.get('topup_floor', 0.0)))[0]
        chosen, lambda_diagnostics = lambda_choose(
            board, agents, roads, steps, best, decoder, day=day, collected=collected_brands,
            history=traffic_history, refuel_threshold=refuel_threshold, seed=seed, options=options,
            plan_day=plan_day, topup=topup)
        if chosen is not best:
            best, next_continuation = chosen, None
        publish(best, 'lambda_rollout')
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
        'legacy_patrol_beam': legacy_beam_diagnostics,
        'post_beam_master': post_master, 'pareto_router': router.stats if router else {},
        'terminal_polish': tail_diagnostics,
        'patrol_local': local_diagnostics,
        'patrol_select': select_diagnostics,
        'patrol_rendezvous': rendezvous_diagnostics,
        'joint_tanker': joint_diagnostics,
        'short_routes': short_diagnostics,
        'exact_routes': exact_diagnostics,
        'team_cover': cover_diagnostics, 'cover_handoff': cover_handoff,
        'refuel_start_cover': refuel_start_diagnostics,
        'multiplayer_topup': topup_diagnostics, 'lambda_rollout': lambda_diagnostics, 'pool': pool_diagnostics, 'tie_rollout': tie_diagnostics,
        **({'coverage_repair': coverage_repair} if coverage_repair is not None else {}),
        'patrol_ils': ils_diagnostics,
        'lookahead': rollout_diagnostics,
        'handoff': handoff_diagnostics, 'warm_start': warm_diagnostics,
        'final_restarts': final_trials,
        'tanker_timeline': tanker_timeline,
        'fixed_work_budget': True, 'future_day_rollouts': (rollout_diagnostics['calls']
            + handoff_diagnostics['calls'] + cover_handoff.get('rollout_calls', 0)),
        'learned_model': False, 'status': 'research prototype; not promoted to production'},
        continuation=next_continuation if options['handoff_reuse'] else None)


# step 4 (pkg-wb, 25/11/2026): wrapper that reports the day's work counts (HEXUDON_WORK_BUDGET=1) and, with
# HEXUDON_WB_TRACE=1, one record per plan_day call (inclusive counts and wall seconds, diagnostics only).
_plan_day_impl = plan_day
_DEPTH = [0]


def plan_day(board, agents, roads, steps, **kwargs):
    if not (_wc.ENABLED or _wc.TRACE):
        return _plan_day_impl(board, agents, roads, steps, **kwargs)
    from time import monotonic
    _wc.add('pd')
    t0, c0, n0 = monotonic(), _wc.snapshot(), len(_wc.TRACE_ROWS)
    depth = _DEPTH[0]
    _DEPTH[0] += 1
    try:
        out = _plan_day_impl(board, agents, roads, steps, **kwargs)
    finally:
        _DEPTH[0] -= 1
    if _wc.TRACE:
        c1 = _wc.snapshot()
        search = kwargs.get('search') or {}
        _wc.TRACE_ROWS.append({'depth': depth, 'wb_depth': search.get('wb_depth', 0), 'steps': steps,
                               'agents': len(agents), 'cells': len(board.cells), 'day': kwargs.get('day'),
                               'wall': round(monotonic() - t0, 4),
                               'tie': (getattr(out, 'diagnostics', {}).get('tie_rollout') or {}).get('status'),
                               'd': {k: v - c0.get(k, 0) for k, v in c1.items() if v != c0.get(k, 0)}})
    if depth == 0 and hasattr(out, 'diagnostics'):
        out.diagnostics['wb_counts'] = _wc.snapshot()
    return out
