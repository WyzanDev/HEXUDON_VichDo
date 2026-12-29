"""Rollout beam with exact orienteering columns and an ADP value for the day after the probe.

Candidates are ranked by score after the one-day probe plus V = sum over patrols of the single-patrol
orienteering value on the following day, computed from the probe's end positions and the road statuses
that its traffic produces. On Practice maps a day's pickups track this sum within a few parts.
"""
from __future__ import annotations
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
_sys.path.insert(0, str(_Path(__file__).resolve().parent))

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import time

from practice_forecast import RoadForecast
from practice_trajectory import (  # candidate_states replaced below
    ROOT, Metric, State, candidate_states, ensure_ils, ensure_tanker, load_hints, replay, signature,
)
from practice_window import delay, departures
from exactcols import candidate_states  # exact orienteering columns
import os as _os
import subprocess as _subprocess
from hexudon.core.models import Terrain as _Terrain
from hexudon.core.models import Board, Kind
from hexudon.core.simulator import next_roads


def endpoint_key(state):
    return tuple(sorted(a.pos for a in state.agents if a.kind == Kind.PATROL))


def shortlist(ordered, limit):
    """Interleave rankings, preferring different patrol endpoint sets."""
    result, deferred = [], []
    seen, endpoints = set(), set()
    for row in zip(*ordered, strict=True):
        for candidate in row:
            key = signature(candidate)
            if key in seen:
                continue
            seen.add(key)
            endpoint = endpoint_key(candidate)
            if endpoint in endpoints:
                deferred.append(candidate)
                continue
            endpoints.add(endpoint)
            result.append(candidate)
            if len(result) == limit:
                return result
    return result + deferred[:limit - len(result)]


_OPV_NODES = int(_os.environ.get('OPV_NODES', '400000'))
_OPV_WEIGHT = float(_os.environ.get('OPV_WEIGHT', '1.0'))
_OPV_BIN = str(_Path(__file__).resolve().parent / 'native/orienteer_paths')
_OPV_CACHE = {}


def _times(board, roads, src):
    import heapq
    dist = {src: 0}
    queue = [(0, src)]
    while queue:
        d, p = heapq.heappop(queue)
        if d != dist[p]:
            continue
        dt = board.costs(p, roads)[0]
        for _, q in board.neighbors(p):
            if d + dt < dist.get(q, 1 << 30):
                dist[q] = d + dt
                heapq.heappush(queue, (d + dt, q))
    return dist


def patrol_value(board, roads, pos, steps):
    key = pos, steps, tuple(sorted(roads.items()))
    if key not in _OPV_CACHE:
        spots = [p for p, s in board.spots.items() if s.stocks > 0 and p != pos]
        pts = [pos] + spots
        dist = {p: _times(board, roads, p) for p in pts}
        matrix = [[dist[a].get(b, 10**6) if a != b else 0 for b in pts] for a in pts]
        payload = f"{len(pts)} {steps} {1 if pos in board.spots else 0} 0 {_OPV_NODES}\n" + \
            "\n".join(" ".join(map(str, r)) for r in matrix) + "\n"
        out = _subprocess.run([_OPV_BIN], input=payload, text=True, capture_output=True, check=True).stdout
        _OPV_CACHE[key] = max(int(line.split()[1]) for line in out.splitlines())
    return _OPV_CACHE[key]


def day_value(board, state):
    """Sum of single-patrol orienteering values for the next day to be played from `state`."""
    day = len(state.rows)
    if day >= len(board.day_steps):
        return 0
    roads = next_roads(board, state.traffic)
    steps = board.day_steps[day]
    return sum(patrol_value(board, roads, a.pos, steps) for a in state.agents if a.kind == Kind.PATROL)


