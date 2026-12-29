"""Generate and recombine longer patrol routes under the incumbent tanker plan."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import subprocess

from hexudon.solvers.hybrid import HybridPlan
from hexudon.patrol.patrol_dp import command_boundaries, prefix_commands, refuel_boundaries
from hexudon.cover.route_master import observed_rendezvous, recombine
from hexudon.core.simulator import simulate_day

_BINARY = None


def ensure_native():
    global _BINARY
    if _BINARY is None:
        root = Path(__file__).resolve().parents[2]
        source = root / 'hexudon/native/src/patrol_ils.cpp'
        digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
        binary = root / 'build/native' / ('patrol-ils-' + digest)
        binary.parent.mkdir(parents=True, exist_ok=True)
        if not binary.exists():
            temporary = binary.with_name(binary.name + f'.building-{os.getpid()}')
            subprocess.run(['g++', '-std=c++17', '-O3', '-DNDEBUG', str(source), '-o', str(temporary)],
                           check=True, capture_output=True)
            temporary.replace(binary)
        _BINARY = binary
    return _BINARY


def refine(board, agents, roads, steps, incumbent, decoder, *, iterations, seed, relocate=False,
           refuel_boundary_detection=False):
    points = sorted(p for p, spot in board.spots.items() if spot.stocks > 0)
    if not 1 <= len(points) <= 63 or not decoder.patrols:
        return incumbent, [], {'status': 'unsupported fleet or map size'}
    upper = sum(min(board.spots[p].stocks, len(decoder.patrols)) for p in points)
    if incumbent.result.servings == upper:
        return incumbent, [], {'status': 'pickup bound attained'}
    point_index = {p: j for j, p in enumerate(points)}
    labels = sorted({board.spots[p].brand for p in points})
    brand_index = {b: j for j, b in enumerate(labels)}

    def mask(index, values):
        return sum(1 << index[value] for value in set(values) if value in index)

    matrix, rows = {}, {}

    def row(source):
        if source not in rows:
            routes = [decoder.router.route(source, p) for p in points]
            matrix[source] = routes
            rows[source] = ' '.join(
                f'{route.time} {route.fuel} {mask(point_index, route.cells)}'
                if route else f'{steps + 1} 0 0' for route in routes)
        return rows[source]

    edges = [row(source) for source in points]
    brand_row = ' '.join(str(1 << brand_index[board.spots[p].brand]) for p in points)
    binary = ensure_native()
    best, proposals, calls = incumbent, [], []
    tanker_starts = {agents[j].pos for j in decoder.tankers}
    for i in decoder.patrols:
        actions = best.actions
        trace = simulate_day(board, agents, roads, actions, steps, capture=True)
        outside = [j for j in range(len(agents)) if j != i]
        other = simulate_day(board, [agents[j] for j in outside], roads, [actions[j] for j in outside], steps)
        useful = mask(point_index, (p for p in points if other.stock[p] > 0))
        boundaries = command_boundaries(board, agents[i], roads, actions[i], steps)
        refills = refuel_boundaries(board, agents[i], roads, actions[i], trace.frames, i,
                                    account_for_spending=refuel_boundary_detection)
        if refuel_boundary_detection:
            refills = [boundary for boundary in refills if boundary[1] < steps]
        starts = [boundaries[0]]
        if refills:
            for boundary in dict.fromkeys((refills[0], refills[-1])):
                if boundary[1] < steps and boundary not in starts:
                    starts.append(boundary)
        for cut, elapsed, source in starts:
            fuel = trace.frames[elapsed]['agents'][i]['fuel']
            if not elapsed and source in tanker_starts:
                fuel = board.fuel_limit
            prefix_cells = {f['agents'][i]['cell'] for f in trace.frames[1:elapsed+1]} | {source}
            visits = list(dict.fromkeys(f['agents'][i]['cell'] for f in trace.frames[elapsed+1:]))
            targets = [point_index[p] for p in visits if p in point_index and p not in prefix_cells]
            if fuel == 0 or steps - elapsed < 2:
                continue
            header = [len(points), steps - elapsed, fuel, iterations, 10, int(relocate), mask(point_index, prefix_cells),
                      useful, mask(brand_index, decoder.brands | other.brands), mask(brand_index, other.brands),
                      seed ^ ((i + 1) * 0x9E3779B97F4A7C15 & ((1 << 64) - 1)) ^ elapsed, len(targets)]
            lines = [' '.join(map(str, header)), brand_row, *edges, row(source), ' '.join(map(str, targets))]
            try:
                output = subprocess.run([str(binary)], input='\n'.join(lines) + '\n', text=True,
                                        capture_output=True, check=True, timeout=5).stdout.splitlines()
            except subprocess.TimeoutExpired:
                calls.append({'patrol': i, 'prefix_time': elapsed, 'timeout': True})
                continue
            calls.append({'patrol': i, 'prefix_time': elapsed, 'columns': len(output)})
            for line in output:
                count, *path = map(int, line.split())
                if count != len(path) or any(not 0 <= j < len(points) for j in path):
                    raise RuntimeError('Invalid native ILS route')
                commands = prefix_commands(actions[i], boundaries, cut, elapsed)
                pos = source
                for target in path:
                    commands.extend(matrix[pos][target].directions)
                    pos = points[target]
                proposal = [list(row) for row in actions]
                proposal[i] = commands
                result = simulate_day(board, agents, roads, proposal, steps, capture=True)
                candidate = HybridPlan(proposal, result, observed_rendezvous(result, agents))
                result.frames.clear()
                proposals.append(candidate)
                if decoder.key(candidate)[:3] > decoder.key(best)[:3]:
                    best = candidate

    master = None
    if proposals:
        combined, master = recombine(board, agents, roads, steps, best, proposals, decoder.brands,
                                     max_columns=64, node_limit=100_000, work_limit=5_000_000)
        if combined is not None:
            actions, result, meetings = combined
            candidate = HybridPlan(actions, result, meetings)
            if decoder.key(candidate)[:3] > decoder.key(best)[:3]:
                best = candidate
    return best, proposals, {'status': 'checked', 'binary': binary.name, 'calls': calls,
                             'gain': best.result.servings - incumbent.result.servings,
                             'master': master}
