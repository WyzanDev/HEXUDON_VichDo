"""Schedule a tanker for fixed patrol movements on a time-expanded grid."""
from __future__ import annotations
from . import buildprof

import hashlib
from collections import Counter
import os
from pathlib import Path
import subprocess

from .models import Kind, Terrain
from .simulator import InvalidPlan, next_roads, simulate_day

_BINARY = None


def ensure_native():
    global _BINARY
    if _BINARY is None:
        root = Path(__file__).resolve().parents[1]
        source = buildprof.src(root, 'tanker_timeline.cpp')
        digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
        binary = buildprof.bindir(root, 'next') / ('tanker-timeline-' + digest)
        binary.parent.mkdir(parents=True, exist_ok=True)
        if not binary.exists():
            temporary = binary.with_name(binary.name + f'.building-{os.getpid()}')
            subprocess.run(['g++', '-std=c++17', '-O3', *buildprof.EXTRA, str(source), '-o', str(temporary)],
                           check=True, capture_output=True)
            temporary.replace(binary)
        _BINARY = binary
    return _BINARY


def movement_timeline(board, roads, agent, commands, steps):
    """Positions, fuel spent, and fuel required before each integer frame."""
    pos, time, fuel = agent.pos, 0, 0
    cells, spent, needed = [pos], [0], [0]
    for command in commands:
        if command < 0:
            dest, duration, cost = pos, -command, 0
        else:
            dest = board.neighbor(pos, command)
            if dest is None:
                raise InvalidPlan('illegal movement in fixed patrol route')
            duration, cost = board.costs(pos, roads)
        time += duration
        if time > steps:
            raise InvalidPlan('fixed patrol route crosses the day boundary')
        cells.extend([pos] * (duration - 1))
        cells.append(dest)
        needed.extend([fuel + cost] * duration)
        spent.extend([fuel] * (duration - 1))
        fuel += cost
        spent.append(fuel)
        pos = dest
    cells.extend([pos] * (steps - time))
    spent.extend([fuel] * (steps - time))
    needed.extend([fuel] * (steps - time))
    return cells, spent, needed


def _build_grid(board, roads, penalties):
    grid = []
    for pos, terrain in enumerate(board.cells):
        if terrain == Terrain.POND:
            grid.append('0 0 -1 -1 -1 -1 -1 -1')
            continue
        neighbors = dict(board.neighbors(pos))
        duration = board.costs(pos, roads)[0]
        grid.append(' '.join(map(str, [duration, penalties.get(pos, 0),
                                       *(neighbors.get(i, -1) for i in range(6))])))
    return grid


# Stage 1a (p3hc): the grid text is a pure function of (board, roads, penalties); TankerScheduler never mutates it.
# HEXUDON_GRID_MEMO=0 restores the old path; HEXUDON_P3C_VERIFY=1 rebuilds on every hit and asserts equality.
_GRID_MEMO_ON = os.environ.get('HEXUDON_GRID_MEMO', '1') != '0'
_VERIFY = os.environ.get('HEXUDON_P3C_VERIFY') == '1'
_GRIDS = {}


def _grid_for(board, roads, penalties):
    if not _GRID_MEMO_ON:
        return _build_grid(board, roads, penalties)
    key = (id(board), tuple(sorted(roads.items())), tuple(sorted(penalties.items())))
    found = _GRIDS.get(key)
    if os.environ.get('HEXUDON_P3C_STATS'):
        with open(os.environ['HEXUDON_P3C_STATS'], 'a') as handle:
            handle.write('{"k": "grid", "pid": %d, "hit": %s}\n' % (os.getpid(), 'true' if found is not None and found[0] is board else 'false'))
    if found is not None and found[0] is board:
        if _VERIFY:
            rebuilt = tuple(_build_grid(board, roads, penalties))
            if rebuilt != found[1]:
                log = os.environ.get('HEXUDON_P3C_VERIFY_LOG')
                if log:
                    bad = [(i, a, b) for i, (a, b) in enumerate(zip(rebuilt, found[1])) if a != b][:3]
                    with open(log, 'a') as handle:
                        handle.write(f'{os.getpid()} grid mismatch {bad} {sorted(penalties.items())[:5]}\n')
                raise AssertionError('tanker grid memo mismatch')
        return found[1]
    grid = tuple(_build_grid(board, roads, penalties))
    if len(_GRIDS) >= 64:
        _GRIDS.clear()
    _GRIDS[key] = (board, grid)
    return grid


