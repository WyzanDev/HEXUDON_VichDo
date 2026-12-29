"""Bounded research repair: refuel one or two patrols before they leave their origins.

The native shortest-route cover is a proposal generator, not an infeasibility
certificate. Its fuel compression and finite limits can miss feasible fleets.
Every accepted proposal is replayed on the supplied current-day roads, including
shared stock and the actual scripted tanker trajectory.
"""
from __future__ import annotations

from itertools import permutations
import subprocess

from .hybrid import CachedRouter, HybridPlan
from .route_master import observed_rendezvous
from .simulator import InvalidPlan, simulate_day
from .team_cover import Network, ensure_native, fuel_on_hand


def _modes(board, agents, patrols, tanker, router, steps, have, max_orders):
    """Try singleton/pair orders among the three lowest-fuel deficient patrols."""
    low = sorted((i for i in patrols if have[i] < board.fuel_limit),
                 key=lambda i: (have[i], i))[:3]
    orders = [(i,) for i in low] + list(permutations(low, 2))
    modes = []
    seen = set()
    for order in orders:
        pos, elapsed, commands, delays = agents[tanker].pos, 0, [], {}
        for i in order:
            target = agents[i].pos
            if target != pos:
                route = router.route(pos, target)
                if route is None:
                    break
                commands.extend(route.directions)
                elapsed += route.time
            if elapsed > steps:
                break
            # Two selected patrols at one origin receive the first arrival.
            delays.setdefault(i, elapsed)
            pos = target
        else:
            resources = tuple((delays.get(i, 0), board.fuel_limit if i in delays else have[i], 1)
                              for i in patrols)
            signature = resources, tuple(commands)
            if signature not in seen:
                seen.add(signature)
                modes.append({'order': order, 'resources': resources, 'tanker': commands})
                if len(modes) >= max_orders:
                    break
    return modes


def _parse(output, patrols, network, modes, agents, steps):
    """Read native mode IDs before attaching commands to their tanker schedule."""
    lines = output.splitlines()
    enumeration = []
    for line in lines[:len(patrols)]:
        values = list(map(int, line.split()))
        if len(values) != 5:
            raise ValueError('Invalid native enumeration')
        enumeration.append(dict(zip(('states', 'complete', 'sets', 'reachable', 'resource_exact'), values)))
    if len(enumeration) != len(patrols):
        raise ValueError('Missing native enumeration')
    count, work, complete = map(int, lines[len(patrols)].split())
    if count < 0 or len(lines) != len(patrols) + 1 + count * (len(patrols) + 1):
        raise ValueError('Invalid native solution count')
    fleets, cursor = [], len(patrols) + 1
    for _ in range(count):
        mode_id, cost, missing = map(int, lines[cursor].split())
        if not 0 <= mode_id < len(modes) or cost < 0 or missing < 0:
            raise ValueError('Invalid native mode')
        mode, commands = modes[mode_id], {}
        for k, i in enumerate(patrols):
            duration, fuel, size, *path = map(int, lines[cursor + 1 + k].split())
            if size != len(path) or len(set(path)) != size or any(
                    not 0 <= point < len(network.points) for point in path):
                raise ValueError('Invalid native cover path')
            source, actual_time, actual_fuel = agents[i].pos, 0, 0
            for point in path:
                target = network.points[point]
                if target != source:
                    route = network.routes[source, target]
                    if route is None:
                        raise ValueError('Unreachable native cover path')
                    actual_time += route.time
                    actual_fuel += route.fuel
                source = target
            delay, budget, _ = mode['resources'][k]
            if (duration, fuel) != (actual_time, actual_fuel) or duration + delay > steps or fuel > budget:
                raise ValueError('Native route violates its resource mode')
            commands[i] = ([-delay] if delay else []) + network.commands(agents[i].pos, path)
        fleets.append({'mode_id': mode_id, 'missing': missing, 'cost': cost, 'commands': commands})
        cursor += 1 + len(patrols)
    fleets.sort(key=lambda fleet: (fleet['missing'], fleet['cost'], fleet['mode_id']))
    return fleets, enumeration, work, complete


