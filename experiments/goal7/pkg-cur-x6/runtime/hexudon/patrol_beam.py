"""Reward-oriented route columns over all food locations, with resource bounds.

This is a heuristic pricing oracle, not an exact branch-and-price algorithm.
Every edge carries incidental pickup cells; no future day is evaluated.
"""
from __future__ import annotations
from . import buildprof

import hashlib
import os
from pathlib import Path
import shutil
import subprocess

from .column_generation import RouteProposal
from .hybrid import HybridPlan
from .models import Kind
from .patrol_dp import command_boundaries, prefix_commands, refuel_boundaries
from .route_master import observed_rendezvous
from .simulator import InvalidPlan, simulate_day

_NATIVE_BINARY = None


def ensure_native():
    global _NATIVE_BINARY
    if _NATIVE_BINARY is not None:
        return _NATIVE_BINARY
    root = Path(__file__).resolve().parents[1]
    source = buildprof.src(root, 'patrol_beam.cpp')
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    folder = buildprof.bindir(root, 'v3')
    folder.mkdir(parents=True, exist_ok=True)
    binary = folder / ('patrol-beam-' + digest[:16])
    if not binary.exists():
        compiler = shutil.which('g++')
        if compiler is None:
            raise RuntimeError('g++ is required for the experimental patrol beam')
        temporary = folder / (binary.name + f'.building-{os.getpid()}')
        subprocess.run([compiler, '-std=c++17', '-O3', *buildprof.EXTRA, '-DNDEBUG', str(source), '-o', str(temporary)],
                       check=True, capture_output=True, text=True)
        temporary.replace(binary)
    _NATIVE_BINARY = binary
    return binary


def solve_pool(prizes, brands, edges, steps, fuel, *, initial=0, outside_global=0,
               outside_day=0, width=512, keep=8, work_limit=5_000_000, forecast=0, quota=False):
    n = len(prizes)
    if not 0 <= n <= 63 or len(brands) != n or width < 1 or keep < 1 or work_limit < 1:
        raise ValueError('Invalid beam dimensions/budget')
    if len(edges) != n+1 or any(len(row) != n+1 for row in edges):
        raise ValueError('Beam edge matrix must include the start and food locations')
    if any(not 0 <= b < 63 for b in brands) or any(p < 0 for p in prizes):
        raise ValueError('Invalid beam reward/brand')
    lines = [f'{n} {steps} {fuel} {width} {keep} {work_limit} {outside_global} {outside_day} {initial} {forecast} {int(quota)}',
             ' '.join(map(str, prizes)), ' '.join(map(str, brands))]
    for row in edges:
        for pair in row:
            lines.append(' '.join(map(str, [len(pair), *(x for edge in pair for x in edge)])))
    binary = ensure_native()
    output = subprocess.run([str(binary)], input='\n'.join(lines)+'\n', text=True,
                            capture_output=True, check=True, timeout=8).stdout.splitlines()
    count, cutoff, work, nodes, forecast_work = map(int, output[0].split())
    routes = []
    for line in output[1:]:
        values = list(map(int, line.split()))
        path = list(zip(values[6::2], values[7::2]))
        previous = 0
        valid = True
        for target, mode in path:
            if not 0 <= target < n or not 0 <= mode < len(edges[previous][target+1]):
                valid = False
                break
            previous = target+1
        if len(path) != values[5] or not valid:
            raise RuntimeError('Invalid native beam route')
        routes.append({'score': values[:4], 'time': values[4], 'path': path})
    if len(routes) != count:
        raise RuntimeError('Incomplete native beam response')
    return routes, {'work_units': work, 'work_cutoff': bool(cutoff), 'nodes': nodes,
                    'forecast_work_units': forecast_work,
                    'binary': binary.name, 'exact_pricing': False}


# Step 3 (goal7 pkg-cpp2, 25/11/2026): the (route pair, edge tuple) of each (source, target) is cached per shared route
# cache (CachedRouter.pairs: one board and road state) and point list; routes are deterministic, so the matrices are
# the same objects/values as a fresh build. Only for routers exposing the shared 'pairs' dict and without pareto_edges.
# HEXUDON_PATROL_BEAM_EDGE_CACHE=0 disables it.
_EDGE_CACHE = {}
_EDGE_CACHE_ON = os.environ.get('HEXUDON_PATROL_BEAM_EDGE_CACHE', '1') != '0'


def _edge_cache(router, points):
    pairs = getattr(router, 'pairs', None)
    if not _EDGE_CACHE_ON or type(pairs) is not dict or type(router).route is not _cached_route():
        return None
    key = id(pairs), tuple(points)
    found = _EDGE_CACHE.get(key)
    if found is None or found[0] is not pairs:
        if len(_EDGE_CACHE) > 64:
            _EDGE_CACHE.clear()
        found = _EDGE_CACHE[key] = (pairs, {})
    return found[1]


def _cached_route():
    from .hybrid import CachedRouter
    return CachedRouter.route


