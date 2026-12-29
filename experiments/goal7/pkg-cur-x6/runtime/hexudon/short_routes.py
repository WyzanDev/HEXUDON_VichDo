"""Joint route search for short days with independent pickup stocks."""
from __future__ import annotations
from . import buildprof

import hashlib
import os
from pathlib import Path
import subprocess

from .hybrid import HybridPlan
from .route_master import observed_rendezvous
from .simulator import simulate_day

_BINARY = None


def ensure_native():
    global _BINARY
    if _BINARY is None:
        root = Path(__file__).resolve().parents[1]
        source = buildprof.src(root, 'short_routes.cpp')
        digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
        binary = buildprof.bindir(root, 'next') / ('short-routes-' + digest)
        binary.parent.mkdir(parents=True, exist_ok=True)
        if not binary.exists():
            temporary = binary.with_name(binary.name + f'.building-{os.getpid()}')
            subprocess.run(['g++', '-std=c++17', '-O3', *buildprof.EXTRA, '-DNDEBUG', str(source), '-o', str(temporary)],
                           check=True, capture_output=True)
            temporary.replace(binary)
        _BINARY = binary
    return _BINARY


def refine(board, agents, roads, steps, incumbent, decoder, *, work_limit):
    """Use projected pickup orders, then score the proposed fleet on the grid.

    Each patrol can use a replacement route requiring no mid-route refuel.
    The original route and tanker trajectory remain available. A complete
    time-only enumeration bounds portions, independent of fuel and coverage.
    """
    patrols = decoder.patrols
    points = sorted(p for p, spot in board.spots.items() if spot.stocks > 0)
    brands = sorted({board.spots[p].brand for p in points})
    if steps < 1 or not 1 <= len(patrols) <= 16 or not points or len(points) > 57:
        return incumbent, {'status': 'unsupported fleet or map size'}
    if any(board.spots[p].stocks < len(patrols) for p in points):
        return incumbent, {'status': 'shared stock can bind'}
    if incumbent.result.servings == len(patrols) * len(points):
        return incumbent, {'status': 'pickup bound attained'}

    brand_bits = {brand: 1 << i for i, brand in enumerate(brands)}
    point_bits = {p: brand_bits[board.spots[p].brand] for p in points}
    incumbent_brands = sum(brand_bits[brand] for brand in incumbent.result.brands)
    known = sum(brand_bits.get(brand, 0) for brand in decoder.brands)
    outside = len(decoder.brands - brand_bits.keys())
    trace = simulate_day(board, agents, roads, incumbent.actions, steps, capture=True)
    starts = {agents[i].pos for i in decoder.tankers}
    matrix = {}

    def distances(source):
        routes = [decoder.router.route(source, target) for target in points]
        matrix[source] = routes
        return ' '.join(f'{route.time} {route.fuel}' if route else f'{steps + 1} 0'
                        for route in routes)

    lines = [f'{len(patrols)} {len(points)} {steps} {known} {incumbent_brands} {trace.servings} {work_limit}',
             ' '.join(str(point_bits[p]) for p in points)]
    lines.extend(distances(source) for source in points)
    for i in patrols:
        agent = agents[i]
        visited = {f['agents'][i]['cell'] for f in trace.frames[1:]} & point_bits.keys()
        covered = sum({point_bits[p] for p in visited})
        fuel = board.fuel_limit if agent.pos in starts else agent.fuel
        lines.extend((f'{fuel} {covered} {len(visited)}', distances(agent.pos)))

    binary = ensure_native()
    try:
        output = subprocess.run([str(binary)], input='\n'.join(lines) + '\n',
                                text=True, capture_output=True, check=True, timeout=8).stdout.splitlines()
    except subprocess.TimeoutExpired:
        return incumbent, {'status': 'native timeout'}
    calls = [list(map(int, line.split())) for line in output[:len(patrols)]]
    total, daily, projected, team_work = map(int, output[len(patrols)].split())
    score = (total + outside, daily, projected)
    diagnostic = {'status': 'checked', 'binary': binary.name, 'patrols': [
        {'work': work, 'time_enumeration_complete': bool(complete), 'time_upper': upper, 'columns': columns}
        for work, complete, upper, columns in calls
    ], 'time_upper': sum(call[2] for call in calls), 'team_work': team_work,
        'projected_score': list(score)}
    if score <= decoder.key(incumbent)[:3]:
        return incumbent, diagnostic

    actions = [list(commands) for commands in incumbent.actions]
    for i, line in zip(patrols, output[len(patrols) + 1:], strict=True):
        length, *path = map(int, line.split())
        if length < 0:
            continue
        if length != len(path) or len(set(path)) != length or any(not 0 <= p < len(points) for p in path):
            raise RuntimeError('Invalid native short route')
        commands = []
        source = agents[i].pos
        for point in path:
            commands.extend(matrix[source][point].directions)
            source = points[point]
        actions[i] = commands

    result = simulate_day(board, agents, roads, actions, steps, capture=True)
    actual = (len(decoder.brands | result.brands), len(result.brands), result.servings)
    if actual < score:
        raise RuntimeError('Short route projection disagrees with the simulator')
    meetings = observed_rendezvous(result, agents)
    result.frames.clear()
    diagnostic['gain'] = result.servings - trace.servings
    diagnostic['types_gain'] = len(result.brands) - len(trace.brands)
    return HybridPlan(actions, result, meetings), diagnostic
