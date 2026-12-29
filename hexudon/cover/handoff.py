"""Evaluate legal current-day plans by solving a short following day."""
from __future__ import annotations

from hexudon.solvers.coordinated import plan_day as coordinated_day
from hexudon.solvers.hybrid import CachedRouter, HybridPlan
from hexudon.patrol.patrol_dp import command_boundaries
from hexudon.cover.route_master import observed_rendezvous
from hexudon.cover.short_routes import refine as refine_short
from hexudon.core.simulator import InvalidPlan, next_roads, simulate_day
from hexudon.cover.terminal_access import AccessDecoder


def suffix_candidates(board, agents, roads, steps, incumbent, decoder, value):
    """Try alternative destinations using only unused end-of-day steps."""
    trace = simulate_day(board, agents, roads, incumbent.actions, steps, capture=True)
    points = sorted({*board.spots, *(a.pos for a in trace.agents)})
    for i, agent in enumerate(agents):
        commands = incumbent.actions[i]
        cut = len(commands)
        while cut and commands[cut - 1] < 0:
            cut -= 1
        _, elapsed, source = next(
            row for row in command_boundaries(board, agent, roads, commands, steps) if row[0] == cut)
        if elapsed == steps:
            continue
        fuel = trace.frames[elapsed]['agents'][i]['fuel']
        candidates = []
        for target in points:
            route = decoder.router.route(source, target)
            if not route or not route.directions or route.time > steps - elapsed:
                continue
            if i in decoder.patrols and route.fuel > fuel:
                continue
            moved = [a.copy() for a in trace.agents]
            moved[i].pos = target
            if i in decoder.patrols:
                moved[i].fuel = fuel - route.fuel
            candidates.append((value(moved), target, route))
        for _, _, route in sorted(candidates, key=lambda row: (-row[0], row[1]))[:3]:
            actions = [list(row) for row in incumbent.actions]
            actions[i] = commands[:cut] + list(route.directions)
            try:
                result = simulate_day(board, agents, roads, actions, steps, capture=True)
            except InvalidPlan:
                continue
            if incumbent.result.brands <= result.brands and result.servings >= trace.servings:
                meetings = observed_rendezvous(result, agents)
                result.frames.clear()
                yield HybridPlan(actions, result, meetings)


def choose(board, agents, roads, steps, incumbent, proposals, decoder, *,
           day, history, seed, keep, slack, next_limit, route_work):
    next_day = None if day is None else day + 1
    if next_day is None or next_day >= len(board.day_steps):
        return incumbent, {'calls': 0, 'status': 'no following day'}, None
    next_steps = board.day_steps[next_day]
    if next_steps > next_limit or next_steps >= steps:
        return incumbent, {'calls': 0, 'status': 'following day outside short window'}, None

    def forecast(plan):
        return next_roads(board, [*history, plan.result.traffic]) if history is not None else roads

    estimate_roads = forecast(incumbent)
    estimate_router = CachedRouter(board, estimate_roads)
    access = AccessDecoder(board, agents, estimate_roads, next_steps, decoder.brands,
                           decoder.threshold, router=estimate_router)
    labels = {spot.brand for spot in board.spots.values() if spot.stocks}

    def value(cars):
        coverage = [access.access(cars[i]) for i in decoder.patrols]
        cost = sum(local for local, _ in coverage)
        cost += 2 * sum(min((types.get(brand, 10_000) for _, types in coverage), default=10_000)
                        for brand in labels)
        for i in decoder.patrols:
            car = cars[i]
            if car.fuel >= next_steps or not decoder.tankers:
                continue
            distances = [estimate_router.route(cars[j].pos, car.pos) for j in decoder.tankers]
            approach = min((route.time for route in distances if route), default=next_steps)
            cost += min(approach, next_steps) * (next_steps - car.fuel) / next_steps
        return -cost

    suffix = suffix_candidates(board, agents, roads, steps, incumbent, decoder, value)
    candidates = [plan for plan in proposals if hasattr(plan, 'result')
                  and incumbent.result.brands <= plan.result.brands
                  and plan.result.servings >= incumbent.result.servings - slack]
    candidates.extend(suffix)
    candidates.sort(key=lambda plan: (value(plan.result.agents) + 9 * plan.result.servings,
                                      plan.result.servings), reverse=True)
    selected = [incumbent]

    def signature(plan):
        return (tuple((a.pos, a.fuel) for a in plan.result.agents), frozenset(plan.result.brands),
                tuple(sorted(forecast(plan).items())))

    seen = {signature(incumbent)}
    for plan in candidates:
        if len(selected) >= keep:
            break
        key = signature(plan)
        if key not in seen:
            seen.add(key)
            selected.append(plan)

    search = dict(coverage_seeds=5, alns_iterations=48, coverage_beam_width=48,
                  coverage_beam_branches=12, local_candidates=12, rescue_candidates=24,
                  exchange_candidates=12, exchange_rounds=1)
    next_seed = seed ^ 0xD1B54A32D192ED03
    chosen, best, continuation, evaluations = incumbent, None, None, []
    for plan in selected:
        brands = decoder.brands | plan.result.brands
        next_cars = plan.result.agents
        predicted_roads = forecast(plan)
        future = coordinated_day(board, next_cars, predicted_roads, next_steps, collected_brands=brands,
                                 seed=next_seed, refuel_threshold=decoder.threshold,
                                 search=search, native_search=True)
        future_decoder = AccessDecoder(board, next_cars, predicted_roads, next_steps, brands, decoder.threshold)
        if route_work:
            future, _ = refine_short(board, next_cars, predicted_roads, next_steps, future, future_decoder,
                                     work_limit=route_work)
        window = (len(brands | future.result.brands), len(plan.result.brands) + len(future.result.brands),
                  plan.result.servings + future.result.servings)
        evaluations.append({'current_parts': plan.result.servings, 'next_parts': future.result.servings,
                            'next_types': len(future.result.brands), 'window': list(window)})
        if best is None or window > best:
            chosen, best = plan, window
            continuation = {'day': next_day, 'actions': future.actions}
    return chosen, {'status': 'two-day window with short-route continuation', 'calls': len(evaluations),
                    'chosen': next(i for i, plan in enumerate(selected) if plan is chosen),
                    'evaluations': evaluations}, continuation
