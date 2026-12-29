"""Bounded route-pool recombination under a fixed tanker trajectory.

Full fleet scoring is checked by the existing simulator before use. This module
does not run future days or read benchmark/reference answers.
"""
from __future__ import annotations
from . import buildprof

import hashlib
from pathlib import Path
import shutil
import subprocess
import os

from .models import Kind
from . import simulator as _simulator
from .simulator import FixedTankerReplay, InvalidPlan, simulate_day


_NATIVE_BINARY = None


def ensure_native():
    global _NATIVE_BINARY
    # Keep one native implementation throughout a process/match, even if the
    # workspace source is edited while an experiment is running.
    if _NATIVE_BINARY is not None:
        return _NATIVE_BINARY
    root = Path(__file__).resolve().parents[1]
    source = buildprof.src(root, 'route_master.cpp')
    sha = hashlib.sha256(source.read_bytes()).hexdigest()
    folder = buildprof.bindir(root, 'v3')
    folder.mkdir(parents=True, exist_ok=True)
    binary = folder / ('route-master-' + sha[:16])
    if not binary.exists():
        compiler = shutil.which('g++')
        if compiler is None:
            raise RuntimeError('g++ is required for the experimental route master')
        temporary = folder / (binary.name + f'.building-{os.getpid()}')
        subprocess.run([compiler, '-std=c++17', '-O3', *buildprof.EXTRA, '-DNDEBUG', str(source), '-o', str(temporary)],
                       check=True, capture_output=True, text=True)
        temporary.replace(binary)
    _NATIVE_BINARY = binary
    return binary


def select_routes(stocks, point_brands, pools, previous_brands, *, outside_previous=0,
                  node_limit=500_000, work_limit=120_000_000, binary=None, terminal=False):
    """Solve the restricted integer master; returns a bound-status certificate.

    Each column contains a unique list of visited point indices and end fuel.
    The first column of each pool is a feasible incumbent selection.
    """
    if not pools or any(not pool for pool in pools):
        raise ValueError('One nonempty pool is required per patrol')
    if type(node_limit) is not int or node_limit < 1:
        raise ValueError('node_limit must be a positive integer')
    if type(work_limit) is not int or work_limit < 1:
        raise ValueError('work_limit must be a positive integer')
    if len(previous_brands) > 63:
        raise ValueError('Prototype native master supports at most 63 brands')
    binary = binary or ensure_native()
    lines = [f'{len(pools)} {len(stocks)} {len(previous_brands)} {outside_previous} {node_limit} {work_limit} {int(terminal)}',
             ' '.join(map(str, stocks)), ' '.join(map(str, point_brands)),
             ' '.join(str(int(value)) for value in previous_brands)]
    for pool in pools:
        lines.append(str(len(pool)))
        for route in pool:
            points = route['points']
            if len(set(points)) != len(points):
                raise ValueError('A patrol column cannot repeat a pickup location')
            costs = [route['local'], *route['access']] if terminal else []
            lines.append(' '.join(map(str, [route['fuel'], len(points), *costs, *points])))
    completed = subprocess.run([str(binary)], input='\n'.join(lines) + '\n', text=True,
                               capture_output=True, check=True, timeout=8)
    output = completed.stdout.splitlines()
    score = list(map(int, output[0].split()))
    selected = list(map(int, output[1].split()))
    nodes, optimal, work = map(int, output[2].split())
    if len(score) != (5 if terminal else 4) or len(selected) != len(pools):
        raise RuntimeError('Invalid native master response')
    if any(not 0 <= index < len(pool) for index, pool in zip(selected, pools)):
        raise RuntimeError('Native master selected a nonexistent route')
    return {'score': score, 'selected': selected, 'nodes': nodes,
            'work_units': work, 'work_limit': work_limit,
            'optimal_within_retained_pool': bool(optimal), 'binary': binary.name}