class RolloutBeam:
    def __init__(self, board, roles, elites, args):
        self.board, self.elites, self.args = board, elites, args
        self.initial = State(board.initial_agents(roles), (), frozenset(), 0, 0, ())
        self.horizon = len(board.day_steps)
        self.anchor = max((archive for _, archive in elites), key=lambda archive: archive[-1].score())
        self.usage = [
            departures(board, self.anchor[d - 1] if d else self.initial, state.rows[d]['actions'])
            for d, state in enumerate(self.anchor)
        ]
        self.metric = Metric(board, {}, {})
        self.points = [p for p, spot in board.spots.items() if spot.stocks > 0]
        self.access = {}

    def terminal_cost(self, pos):
        if pos not in self.access:
            distance = sorted(r.time for p in self.points if (r := self.metric.route(pos, p)) is not None)
            self.access[pos] = sum(distance[:4])
        return self.access[pos]

    def estimate(self, state, day):
        if day + 1 == self.horizon:
            return state.score(), 0, 0
        old = state.traffic[-2] if len(state.traffic) == 2 else Counter()
        recent = state.traffic[-1]
        tomorrow = delay(self.board, old, recent, self.usage[day + 1])
        if day + 2 < self.horizon:
            tomorrow += delay(self.board, self.anchor[day + 1].traffic[-1], recent, self.usage[day + 2]) // 2
        projected = next_roads(self.board, state.traffic)
        congestion = sum(value * value for value in projected.values())
        next_steps = self.board.day_steps[day + 1]
        fuel_debt, access = 0, 0
        for agent in state.agents:
            if agent.kind == Kind.PATROL:
                fuel_debt += max(0, next_steps - agent.fuel)
                access += self.terminal_cost(agent.pos)
        return state.score(), tomorrow + congestion // 3, access + fuel_debt // 4

    def expand(self, state, day, slot, *, probe):
        positions = tuple(a.pos for a in state.agents)
        hints, _ = max(self.elites, key=lambda item: (
            sum(a == b for a, b in zip(item[0][day]['positions'], positions, strict=True)),
            item[1][-1].score(),
        ))
        args = self.args
        forecast = None
        if args.directed_traffic and day + 1 < self.horizon:
            before = state.traffic[-1] if state.traffic else Counter()
            after = self.anchor[day + 1].traffic[-1]
            later = self.usage[day + 2] if day + 2 < self.horizon else Counter()
            forecast = RoadForecast(self.board, next_roads(self.board, state.traffic),
                                    self.anchor[day].traffic[-1], before, after,
                                    self.usage[day + 1], later, scale=args.directed_traffic)
        return candidate_states(self.board, state, day, _Access(self.terminal_cost), hints,
                                seed=args.seed + 1009 * day + 211 * slot + 91 * probe,
                                iterations=args.probe_iterations if probe else args.iterations,
                                combinations=args.probe_combinations if probe else args.combinations,
                                toll=args.toll, forecast=forecast)

    def search(self):
        beam = [self.initial]
        cached = []
        history = []
        for day in range(self.horizon):
            expanded = [*cached, *(archive[day] for _, archive in self.elites)]
            for j, state in enumerate(beam):
                expanded.extend(self.expand(state, day, j, probe=False))
            if day + 1 == self.horizon:
                return max(expanded, key=State.score), history
            scores = {id(state): self.estimate(state, day) for state in expanded}

            def rank(state, traffic_weight, position_weight):
                score, traffic, access = scores[id(state)]
                brands, types, portions = score
                return brands, types, 40 * portions - traffic_weight * traffic - position_weight * access, portions

            orders = [
                sorted(expanded, key=lambda state: rank(state, t, p), reverse=True)
                for t, p in ((1, 1), (2, 1), (1, 3), (0, 0))
            ]
            candidates = shortlist(orders, self.args.probes)
            probes = {}
            for j, candidate in enumerate(candidates):
                options = self.expand(candidate, day + 1, j, probe=True)
                if options:
                    probes[id(candidate)] = max(options, key=State.score)
            # An incumbent successor is available for any elite candidate.
            for _, archive in self.elites:
                state, next_state = archive[day:day + 2]
                if id(state) in probes and next_state.score() > probes[id(state)].score():
                    probes[id(state)] = next_state

            values = {key: day_value(self.board, next_state) for key, next_state in probes.items()}

            def forecast(state):
                next_state = probes.get(id(state))
                if next_state is None:
                    return (-1, -1, -1), rank(state, 1, 1)
                brands, types, portions = next_state.score()
                return (brands, types, portions + _OPV_WEIGHT * values[id(state)]), rank(state, 1, 1)

            ranked = sorted(candidates, key=forecast, reverse=True)
            beam = shortlist([ranked], self.args.width)
            cached = [probes[id(state)] for state in beam if id(state) in probes]
            print(day, 'expanded', len(expanded), 'rollouts', len(probes),
                  'retained', [s.score() for s in beam],
                  'next', [s.score() for s in cached], flush=True)
            history.append({'day': day, 'expanded': len(expanded), 'rollouts': len(probes),
                            'retained': [list(s.score()) for s in beam],
                            'next': [list(s.score()) for s in cached]})
        raise ValueError('Empty practice match')