def refine(board, agents, roads, steps, incumbent, decoder, *, states=100000, nodes=100000,
           solutions=4, max_orders=8):
    """Return a replay-verified improvement, or the identical incumbent plus diagnostics.

    Selected patrols wait at their day-start cell until the tanker arrives, then
    receive one full-tank route budget. Other patrols use only fuel on hand.
    At most eight deterministic tanker orders and five native seconds are used.
    """
    diagnostic = {'certified': False, 'estimate_only': True, 'accepted': 0, 'replayed': 0}

    def unchanged(status):
        return incumbent, {**diagnostic, 'status': status}

    if steps <= 0 or min(states, nodes, solutions, max_orders) <= 0:
        return unchanged('no search budget')
    patrols, tankers = list(decoder.patrols), list(decoder.tankers)
    if len(tankers) != 1 or not 1 <= len(patrols) <= 16:
        return unchanged('unsupported fleet')
    available = {spot.brand for spot in board.spots.values() if spot.stocks > 0}
    missing = len(available - incumbent.result.brands)
    diagnostic['incumbent_missing'] = missing
    if not missing:
        return unchanged('incumbent covers every brand')
    have = fuel_on_hand(board, agents, patrols, tankers)
    if all(have[i] == board.fuel_limit for i in patrols):
        return unchanged('no fuel deficits')
    router = CachedRouter(board, roads)
    modes = _modes(board, agents, patrols, tankers[0], router, steps, have, min(8, max_orders))
    diagnostic['orders'] = [list(mode['order']) for mode in modes]
    diagnostic['modes'] = [list(mode['resources']) for mode in modes]
    if not modes:
        return unchanged('no reachable refuel order')
    network = Network(board, router, steps)
    if not network.supported:
        return unchanged('unsupported map size')
    lines = [f'solve {len(patrols)} {len(network.points)} {steps} {states} {nodes} {solutions} {missing - 1} 1',
             *network.lines]
    for i in patrols:
        lines.extend(network.row(agents[i].pos))
    lines.append(str(len(modes)))
    lines.extend(' '.join(f'{delay} {budget} {hard}' for delay, budget, hard in mode['resources'])
                 for mode in modes)
    try:
        output = subprocess.run([str(ensure_native())], input='\n'.join(lines) + '\n', text=True,
                                capture_output=True, check=True, timeout=5).stdout
        fleets, enumeration, work, complete = _parse(output, patrols, network, modes, agents, steps)
    except subprocess.TimeoutExpired:
        return unchanged('native timeout')
    except (subprocess.SubprocessError, OSError, ValueError, IndexError, KeyError):
        return unchanged('native unavailable or invalid output')
    diagnostic.update(status='checked', patrols=enumeration, native_complete=bool(complete),
                      nodes=work, fleets=len(fleets), missing_estimate=min(
                          (fleet['missing'] for fleet in fleets), default=None))
    best, best_key = incumbent, decoder.key(incumbent)
    seen = set()
    for fleet in fleets:
        mode = modes[fleet['mode_id']]
        actions = [[] for _ in agents]
        actions[tankers[0]] = list(mode['tanker'])
        for i in patrols:
            actions[i] = list(fleet['commands'][i])
        signature = tuple(tuple(row) for row in actions)
        if signature in seen:
            continue
        seen.add(signature)
        try:
            result = simulate_day(board, agents, roads, actions, steps, capture=True)
        except InvalidPlan:
            diagnostic['invalid_replays'] = diagnostic.get('invalid_replays', 0) + 1
            continue
        diagnostic['replayed'] += 1
        plan = HybridPlan(actions, result, observed_rendezvous(result, agents))
        result.frames.clear()
        key = decoder.key(plan)
        if key > best_key:
            best, best_key = plan, key
            diagnostic['accepted'] += 1
            diagnostic['chosen_mode'] = fleet['mode_id']
            diagnostic['chosen_order'] = list(mode['order'])
    if best is not incumbent:
        diagnostic.update(types_gain=len(best.result.brands) - len(incumbent.result.brands),
                          parts_gain=best.result.servings - incumbent.result.servings)
    return best, diagnostic
