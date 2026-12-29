"""Generate patrol routes with new multiple refills under a fixed tanker trace."""
from . import buildprof
from collections import Counter
import hashlib
import os
from pathlib import Path
import shutil
import subprocess

from .hybrid import HybridPlan
from .route_master import observed_rendezvous
from .simulator import InvalidPlan, simulate_day

_BINARY=None


def ensure_native():
    global _BINARY
    if _BINARY is None:
        root=Path(__file__).resolve().parents[1];source=buildprof.src(root, 'rendezvous_beam.cpp')
        digest=hashlib.sha256(source.read_bytes()).hexdigest();binary=buildprof.bindir(root, 'next')/('rendezvous-beam-'+digest[:16]);binary.parent.mkdir(parents=True,exist_ok=True)
        if not binary.exists():
            temporary=binary.with_name(binary.name+f'.building-{os.getpid()}')
            subprocess.run([shutil.which('g++') or 'g++','-std=c++17','-O3', *buildprof.EXTRA,'-DNDEBUG',str(source),'-o',str(temporary)],check=True,capture_output=True);temporary.replace(binary)
        _BINARY=binary
    return _BINARY


class FixedTankers:
    """Reusable patrol pricing for a specified tanker trajectory."""

    def __init__(self, board, agents, roads, steps, actions, decoder, service_points):
        self.board, self.agents, self.roads, self.steps = board, agents, roads, steps
        self.decoder = decoder
        self.points = sorted(p for p, s in board.spots.items() if s.stocks > 0)
        self.labels = sorted({board.spots[p].brand for p in self.points})
        self.brand_index = {b: i for i, b in enumerate(self.labels)}
        tanker = simulate_day(board, [agents[j] for j in decoder.tankers], roads,
                              [actions[j] for j in decoder.tankers], steps, capture=True)
        self.occupied = [sorted({a['cell'] for a in frame['agents']}) for frame in tanker.frames]
        counts = Counter(p for row in self.occupied for p in row)
        self.vertices = sorted(set(self.points) | {p for p, _ in counts.most_common(service_points)})
        self.trace_lines = [' '.join(map(str, [len(row), *row])) for row in self.occupied]

    def mask(self, brands):
        return sum(1 << self.brand_index[b] for b in set(brands) if b in self.brand_index)

    def propose(self, i, prizes, outside_brands, *, width, keep):
        board, steps, points, vertices = self.board, self.steps, self.points, self.vertices
        positions = [self.agents[i].pos, *vertices]
        header = [len(points), len(vertices), steps, board.fuel_limit, self.agents[i].fuel,
                  width, keep, 3_000_000, self.mask(self.decoder.brands | outside_brands),
                  self.mask(outside_brands), 0, len(board.cells)]
        lines = [' '.join(map(str, values)) for values in (
            header, prizes, [self.brand_index[board.spots[p].brand] for p in points], points, positions)]
        lines.extend(self.trace_lines)
        matrix = []
        for source in positions:
            row = []
            for target in positions:
                pair = [self.decoder.router.route(source, target, economy=e) for e in (False, True)]
                pair = [route for route in pair if route is not None]
                if len(pair) == 2 and pair[0] == pair[1]:
                    pair.pop()
                row.append(pair)
                values = [len(pair)]
                for route in pair:
                    values.append(len(route.directions))
                    for a, b in zip(route.cells, route.cells[1:]):
                        values.extend([*board.costs(a, self.roads), b])
                lines.append(' '.join(map(str, values)))
            matrix.append(row)
        binary = ensure_native()
        output = subprocess.run([str(binary)], input='\n'.join(lines)+'\n', text=True,
                                capture_output=True, check=True, timeout=12).stdout.splitlines()
        count, cutoff, work, nodes, transfers = map(int, output[0].split())
        if len(output) - 1 != count:
            raise RuntimeError('Incomplete rendezvous routes')
        diagnostic = {'patrol': i, 'work_units': work, 'work_cutoff': bool(cutoff), 'nodes': nodes,
                      'transfer_states': transfers, 'binary': binary.name, 'rejected': 0}
        proposals = []
        for line in output[1:]:
            values = list(map(int, line.split()))
            path = zip(values[6::3], values[7::3], values[8::3])
            commands, previous = [], 0
            for target, mode, wait in path:
                commands.extend(matrix[previous][target + 1][mode].directions)
                if wait:
                    commands.append(-wait)
                previous = target + 1
            proposals.append(commands)
        return proposals, diagnostic


def refine(board, agents, roads, steps, incumbent, decoder, *, width=512, keep=8, service_points=12):
    points = [p for p, spot in board.spots.items() if spot.stocks > 0]
    if not points or not decoder.tankers:
        return incumbent, {'status': 'no pickups or no tanker'}
    if len(points) > 63:
        return incumbent, {'status': 'unsupported dimensions'}
    pricing = FixedTankers(board, agents, roads, steps, incumbent.actions, decoder, service_points)
    best, calls, improvements = incumbent, [], 0
    for i in decoder.patrols:
        actions = [list(row) for row in best.actions]
        others = [j for j in range(len(agents)) if j != i]
        outside = simulate_day(board, [agents[j] for j in others], roads, [actions[j] for j in others], steps)
        prizes = [int(outside.stock[p] > 0) for p in pricing.points]
        proposals, diagnostic = pricing.propose(i, prizes, outside.brands, width=width, keep=keep)
        for commands in proposals:
            proposal = [list(row) for row in actions]
            proposal[i] = commands
            try:
                result = simulate_day(board, agents, roads, proposal, steps, capture=True)
            except InvalidPlan:
                diagnostic['rejected'] += 1
                continue
            candidate = HybridPlan(proposal, result, observed_rendezvous(result, agents))
            result.frames.clear()
            if decoder.key(candidate) > decoder.key(best):
                best, improvements = candidate, improvements + 1
        calls.append(diagnostic)
    return best, {'status': 'new multi-refill patrol routes; fixed tanker; full-fleet checked',
                  'calls': calls, 'improvements': improvements}