def recombine(board, agents, roads, steps, incumbent, plans, previous_brands, *,
              max_columns=48, node_limit=500_000, work_limit=120_000_000, binary=None,
              terminal_decoder=None):
    tankers = [i for i, a in enumerate(agents) if a.kind == Kind.REFUEL]
    patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
    if not patrols:
        return None, {'status': 'no patrols'}
    points = sorted(board.spots)
    index = {p: j for j, p in enumerate(points)}
    labels = sorted({s.brand for s in board.spots.values()})
    if len(labels) > 63:
        return None, {'status': 'unsupported brand count; incumbent retained'}
    brand_index = {label: j for j, label in enumerate(labels)}
    tanker_actions = [incumbent.actions[i] for i in tankers]
    replay = FixedTankerReplay(board, roads, [agents[j] for j in tankers], tanker_actions, steps)
    pools, rejected, raw_count = [], 0, 0
    for i in patrols:
        actions_pool = {}
        for plan in [incumbent, *plans]:
            commands = plan.actions[i]
            signature = tuple(commands)
            if signature not in actions_pool:
                actions_pool[signature] = commands
        raw_count += len(actions_pool)
        columns = []
        for commands in actions_pool.values():
            try:
                end_agent, pickups = replay.patrol(agents[i], commands)
            except InvalidPlan:
                rejected += 1
                continue
            visited = sorted(index[p] for p in pickups if board.spots[p].stocks > 0)
            column = {'points': visited, 'fuel': end_agent.fuel, 'actions': commands}
            if terminal_decoder is not None:
                local, access = terminal_decoder.access(end_agent)
                column.update(local=local, access=[access.get(label, 10_000) for label in labels],
                              end_pos=end_agent.pos)
            columns.append(column)
        if not columns:
            raise RuntimeError('The incumbent patrol route failed its fixed-tanker check')
        # Keep the incumbent and spread the remaining quota across distinct
        # pickup sets; a pool cap is a heuristic restriction, not dominance.
        first, rest = columns[0], columns[1:]
        rest.sort(key=lambda c: (len(c['points']), -c.get('local', 0), c['fuel'], tuple(c['points'])), reverse=True)
        first_signature = (tuple(first['points']), first['end_pos'], first['fuel']) if terminal_decoder else tuple(first['points'])
        diverse, repeated, seen = [], [], {first_signature}
        for column in rest:
            signature = (tuple(column['points']), column['end_pos'], column['fuel']) if terminal_decoder else tuple(column['points'])
            if signature in seen:
                repeated.append(column)
            else:
                seen.add(signature)
                diverse.append(column)
        retained = [first, *(diverse + repeated)[:max(0, max_columns - 1)]]
        pools.append(retained)
    result = select_routes([board.spots[p].stocks for p in points],
                           [brand_index[board.spots[p].brand] for p in points], pools,
                           [label in previous_brands for label in labels],
                           outside_previous=len(set(previous_brands) - set(labels)),
                           node_limit=node_limit, work_limit=work_limit, binary=binary,
                           terminal=terminal_decoder is not None)
    actions = [list(row) for row in incumbent.actions]
    for i, pool, selected in zip(patrols, pools, result['selected']):
        actions[i] = list(pool[selected]['actions'])
    checked = simulate_day(board, agents, roads, actions, steps, capture=True)
    actual = [len(set(previous_brands) | checked.brands), len(checked.brands), checked.servings,
              sum(a.fuel for a in checked.agents if a.kind == Kind.PATROL)]
    if terminal_decoder is not None:
        access = [terminal_decoder.access(a) for a in checked.agents if a.kind == Kind.PATROL]
        cost = sum(local for local, _ in access)
        cost += 2*sum(min(b.get(label, 10_000) for _, b in access) for label in labels)
        actual.insert(3, -cost)
    if actual != result['score']:
        raise RuntimeError(f'Route master disagrees with simulator: {result["score"]} vs {actual}')
    meetings = observed_rendezvous(checked, agents)
    checked.drop_frames()
    result.update({'status': 'checked by full simulator', 'raw_columns': raw_count,
                   'invalid_columns': rejected, 'retained_columns': [len(p) for p in pools]})
    return (actions, checked, meetings), result


def observed_rendezvous(checked, agents):
    """Report actual co-location spans rather than stale planned appointments."""
    fast = getattr(checked, 'meetings_for', None)
    if fast is not None:  # x6 S1: native trace result that still has its frames pending
        meetings = fast(agents)
        if meetings is not None:
            if _simulator._SIM_VERIFY:
                _simulator._verify_meetings(checked, agents, meetings)
            return meetings
    return _observed_rendezvous_reference(checked, agents)


def _observed_rendezvous_reference(checked, agents):
    patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
    tankers = [i for i, a in enumerate(agents) if a.kind == Kind.REFUEL]
    meetings, active = [], {}
    for frame in checked.frames:
        present = set()
        for i in patrols:
            for j in tankers:
                pos = frame['agents'][i]['cell']
                if pos == frame['agents'][j]['cell']:
                    key = i, j, pos
                    present.add(key)
                    if key not in active:
                        meetings.append({'patrol': i, 'refueler': j, 'pos': pos,
                                         'step': frame['step'], 'end_step': frame['step'],
                                         'source': 'observed_simulator_co_location'})
                        active[key] = meetings[-1]
                    else:
                        active[key]['end_step'] = frame['step']
        active = {key: value for key, value in active.items() if key in present}
    return meetings