class _Access:
    def __init__(self, cost):
        self.cost = cost

    def __getitem__(self, pos):
        return self.cost(pos)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture', type=Path, required=True)
    parser.add_argument('--warm-run', type=Path, action='append', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--width', type=int, default=8)
    parser.add_argument('--probes', type=int, default=16)
    parser.add_argument('--iterations', type=int, default=105)
    parser.add_argument('--combinations', type=int, default=14)
    parser.add_argument('--probe-iterations', type=int, default=28)
    parser.add_argument('--probe-combinations', type=int, default=7)
    parser.add_argument('--toll', type=int, default=5)
    parser.add_argument('--directed-traffic', type=int, default=0,
                        help='Add a road metric priced by the next two days of the best saved trajectory')
    parser.add_argument('--seed', type=int, default=20261127)
    args = parser.parse_args()
    if min(args.width, args.iterations, args.combinations, args.probe_iterations,
           args.probe_combinations) < 1 or args.probes < args.width or min(args.toll, args.seed,
                                                                          args.directed_traffic) < 0:
        parser.error('Invalid search budget')
    fixture = args.fixture.read_bytes()
    digest = hashlib.sha256(fixture).hexdigest()
    config = json.loads(fixture)
    board = Board.from_json(config)
    if board.players != 1:
        parser.error('This experiment requires a single-team Practice board')
    elites, seen = [], set()
    roles = None
    for path in args.warm_run:
        match = json.loads(path.read_text())
        if match.get('fixture_sha256', digest) != digest or match.get('config', config) != config:
            parser.error('Warm run belongs to a different fixture')
        kinds = match.get('agent_types') or match['roles']
        if roles is None:
            roles = kinds
        if kinds != roles or roles.count(Kind.REFUEL) != 1 or not 1 <= roles.count(Kind.PATROL) <= 6:
            parser.error('Warm runs must share agent roles and one tanker')
        hints, archive = load_hints(board, roles, match)
        key = tuple(tuple(tuple(row) for row in hint['actions']) for hint in hints)
        if key not in seen:
            seen.add(key)
            elites.append((hints, archive))
    ensure_ils()
    ensure_tanker()
    start = time.perf_counter()
    beam = RolloutBeam(board, roles, elites, args)
    best, history = beam.search()
    score = list(best.score())
    proof = replay(config, best.rows, roles, final=score, full_record=False)
    sources = ['experiments/goal3/rollout_adp.py', 'experiments/goal3/rollout_exact.py', 'experiments/goal3/exactcols.py', 'experiments/goal3/native/orienteer_paths.cpp', 'experiments/legacy/practice_trajectory.py',
               'experiments/legacy/practice_window.py', 'hexudon/tanker_timeline.py',
               'hexudon/native/src/tanker_timeline.cpp', 'hexudon/native/src/patrol_ils.cpp']
    if args.directed_traffic:
        sources.extend(('experiments/legacy/practice_forecast.py', 'experiments/legacy/practice_traffic.py'))
    payload = {
        'fixture': str(args.fixture), 'fixture_sha256': digest, 'warm_runs': list(map(str, args.warm_run)),
        'roles': roles, 'baseline_score': list(beam.anchor[-1].score()), 'score': score,
        'parameters': {k: getattr(args, k) for k in ('width', 'probes', 'iterations', 'combinations',
                                                     'probe_iterations', 'probe_combinations', 'seed', 'toll',
                                                     'directed_traffic')},
        'source_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in sources},
        'elapsed_seconds': time.perf_counter() - start, 'beam': history,
        'rows': best.rows, 'replay': proof,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + '\n')
    print('verified', score, proof, flush=True)


if __name__ == '__main__':
    main()