def refine(board, agents, roads, steps, incumbent, decoder, *, rounds=1, width=512,
           keep=8, work_limit=5_000_000, pareto_edges=0, all_refuel_prefixes=False,
           forecast=0, quota=False, refuel_boundary_detection=False):
    points = sorted(p for p, spot in board.spots.items() if spot.stocks > 0)
    labels = sorted({board.spots[p].brand for p in points})
    if len(points) > 63 or len(labels) > 63:
        return incumbent, [], {'status': 'unsupported point/brand count'}
    position_index = {p: j for j, p in enumerate(points)}
    brand_index = {b: j for j, b in enumerate(labels)}
    mask = lambda brands: sum(1 << brand_index[b] for b in set(brands) if b in brand_index)
    patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
    tanker_starts = {a.pos for a in agents if a.kind == Kind.REFUEL}
    best, proposals, calls, improvements = incumbent, [], [], 0
    for iteration in range(rounds):
        changed = False
        for i in patrols:
            call_actions = [list(row) for row in best.actions]
            checked = simulate_day(board, agents, roads, call_actions, steps, capture=True)
            boundaries = command_boundaries(board, agents[i], roads, call_actions[i], steps)
            prefixes = [boundaries[0]]
            for boundary in refuel_boundaries(board, agents[i], roads, call_actions[i], checked.frames, i,
                                              account_for_spending=refuel_boundary_detection):
                if boundary[1] < steps and boundary not in prefixes:
                    prefixes.append(boundary)
                if not all_refuel_prefixes:
                    break
            outside = [j for j in range(len(agents)) if j != i]
            other = simulate_day(board, [agents[j] for j in outside], roads,
                                 [call_actions[j] for j in outside], steps)
            for prefix_index, prefix_time, start in prefixes:
                own_fixed = {f['agents'][i]['cell'] for f in checked.frames[1:prefix_time+1]}
                own_fixed.add(start)
                outside_brands = set(other.brands)
                for p in own_fixed:
                    if other.stock.get(p, 0) > 0:
                        outside_brands.add(board.spots[p].brand)
                prizes = [int(other.stock[p] > 0 and p not in own_fixed) for p in points]
                initial = sum(1 << position_index[p] for p in own_fixed if p in position_index)
                fuel = checked.frames[prefix_time]['agents'][i]['fuel']
                if prefix_time == 0 and start in tanker_starts:
                    fuel = board.fuel_limit
                cache = _edge_cache(decoder.router, points) if not pareto_edges else None
                matrix, edges = [], []
                for source in [start, *points]:
                    matrix_row, edge_row = [], []
                    for target in [start, *points]:
                        found = cache.get((source, target)) if cache is not None else None
                        if found is not None:
                            pair, edge = found
                            matrix_row.append(pair)
                            edge_row.append(edge)
                            continue
                        pair = [decoder.router.route(source, target, economy=e) for e in (False, True)]
                        if pareto_edges and hasattr(decoder.router, 'alternatives'):
                            pair = decoder.router.alternatives(source, target, limit=pareto_edges)
                        matrix_row.append(pair)
                        edge_row.append([(r.time, r.fuel, sum(1 << position_index[p] for p in set(r.cells)
                                                           if p in position_index)) if r else (-1, -1, 0)
                                         for r in pair])
                        if cache is not None:
                            cache[source, target] = pair, edge_row[-1]
                    matrix.append(matrix_row)
                    edges.append(edge_row)
                routes, diagnostic = solve_pool(prizes, [brand_index[board.spots[p].brand] for p in points],
                    edges, steps-prefix_time, fuel, initial=initial, outside_global=mask(decoder.brands | outside_brands),
                    outside_day=mask(outside_brands), width=width, keep=keep, work_limit=work_limit,
                    forecast=forecast, quota=quota)
                diagnostic.update({'patrol': i, 'round': iteration, 'prefix_time': prefix_time})
                for route in routes:
                    commands = prefix_commands(call_actions[i], boundaries, prefix_index, prefix_time)
                    previous = 0
                    for target, mode in route['path']:
                        commands.extend(matrix[previous][target+1][mode].directions)
                        previous = target+1
                    actions = [list(row) for row in call_actions]
                    actions[i] = commands
                    try:
                        result = simulate_day(board, agents, roads, actions, steps, capture=True)
                    except InvalidPlan:
                        diagnostic['rejected_by_simulator'] = diagnostic.get('rejected_by_simulator', 0)+1
                        continue
                    proposals.append(RouteProposal(actions))
                    candidate = HybridPlan(actions, result, observed_rendezvous(result, agents))
                    result.frames.clear()
                    if decoder.key(candidate) > decoder.key(best):
                        best, changed = candidate, True
                        improvements += 1
                calls.append(diagnostic)
        if not changed:
            break
    return best, proposals, {'calls': calls, 'improvements': improvements,
                             'status': 'checked by full simulator', 'future_day_rollouts': 0}
