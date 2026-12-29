"""Bounded coordinated changes to tanker trajectories and patrol routes."""
from __future__ import annotations

from hexudon.solvers.hybrid import HybridPlan
from hexudon.patrol.patrol_dp import command_boundaries
from hexudon.patrol.patrol_rendezvous import FixedTankers
from hexudon.cover.route_master import observed_rendezvous, select_routes
from hexudon.core.simulator import InvalidPlan, simulate_day


def schedules(board, agents, roads, steps, incumbent, decoder):
    trace = simulate_day(board, agents, roads, incumbent.actions, steps, capture=True)
    meetings = observed_rendezvous(trace, agents)
    seen = {tuple(tuple(incumbent.actions[j]) for j in decoder.tankers)}

    def add(i, commands):
        actions = [list(row) for row in incumbent.actions]
        actions[i] = commands
        key = tuple(tuple(actions[j]) for j in decoder.tankers)
        if key in seen:
            return None
        seen.add(key)
        return actions

    for i in decoder.tankers:
        commands = list(incumbent.actions[i])
        while commands and commands[-1] < 0:
            commands.pop()
        boundaries = command_boundaries(board, agents[i], roads, commands, steps)
        contacts = [meet['step'] for meet in meetings if meet['refueler'] == i]
        focus = contacts[len(contacts) // 2] if contacts else steps // 3
        cuts = sorted(boundaries[:-1], key=lambda row: (abs(row[1] - focus), row[1]))[:3]
        for index, elapsed, source in cuts:
            if elapsed == steps:
                continue
            # Change the contact timing, keeping the rest of the route when it fits.
            if index < len(commands) and commands[index] < -1:
                wait = min(6, -commands[index] - 1)
                changed = add(i, commands[:index] + [commands[index] + wait] + commands[index + 1:])
                if changed is not None:
                    yield changed
            stop = max(k for k, time, _ in boundaries if k <= len(commands) and time <= steps - 6)
            if index <= stop:
                changed = add(i, commands[:index] + [-6] + commands[index:stop])
                if changed is not None:
                    yield changed
            # A new service cell is near a low-fuel patrol's intended corridor.
            frame = trace.frames[min(steps, elapsed + 12)]['agents']
            patrols = sorted(decoder.patrols, key=lambda j: (frame[j]['fuel'], j))
            for j in patrols[:2]:
                target = frame[j]['cell']
                route = decoder.router.route(source, target)
                if route is not None and route.directions and route.time <= steps - elapsed:
                    changed = add(i, commands[:index] + list(route.directions))
                    if changed is not None:
                        yield changed


def refine(board, agents, roads, steps, incumbent, decoder, *, alternatives, width, keep):
    points = sorted(p for p, spot in board.spots.items() if spot.stocks > 0)
    labels = sorted({board.spots[p].brand for p in points})
    if not decoder.tankers or not decoder.patrols or not 1 <= len(points) <= 63 or steps < 7:
        return incumbent, {'status': 'unsupported fleet or day'}
    stocks = [board.spots[p].stocks for p in points]
    if incumbent.result.servings == sum(min(stock, len(decoder.patrols)) for stock in stocks):
        return incumbent, {'status': 'pickup bound attained'}
    label_index = {label: i for i, label in enumerate(labels)}
    point_brands = [label_index[board.spots[p].brand] for p in points]
    tanker_agents = [agents[i] for i in decoder.tankers]

    def route_result(i, commands, actions):
        try:
            return simulate_day(board, [*tanker_agents, agents[i]], roads,
                                [*(actions[j] for j in decoder.tankers), commands], steps)
        except InvalidPlan:
            return None

    ranked = []
    for actions in schedules(board, agents, roads, steps, incumbent, decoder):
        fixed = [route_result(i, actions[i], actions) for i in decoder.patrols]
        retained = sum(result.servings for result in fixed if result is not None)
        ranked.append((retained, actions, fixed))
    ranked.sort(key=lambda row: row[0], reverse=True)
    # Evaluate several different schedules, including one with a larger route change.
    chosen = ranked[:alternatives]
    if 1 < alternatives < len(ranked):
        chosen[-1] = ranked[-1]
    best, trials = incumbent, []
    for retained, actions, fixed in chosen:
        pricing = FixedTankers(board, agents, roads, steps, actions, decoder, service_points=12)
        pools, work = [], 0
        for i, original in zip(decoder.patrols, fixed, strict=True):
            other_brands = set().union(*(result.brands for result in fixed
                                         if result is not None and result is not original))
            proposed, diagnostic = pricing.propose(i, [1] * len(points), other_brands,
                                                   width=width, keep=keep)
            work += diagnostic['work_units']
            original_commands = actions[i] if original is not None else []
            candidates = dict.fromkeys(tuple(row) for row in [original_commands, *proposed])
            columns = []
            for commands in candidates:
                result = route_result(i, list(commands), actions)
                if result is None:
                    continue
                visited = [j for j, p in enumerate(points) if result.stock[p] < stocks[j]]
                columns.append({'points': visited, 'fuel': result.agents[-1].fuel,
                                'actions': list(commands)})
            pools.append(columns)
        chosen_routes = select_routes(stocks, point_brands, pools, [b in decoder.brands for b in labels],
                                      outside_previous=len(decoder.brands - set(labels)),
                                      node_limit=60_000, work_limit=3_000_000)
        for i, pool, j in zip(decoder.patrols, pools, chosen_routes['selected'], strict=True):
            actions[i] = pool[j]['actions']
        result = simulate_day(board, agents, roads, actions, steps, capture=True)
        candidate = HybridPlan(actions, result, observed_rendezvous(result, agents))
        result.frames.clear()
        if list(decoder.key(candidate)[:3]) != chosen_routes['score'][:3]:
            raise RuntimeError('Joint tanker master disagrees with the simulator')
        improved = decoder.key(candidate)[:3] > decoder.key(best)[:3]
        if improved:
            best = candidate
        trials.append({'retained_parts': retained, 'score': list(decoder.key(candidate)[:3]),
                       'patrol_work': work, 'improved': improved})
    return best, {'status': 'joint tanker and patrol repair checked', 'schedules': len(ranked), 'trials': trials}
