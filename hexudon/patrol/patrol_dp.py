"""Small resource-constrained patrol rewrites inspired by HALNS/GTSP.

The native DP is exact only on its retained target/edge graph when not cut off.
Incidental pickups and automatic refuelling are evaluated by the existing game
simulator. Other agents' actions stay fixed; no future day is evaluated here.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess

from hexudon.cover.column_generation import RouteProposal
from hexudon.solvers.hybrid import HybridPlan, visits_from_actions
from hexudon.core.models import Kind
from hexudon.cover.route_master import observed_rendezvous
from hexudon.core.simulator import InvalidPlan, simulate_day

_NATIVE_BINARY = None


def ensure_native():
    global _NATIVE_BINARY
    if _NATIVE_BINARY is not None:
        return _NATIVE_BINARY
    root = Path(__file__).resolve().parents[2]
    source = root / 'hexudon/native/src/patrol_dp.cpp'
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    folder = root / 'build/native'
    folder.mkdir(parents=True, exist_ok=True)
    binary = folder / ('patrol-dp-' + digest[:16])
    if not binary.exists():
        compiler = shutil.which('g++')
        if compiler is None:
            raise RuntimeError('g++ is required for the experimental patrol DP')
        temporary = folder / (binary.name + f'.building-{os.getpid()}')
        subprocess.run([compiler, '-std=c++17', '-O3', '-DNDEBUG', str(source), '-o', str(temporary)],
                       check=True, capture_output=True, text=True)
        temporary.replace(binary)
    _NATIVE_BINARY = binary
    return binary


def solve_pool(prizes, brands, edges, steps, fuel, *, outside_global=0, outside_day=0,
               keep=4, work_limit=20_000_000, required_end=-1, binary=None):
    """Pareto DP over (subset, last, time, fuel) for explicit target rewards."""
    n = len(prizes)
    if not 0 <= n <= 16 or len(brands) != n:
        raise ValueError('DP requires at most 16 targets with matching brand labels')
    if len(edges) != n + 1 or any(len(row) != n + 1 for row in edges):
        raise ValueError('Edges must include the start and all targets')
    if keep < 1 or work_limit < 1 or steps < 0 or fuel < 0:
        raise ValueError('Invalid DP resource/work budget')
    if any(not 0 <= b < 63 for b in brands) or any(p < 0 for p in prizes):
        raise ValueError('Invalid DP reward/brand')
    if not -1 <= required_end < n:
        raise ValueError('Invalid required endpoint')
    lines = [f'{n} {steps} {fuel} {keep} {work_limit} {outside_global} {outside_day} {required_end}',
             ' '.join(map(str, prizes)), ' '.join(map(str, brands))]
    for row in edges:
        for pair in row:
            lines.append(' '.join(str(x) for edge in pair for x in edge))
    native = binary or ensure_native()
    output = subprocess.run([str(native)], input='\n'.join(lines) + '\n',
                            text=True, capture_output=True, check=True, timeout=8).stdout.splitlines()
    count, complete, work, labels = map(int, output[0].split())
    routes = []
    for line in output[1:]:
        values = list(map(int, line.split()))
        score, time, length = values[:4], values[4], values[5]
        path = list(zip(values[6::2], values[7::2]))
        if len(path) != length or any(not 0 <= p < n or mode not in (0, 1) for p, mode in path):
            raise RuntimeError('Invalid native patrol path')
        if len({p for p, _ in path}) != length:
            raise RuntimeError('Native patrol path repeats a target')
        routes.append({'score': score, 'time': time, 'path': path})
    if len(routes) != count:
        raise RuntimeError('Incomplete native patrol response')
    return routes, {'complete_on_retained_graph': bool(complete), 'work_units': work,
                    'labels': labels, 'targets': n, 'binary': native.name}


def refine(board, agents, roads, steps, incumbent, decoder, *, rounds=1, targets=14,
           variants=2, keep=4, work_limit=20_000_000):
    """Rewrite patrols against residual shared stock; retain feasible improvements.

    Each DP ignores refuel opportunities, so it requires at most current fuel
    (or a guaranteed start-cell refill). Incidental refills can only help. Full
    simulation is still mandatory before a candidate can replace the incumbent.
    """
    if not 1 <= targets <= 16:
        raise ValueError('patrol_dp_targets must be in 1..16')
    labels = sorted({s.brand for s in board.spots.values()})
    if len(labels) > 63:
        return incumbent, [], {'status': 'unsupported brand count'}
    brand_index = {b: j for j, b in enumerate(labels)}
    mask = lambda brands: sum(1 << brand_index[b] for b in set(brands) if b in brand_index)
    patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
    tanker_starts = {a.pos for a in agents if a.kind == Kind.REFUEL}
    best, proposals, calls, improvements = incumbent, [], [], 0
    for iteration in range(rounds):
        changed = False
        for i in patrols:
            outside = [j for j in range(len(agents)) if j != i]
            other = simulate_day(board, [agents[j] for j in outside], roads,
                                 [best.actions[j] for j in outside], steps)
            start = agents[i].pos
            fuel = board.fuel_limit if start in tanker_starts else agents[i].fuel
            stock = dict(other.stock)
            outside_brands = set(other.brands)
            if steps and stock.get(start, 0) > 0:
                stock[start] -= 1
                outside_brands.add(board.spots[start].brand)
            outside_global = mask(decoder.brands | outside_brands)
            outside_day = mask(outside_brands)
            distances = {}
            for p in sorted(board.spots):
                if p == start or stock[p] <= 0:
                    continue
                route = decoder.router.feasible(start, p, steps, fuel)
                if route is not None:
                    distances[p] = route.time
            goals = visits_from_actions(board, agents, best.actions)[i]
            ordered = sorted(distances, key=lambda p: (
                board.spots[p].brand in decoder.brands | outside_brands,
                board.spots[p].brand in outside_brands, distances[p], p))
            existing = [p for p in goals if p in distances]
            pools = []
            for variant in range(variants):
                if variant == 0:
                    pool = list(dict.fromkeys(existing + ordered))[:targets]
                else:
                    # Alternate representative pool, still deterministic and
                    # independent of game ID/reference score.
                    rotated = ordered[variant-1::variants] + ordered
                    pool = list(dict.fromkeys(rotated))[:targets]
                if pool not in pools:
                    pools.append(pool)
            for points in pools:
                if not points:
                    continue
                nodes = [start, *points]
                route_matrix = []
                edges = []
                for source in nodes:
                    route_row, edge_row = [], []
                    for target in nodes:
                        pair = [decoder.router.route(source, target, economy=economy) for economy in (False, True)]
                        route_row.append(pair)
                        edge_row.append([(r.time, r.fuel) if r else (-1, -1) for r in pair])
                    route_matrix.append(route_row)
                    edges.append(edge_row)
                routes, diagnostic = solve_pool([1] * len(points),
                                                [brand_index[board.spots[p].brand] for p in points],
                                                edges, steps, fuel, outside_global=outside_global,
                                                outside_day=outside_day, keep=keep, work_limit=work_limit)
                calls.append({'round': iteration, 'patrol': i, **diagnostic})
                for route in routes:
                    commands, previous = [], 0
                    for target, mode in route['path']:
                        leg = route_matrix[previous][target+1][mode]
                        commands.extend(leg.directions)
                        previous = target + 1
                    actions = [list(row) for row in best.actions]
                    actions[i] = commands
                    try:
                        result = simulate_day(board, agents, roads, actions, steps, capture=True)
                    except InvalidPlan:
                        # Native DP never assumes a refuel along the route.
                        # A rejected candidate remains visible in diagnostics.
                        diagnostic['rejected_by_simulator'] = diagnostic.get('rejected_by_simulator', 0) + 1
                        continue
                    proposals.append(RouteProposal(actions))
                    candidate = HybridPlan(actions, result, observed_rendezvous(result, agents))
                    result.frames.clear()
                    if decoder.key(candidate) > decoder.key(best):
                        best, changed = candidate, True
                        improvements += 1
        if not changed:
            break
    return best, proposals, {'calls': calls, 'improvements': improvements,
                             'status': 'checked by full simulator', 'future_day_rollouts': 0}


def command_boundaries(board, agent, roads, commands, steps):
    """(command index, absolute time, cell) at completed-command boundaries."""
    result, time, pos = [(0, 0, agent.pos)], 0, agent.pos
    for index, command in enumerate(commands):
        if command < 0:
            time -= command
        else:
            time += board.costs(pos, roads)[0]
            pos = board.neighbor(pos, command)
        result.append((index+1, time, pos))
    if time < steps:
        result.append((len(commands), steps, pos))
    return result


def refuel_boundaries(board, agent, roads, commands, frames, agent_index, *, account_for_spending=True):
    """Return patrol prefixes after refills, including arrival refunds and partial waits."""
    if agent.kind != Kind.PATROL:
        return []
    boundaries = command_boundaries(board, agent, roads, commands, frames[-1]['step'])
    if not account_for_spending:
        return [next(boundary for boundary in boundaries if boundary[1] >= right['step'])
                for left, right in zip(frames, frames[1:])
                if right['agents'][agent_index]['fuel'] > left['agents'][agent_index]['fuel']]
    paid = {}
    for before, after in zip(boundaries, boundaries[1:]):
        command_index, _, position = before
        if command_index < len(commands) and commands[command_index] >= 0:
            paid[after[1]] = board.costs(position, roads)[1]
    result = []
    for left, right in zip(frames, frames[1:]):
        time = right['step']
        expected = left['agents'][agent_index]['fuel'] - paid.get(time, 0)
        if right['agents'][agent_index]['fuel'] <= expected:
            continue
        before, after = next((start, end) for start, end in zip(boundaries, boundaries[1:])
                             if start[1] < time <= end[1])
        index, _, position = before
        waiting = index == len(commands) or commands[index] < 0
        if waiting and time < after[1]:
            prefix = index, time, position
            if prefix not in result:
                result.append(prefix)
        if after not in result:
            result.append(after)
    return result


def prefix_commands(commands, boundaries, index, time):
    """Retain the original prefix and materialize a cut inside a wait."""
    result = list(commands[:index])
    wait = time - boundaries[index][1]
    if wait > 0:
        result.append(-wait)
    return result


def refine_fragments(board, agents, roads, steps, incumbent, decoder, *, windows=3,
                     window_steps=80, targets=14, keep=4, work_limit=20_000_000):
    """Replace bounded windows, preserving endpoint, suffix time and end fuel.

    Windows with observed refuelling are skipped. The replacement may consume
    at most the old window's net fuel. Waiting at the fixed endpoint restores
    the suffix's absolute schedule; full fleet simulation checks every result.
    """
    if not 2 <= targets <= 16:
        raise ValueError('Fragment DP needs 2..16 targets including the endpoint')
    labels = sorted({s.brand for s in board.spots.values()})
    if len(labels) > 62:
        return incumbent, [], {'status': 'unsupported brand count'}
    brand_index = {b: j for j, b in enumerate(labels)}
    dummy = len(labels)
    brand_mask = lambda brands: sum(1 << brand_index[b] for b in set(brands) if b in brand_index)
    patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
    best, proposals, calls, improvements, skipped = incumbent, [], [], 0, 0
    for i in patrols:
        for window in range(windows):
            checked = simulate_day(board, agents, roads, best.actions, steps, capture=True)
            boundaries = command_boundaries(board, agents[i], roads, best.actions[i], steps)
            anchor = (max(0, steps-window_steps) * window // max(1, windows-1))
            left = min(boundaries, key=lambda b: (abs(b[1]-anchor), b[1]))
            right = min((b for b in boundaries if b[1] > left[1]),
                        key=lambda b: (abs(b[1]-min(steps, left[1]+window_steps)), b[1]), default=None)
            if right is None:
                continue
            start_index, start_time, start = left
            end_index, end_time, end = right
            call_actions = [list(row) for row in best.actions]
            prefix, suffix = call_actions[i][:start_index], call_actions[i][end_index:]
            duration = end_time-start_time
            frames = checked.frames
            fuels = [frame['agents'][i]['fuel'] for frame in frames[start_time:end_time+1]]
            if any(b > a for a, b in zip(fuels, fuels[1:])) or fuels[-1] > fuels[0]:
                skipped += 1
                continue
            fuel_budget = fuels[0]-fuels[-1]
            outside = [j for j in range(len(agents)) if j != i]
            other = simulate_day(board, [agents[j] for j in outside], roads,
                                 [best.actions[j] for j in outside], steps)
            own_fixed = {frame['agents'][i]['cell'] for frame in frames[1:start_time+1] + frames[end_time:]}
            own_fixed.update((start, end))
            stock, outside_brands = dict(other.stock), set(other.brands)
            for pos in own_fixed:
                if stock.get(pos, 0) > 0:
                    stock[pos] -= 1
                    outside_brands.add(board.spots[pos].brand)
                # Each patrol can collect only once at this point.
                if pos in stock:
                    stock[pos] = 0
            outside_global = brand_mask(decoder.brands | outside_brands) | (1 << dummy)
            outside_day = brand_mask(outside_brands) | (1 << dummy)
            possible = {}
            for p in sorted(board.spots):
                if stock[p] <= 0 or p in own_fixed:
                    continue
                approaches = [decoder.router.route(start, p, economy=e) for e in (False, True)]
                departures = [decoder.router.route(p, end, economy=e) for e in (False, True)]
                options = [(a.time+b.time, a.fuel+b.fuel) for a in approaches for b in departures
                           if a and b and a.time+b.time <= duration and a.fuel+b.fuel <= fuel_budget]
                if options:
                    possible[p] = min(options)[0]
            old_visits = list(dict.fromkeys(frame['agents'][i]['cell']
                              for frame in frames[start_time+1:end_time+1]))
            old_targets = [p for p in old_visits if p in possible]
            ordered = sorted(possible, key=lambda p: (
                board.spots[p].brand in decoder.brands | outside_brands,
                board.spots[p].brand in outside_brands, possible[p], p))
            points = list(dict.fromkeys(old_targets + ordered))[:targets-1] + [end]
            if len(points) < 2:
                continue
            nodes = [start, *points]
            matrix, edges = [], []
            for source in nodes:
                matrix_row, edge_row = [], []
                for target in nodes:
                    pair = [decoder.router.route(source, target, economy=e) for e in (False, True)]
                    matrix_row.append(pair)
                    edge_row.append([(r.time, r.fuel) if r else (-1, -1) for r in pair])
                matrix.append(matrix_row)
                edges.append(edge_row)
            routes, diagnostic = solve_pool([1]*(len(points)-1)+[0],
                [brand_index[board.spots[p].brand] for p in points[:-1]]+[dummy],
                edges, duration, fuel_budget, outside_global=outside_global, outside_day=outside_day,
                keep=keep, work_limit=work_limit, required_end=len(points)-1)
            diagnostic.update({'patrol': i, 'window': window, 'start': start_time,
                               'end': end_time, 'fuel_budget': fuel_budget})
            for route in routes:
                commands, previous = [], 0
                for target, mode in route['path']:
                    commands.extend(matrix[previous][target+1][mode].directions)
                    previous = target+1
                if route['time'] < duration:
                    commands.append(-(duration-route['time']))
                actions = [list(row) for row in call_actions]
                actions[i] = prefix + commands + suffix
                try:
                    result = simulate_day(board, agents, roads, actions, steps, capture=True)
                except InvalidPlan:
                    diagnostic['rejected_by_simulator'] = diagnostic.get('rejected_by_simulator', 0)+1
                    continue
                proposals.append(RouteProposal(actions))
                candidate = HybridPlan(actions, result, observed_rendezvous(result, agents))
                result.frames.clear()
                if decoder.key(candidate) > decoder.key(best):
                    best = candidate
                    improvements += 1
            calls.append(diagnostic)
    return best, proposals, {'calls': calls, 'improvements': improvements,
                             'skipped_refuel_windows': skipped,
                             'status': 'checked by full simulator', 'future_day_rollouts': 0}