class TankerScheduler:
    def __init__(self, board, roads, steps, penalties):
        self.board, self.roads, self.steps = board, roads, steps
        self.grid = _grid_for(board, roads, penalties)

    def plan(self, agents, actions, *, target_fuel, fuel_weight=2, validate=True, end_pos=None,
             floor=0, floor_weight=0):
        # goal7 research: with floor_weight > 0 each fuel unit below `floor` is worth floor_weight extra.
        def worth(fuel):
            return min(fuel, target_fuel) + floor_weight * min(fuel, floor)
        tankers = [i for i, agent in enumerate(agents) if agent.kind == Kind.REFUEL]
        patrols = [i for i, agent in enumerate(agents) if agent.kind == Kind.PATROL]
        if len(tankers) != 1 or not 1 <= len(patrols) <= 6:
            return None
        index = tankers[0]
        mandatory, contacts = 0, []
        for k, i in enumerate(patrols):
            agent = agents[i]
            cells, spent, needed = movement_timeline(self.board, self.roads, agent, actions[i], self.steps)
            capacity = self.board.fuel_limit
            total = spent[-1]
            if total > agent.fuel:
                mandatory |= 1 << k
            base = max(0, min(target_fuel, agent.fuel - total))
            for t, (cell, use, need) in enumerate(zip(cells, spent, needed, strict=True)):
                remaining = total - use
                if need <= agent.fuel and remaining <= capacity:
                    gain = worth(capacity - remaining) - worth(base)
                    if gain > 0 or mandatory & (1 << k):
                        contacts.append(f'{t} {cell} {k} {max(0, gain) * fuel_weight}')
        header = f'{len(self.grid)} {self.steps} {agents[index].pos} {len(patrols)} {mandatory} {len(contacts)}'
        rows = [header, *self.grid, *contacts]
        if end_pos is not None:
            rows.append(str(end_pos))
        completed = subprocess.run([str(ensure_native())], input='\n'.join(rows)+'\n',
                                   capture_output=True, text=True, check=True, timeout=5)
        if completed.stdout.strip() == 'none':
            return None
        commands = []
        for command in map(int, completed.stdout.split()):
            if command == -1 and commands and commands[-1] < 0:
                commands[-1] -= 1
            else:
                commands.append(command)
        planned = list(actions)
        planned[index] = commands
        if validate:
            try:
                simulate_day(self.board, agents, self.roads, planned, self.steps)
            except InvalidPlan:
                return None
        return planned


def refine(board, agents, roads, steps, incumbent, *, history, next_steps):
    """Compare a new tanker schedule using next-day fuel and congestion."""
    from .hybrid import HybridPlan
    from .route_master import observed_rendezvous

    recent = history[-1] if history else Counter()
    penalties = {p: 1 + int(recent.get(p, 0) >= board.busy_threshold - 2)
                 + int(recent.get(p, 0) >= board.jammed_threshold - 2) for p in roads}
    target = min(board.fuel_limit, next_steps * 6 // 5)
    scheduler = TankerScheduler(board, roads, steps, penalties)
    try:
        actions = scheduler.plan(agents, incumbent.actions, target_fuel=target, validate=False)
    except subprocess.TimeoutExpired:
        return incumbent, {'status': 'tanker timeline timeout'}
    if actions is None or actions == incumbent.actions:
        return incumbent, {'status': 'no alternate schedule'}
    try:
        result = simulate_day(board, agents, roads, actions, steps, capture=True)
    except InvalidPlan:
        return incumbent, {'status': 'alternate failed fleet replay'}

    def value(day):
        fuel = sum(min(target, a.fuel) for a in day.agents if a.kind == Kind.PATROL)
        tomorrow = next_roads(board, [recent, day.traffic])
        return 2 * fuel - 4 * sum(status * status for status in tomorrow.values())

    if (result.brands, result.servings) != (incumbent.result.brands, incumbent.result.servings):
        return incumbent, {'status': 'alternate changed current score'}
    before, after = value(incumbent.result), value(result)
    info = {'status': 'checked', 'before': before, 'after': after, 'selected': after > before}
    if after <= before:
        return incumbent, info
    meetings = observed_rendezvous(result, agents)
    result.frames.clear()
    return HybridPlan(actions, result, meetings), info
