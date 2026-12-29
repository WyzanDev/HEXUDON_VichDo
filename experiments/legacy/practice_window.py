"""Improve a complete Practice trajectory by repairing the suffix after local route changes."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import time

from practice_trajectory import (
    Metric, State, build_matrix, extend, load_hints, movement_timeline, replay,
    ROOT, ensure_ils, ensure_tanker,
)
from hexudon.core.models import Board, Kind
from hexudon.core.simulator import InvalidPlan, next_roads
from hexudon.tanker.tanker_timeline import TankerScheduler


def route_proposals(metric, points, point_index, matrices, brand_row, agent, endpoint, order,
                    steps, fuel_limit, iterations, seed):
    masks = {p: 1 << i for p, i in point_index.items()}
    source_routes, source_row = build_matrix(metric, points, masks, steps, agent.pos)
    terminals = [metric.route(p, endpoint) for p in (*points, agent.pos)] if endpoint is not None else []
    tail_row = ' '.join(
        f'{r.time} {r.fuel} {sum(masks.get(p, 0) for p in set(r.cells))}'
        if r is not None else f'{steps + 1} 0 0' for r in terminals
    )
    targets = [point_index[p] for p in order if p in point_index]
    all_points = (1 << len(points)) - 1
    header = [len(points), steps, min(steps * 2, max(agent.fuel, fuel_limit)), iterations, 14, 1,
              masks.get(agent.pos, 0), all_points, all_points, all_points, seed, len(targets)]
    payload = '\n'.join([
        ' '.join(map(str, header)), brand_row, *(row for _, row in matrices), source_row,
        ' '.join(map(str, targets)), tail_row,
    ]) + '\n'
    completed = subprocess.run([str(ensure_ils())], input=payload, text=True,
                               capture_output=True, check=True, timeout=5)
    for row in completed.stdout.splitlines():
        size, *path = map(int, row.split())
        if len(path) != size or any(not 0 <= target < len(points) for target in path):
            raise RuntimeError('Invalid native ILS proposal')
        commands = []
        routes, last = source_routes, len(points)
        for target in path:
            commands.extend(routes[target].directions)
            routes, last = matrices[target][0], target
        if terminals:
            commands.extend(terminals[last].directions)
        yield commands


def departures(board, state, actions):
    counts = Counter()
    for agent, commands in zip(state.agents, actions, strict=True):
        if agent.kind != Kind.PATROL:
            continue
        pos = agent.pos
        for command in commands:
            if command >= 0:
                counts[pos] += 1
                pos = board.neighbor(pos, command)
    return counts


def forecast(board, archive, day):
    return [
        (archive[future - 1].traffic, departures(board, archive[future - 1],
                                                 archive[future].rows[future]['actions']))
        for future in range(day + 1, min(day + 3, len(archive)))
    ]


def status(board, total):
    return 2 if total >= board.jammed_threshold else int(total >= board.busy_threshold)


def delay(board, recent, own, uses):
    # Departure times on roads of status 0, 1 and 2 are 1, 2 and 4.
    return sum(uses[p] * ((1 << status(board, count)) - 1)
               for p, count in (recent + own).items() if uses[p])


def traffic_tolls(board, start, own, following, roads, scale):
    if not scale:
        return {}
    recent = start.traffic[-1] if start.traffic else Counter()
    tomorrow = following[0][1] if following else Counter()
    day_after, second = following[1] if len(following) == 2 else ((Counter(),), Counter())
    prices = {}
    for p in roads:
        # Focus on roads used by the archived continuation. Include currently
        # quiet roads near a threshold so detours do not just shift the jam.
        weight = 0
        for load, use in ((recent[p] + own[p], tomorrow[p]),
                          (day_after[-1][p] + own[p], second[p])):
            if use and (status(board, max(0, load - 4)) < status(board, load + 2)):
                weight += min(use, 8)
        if weight:
            prices[p] = scale * weight
    return prices


def shorten(board, roads, agent, commands, steps, endpoint, metric):
    moves = [command for command in commands if command >= 0]
    try:
        movement_timeline(board, roads, agent, moves, steps)
    except InvalidPlan:
        pass
    else:
        return moves

    pos = agent.pos
    waypoints = {}
    for command in moves:
        pos = board.neighbor(pos, command)
        if pos in board.spots and pos not in (agent.pos, endpoint):
            waypoints[pos] = None
    order = [agent.pos, *waypoints, endpoint]
    while True:
        legs = [metric.route(a, b) for a, b in zip(order, order[1:])]
        if any(route is None for route in legs):
            return None
        if sum(route.time for route in legs) <= steps:
            return [cmd for route in legs for cmd in route.directions]
        if len(order) <= 2:
            return None
        # Drop the waypoint that gives back the most time. Fleet replay will
        # check whether the resulting loss is worthwhile over the full match.
        drop = max(range(1, len(order) - 1),
                   key=lambda j: legs[j - 1].time + legs[j].time -
                   metric.route(order[j - 1], order[j + 1]).time)
        order.pop(drop)


def stitch(board, roads, agent, old_start, commands, steps, metric, covered):
    """Reconnect to an early command boundary on the original next-day route."""
    moves = [cmd for cmd in commands if cmd >= 0]
    positions = [old_start]
    for cmd in moves:
        positions.append(board.neighbor(positions[-1], cmd))
    suffix_time = [0] * len(positions)
    suffix_fuel = [0] * len(positions)
    suffix_spots = [frozenset()] * len(positions)
    spots = {p for p, spot in board.spots.items() if spot.stocks > 0}
    for j in reversed(range(len(positions))):
        pos = positions[j]
        if j + 1 < len(positions):
            dt, df = board.costs(pos, roads)
            suffix_time[j] = dt + suffix_time[j + 1]
            suffix_fuel[j] = df + suffix_fuel[j + 1]
            suffix_spots[j] = suffix_spots[j + 1]
        if pos in spots:
            suffix_spots[j] |= {pos}
    options = {}
    for j in range(min(len(positions), 27)):
        bridge = metric.route(agent.pos, positions[j])
        if bridge is None or bridge.time + suffix_time[j] > steps:
            continue
        pickups = suffix_spots[j] | (spots & set(bridge.cells))
        brands = {board.spots[p].brand for p in pickups}
        used = bridge.fuel + suffix_fuel[j]
        route = (*bridge.directions, *moves[j:])
        options[route] = (len(covered | brands), len(pickups), used <= agent.fuel,
                          -(bridge.time + suffix_time[j]), -used)
    return [list(route) for route in sorted(options, key=options.get, reverse=True)[:4]]


def position_distance(board, source, target):
    a, b = divmod(source, board.width)
    c, d = divmod(target, board.width)
    dx = (b - (a + 1) // 2) - (d - (c + 1) // 2)
    dy = a - c
    return max(abs(dx), abs(dy), abs(dx + dy))


class WindowSearch:
    def __init__(self, board, *, iterations, proposals, scale, seed, handoff):
        self.board, self.handoff = board, handoff
        self.iterations, self.proposals, self.scale, self.seed = iterations, proposals, scale, seed
        self.points = sorted(p for p, spot in board.spots.items() if spot.stocks > 0)
        self.point_index = {p: j for j, p in enumerate(self.points)}
        brands = sorted({board.spots[p].brand for p in self.points})
        self.brand_row = ' '.join(str(1 << brands.index(board.spots[p].brand)) for p in self.points)
        self.masks = {p: 1 << j for p, j in self.point_index.items()}
        self.stats = Counter()

    def reschedule(self, state, roads, actions, day, endpoint, prices):
        next_steps = self.board.day_steps[day + 1] if day + 1 < len(self.board.day_steps) else 0
        scheduler = TankerScheduler(self.board, roads, self.board.day_steps[day], prices)
        try:
            self.stats['tanker_calls'] += 1
            updated = scheduler.plan(state.agents, actions, target_fuel=next_steps * 6 // 5,
                                     end_pos=endpoint, validate=False)
        except (InvalidPlan, subprocess.TimeoutExpired):
            return None
        return extend(self.board, state, updated, day, roads=roads) if updated is not None else None

    def repair(self, state, previous, reference, day, tanker):
        roads = next_roads(self.board, state.traffic)
        steps = self.board.day_steps[day]
        actions = reference.rows[day]['actions']
        moved = [i for i, (a, b) in enumerate(zip(state.agents, previous.agents, strict=True))
                 if a.pos != b.pos]
        if not moved:
            raw = extend(self.board, state, actions, day, roads=roads)
            if raw is not None:
                return raw
        self.stats['suffix_repairs'] += 1
        metric = Metric(self.board, roads, {})
        repaired = list(actions)
        covered = set()
        for i, agent in enumerate(state.agents):
            if i in moved:
                continue
            try:
                cells = movement_timeline(self.board, roads, agent, actions[i], steps)[0]
            except InvalidPlan:
                commands = shorten(self.board, roads, agent, actions[i], steps,
                                   reference.agents[i].pos, metric)
                if commands is None:
                    return None
                repaired[i] = commands
                cells = movement_timeline(self.board, roads, agent, commands, steps)[0]
            if moved and agent.kind == Kind.PATROL:
                covered.update(self.board.spots[p].brand for p in set(cells[1:]) & self.board.spots.keys()
                               if self.board.spots[p].stocks > 0)

        alternatives = [repaired]
        if moved:
            i, = moved
            options = stitch(self.board, roads, state.agents[i], previous.agents[i].pos, actions[i],
                             steps, metric, covered)
            alternatives = []
            for commands in options:
                proposal = list(repaired)
                proposal[i] = commands
                alternatives.append(proposal)
        best = None
        for proposal in alternatives:
            updated = extend(self.board, state, proposal, day, roads=roads)
            if updated is not None and (best is None or updated.score() > best.score()):
                best = updated
        if best is not None or not alternatives:
            return best
        self.stats['suffix_tanker_repairs'] += 1
        return self.reschedule(state, roads, alternatives[0], day, reference.agents[tanker].pos, {})

    def continuation(self, candidate, archive, day, tanker):
        timeline = [*archive[:day], candidate]
        for future in range(day + 1, len(archive)):
            updated = self.repair(timeline[-1], archive[future - 1], archive[future], future, tanker)
            if updated is None:
                return None
            timeline.append(updated)
        return timeline

    def improve_day(self, initial, archive, day, tanker, pass_number):
        before = archive[day - 1] if day else initial
        steps = self.board.day_steps[day]
        roads = next_roads(self.board, before.traffic)
        own = archive[day].traffic[-1]
        following = forecast(self.board, archive, day)
        prices = traffic_tolls(self.board, before, own, following, roads, self.scale)
        metrics = [Metric(self.board, roads, {})]
        if prices:
            metrics.append(Metric(self.board, roads, prices))
        matrices = [[build_matrix(metric, self.points, self.masks, steps, p) for p in self.points]
                    for metric in metrics]
        seed = self.seed + 1009 * pass_number + 101 * day

        def estimate(candidate):
            recent = before.traffic[-1] if before.traffic else Counter()
            cost = 0
            if following:
                cost += delay(self.board, recent, candidate.traffic[-1], following[0][1])
            if len(following) == 2:
                cost += delay(self.board, following[1][0][-1], candidate.traffic[-1], following[1][1])
            fuel = sum(min(steps, a.fuel) for a in candidate.agents if a.kind == Kind.PATROL)
            brands, types, portions = candidate.score()
            if self.handoff and following:
                cost += 4 * sum(position_distance(self.board, a.pos, b.pos)
                                for a, b in zip(candidate.agents, archive[day].agents, strict=True))
            return brands, types, 32 * portions - cost, portions, fuel

        for i, agent in enumerate(before.agents):
            row = archive[day].rows[day]
            actions = row['actions']
            end = archive[day].agents[i].pos
            alternatives = []
            if i == tanker:
                refueled = self.reschedule(before, roads, actions, day, end, prices)
                if refueled and refueled.rows[day]['actions'] != actions:
                    alternatives.append(refueled)
            else:
                cells = movement_timeline(self.board, roads, agent, actions[i], steps)[0]
                order = list(dict.fromkeys(p for p in cells if p in self.point_index))
                seen = {tuple(actions[i])}
                missing_fuel = []
                for k, metric in enumerate(metrics):
                    for commands in route_proposals(metric, self.points, self.point_index, matrices[k],
                                                    self.brand_row, agent, None if self.handoff else end, order, steps,
                                                    self.board.fuel_limit, self.iterations,
                                                    seed + 13 * i + 17 * k):
                        key = tuple(commands)
                        if key in seen:
                            continue
                        seen.add(key)
                        proposal = list(actions)
                        proposal[i] = commands
                        updated = extend(self.board, before, proposal, day, roads=roads)
                        self.stats['route_proposals'] += 1
                        if updated is not None:
                            alternatives.append(updated)
                        else:
                            missing_fuel.append(proposal)
                for proposal in missing_fuel[:2]:
                    updated = self.reschedule(before, roads, proposal, day, archive[day].agents[tanker].pos,
                                              prices)
                    if updated is not None:
                        alternatives.append(updated)

            best = archive
            ranked = sorted(alternatives, key=estimate, reverse=True)
            if self.handoff and following:
                unique, deferred = {}, []
                for updated in ranked:
                    endpoint = updated.agents[i].pos
                    if endpoint in unique:
                        deferred.append(updated)
                    else:
                        unique[endpoint] = updated
                ranked = [*unique.values(), *deferred]
            for updated in ranked[:self.proposals]:
                self.stats['continuations'] += 1
                trial = self.continuation(updated, archive, day, tanker)
                if trial is not None and trial[-1].score() > best[-1].score():
                    best = trial
            if best is not archive:
                self.stats['accepted'] += 1
                print('improved', pass_number, day, i, archive[-1].score(), best[-1].score(), flush=True)
                archive = best
        return archive

    def run(self, roles, archive, passes):
        tanker, = (i for i, kind in enumerate(roles) if kind == Kind.REFUEL)
        initial = State(self.board.initial_agents(roles), (), frozenset(), 0, 0, ())
        for pass_number in range(passes):
            baseline = archive[-1].score()
            for day in reversed(range(len(self.board.day_steps))):
                archive = self.improve_day(initial, archive, day, tanker, pass_number)
                print('day', pass_number, day, archive[-1].score(), flush=True)
            if archive[-1].score() == baseline:
                break
        return archive[-1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture', type=Path, required=True)
    parser.add_argument('--warm-run', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--iterations', type=int, default=90)
    parser.add_argument('--proposals', type=int, default=8, help='Full continuation evaluations per vehicle')
    parser.add_argument('--scale', type=int, default=2, help='Multiplier for continuation road tolls')
    parser.add_argument('--passes', type=int, default=2)
    parser.add_argument('--seed', type=int, default=20261115)
    parser.add_argument('--handoff', action='store_true', help='Allow a new endpoint and reconnect on the next day')
    args = parser.parse_args()
    if min(args.iterations, args.proposals, args.passes) < 1 or args.scale < 0 or args.seed < 0:
        parser.error('Invalid search budget')
    fixture = args.fixture.read_bytes()
    digest = hashlib.sha256(fixture).hexdigest()
    config = json.loads(fixture)
    board = Board.from_json(config)
    match = json.loads(args.warm_run.read_text())
    if match.get('config', config) != config or match.get('fixture_sha256', digest) != digest:
        parser.error('Warm run belongs to a different fixture')
    roles = match.get('agent_types') or match['roles']
    if board.players != 1 or roles.count(Kind.REFUEL) != 1 or not 1 <= roles.count(Kind.PATROL) <= 6:
        parser.error('This experiment requires a single-team Practice board with one tanker')
    if not 1 <= sum(s.stocks > 0 for s in board.spots.values()) <= 63:
        parser.error('This experiment requires between 1 and 63 stocked spots')
    _, archive = load_hints(board, roles, match)
    ensure_ils()
    ensure_tanker()
    start = time.perf_counter()
    search = WindowSearch(board, iterations=args.iterations, proposals=args.proposals,
                          scale=args.scale, seed=args.seed, handoff=args.handoff)
    best = search.run(roles, archive, args.passes)
    score = list(best.score())
    proof = replay(config, best.rows, roles, final=score, full_record=False)
    sources = ['experiments/legacy/practice_window.py', 'experiments/legacy/practice_trajectory.py',
               'hexudon/tanker_timeline.py', 'hexudon/native/src/tanker_timeline.cpp',
               'hexudon/native/src/patrol_ils.cpp']
    payload = {
        'fixture': str(args.fixture), 'fixture_sha256': digest, 'warm_run': str(args.warm_run),
        'roles': roles, 'baseline_score': list(archive[-1].score()), 'score': score,
        'parameters': {k: getattr(args, k) for k in ('iterations', 'proposals', 'scale', 'passes', 'seed', 'handoff')},
        'source_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in sources},
        'elapsed_seconds': time.perf_counter() - start, 'stats': dict(search.stats),
        'rows': best.rows, 'replay': proof,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + '\n')
    print('verified', score, proof, flush=True)


if __name__ == '__main__':
    main()
