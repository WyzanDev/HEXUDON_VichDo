"""Reroute legs of a saved Practice match to recover travel time across days."""
from __future__ import annotations

import argparse
from collections import Counter
from functools import lru_cache
import hashlib
import heapq
import json
from pathlib import Path
import time

from practice_trajectory import ROOT, State, ensure_tanker, extend, load_hints, replay
from practice_window import WindowSearch, departures, status
from hexudon.core.models import Board, Kind, Terrain
from hexudon.core.simulator import next_roads


class Grid:
    def __init__(self, board, roads):
        self.board = board
        self.duration = [0 if t == Terrain.POND else board.costs(p, roads)[0]
                         for p, t in enumerate(board.cells)]
        self.fuel = [0 if t == Terrain.POND else board.costs(p, roads)[1]
                     for p, t in enumerate(board.cells)]
        self.edges = [tuple(board.neighbors(p)) if d else ()
                      for p, d in enumerate(self.duration)]
        self.incoming = [[] for _ in board.cells]
        for p, row in enumerate(self.edges):
            for _, q in row:
                self.incoming[q].append(p)

    @lru_cache(maxsize=128)
    def distances(self, target, by_fuel):
        costs = self.fuel if by_fuel else self.duration
        best = [10**9] * len(costs)
        best[target] = 0
        queue = [(0, target)]
        while queue:
            dist, pos = heapq.heappop(queue)
            if dist != best[pos]:
                continue
            for prev in self.incoming[pos]:
                candidate = dist + costs[prev]
                if candidate < best[prev]:
                    best[prev] = candidate
                    heapq.heappush(queue, (candidate, prev))
        return best

    def trace(self, source, commands):
        pos, steps, used = source, 0, 0
        traffic = Counter()
        for cmd in commands:
            if cmd < 0:
                if self.board.cells[pos] == Terrain.ROAD:
                    traffic[pos] -= cmd
                steps -= cmd
                continue
            dt = self.duration[pos]
            if self.board.cells[pos] == Terrain.ROAD:
                traffic[pos] += dt
            steps += dt
            used += self.fuel[pos]
            pos = self.board.neighbor(pos, cmd)
        return pos, steps, used, traffic

    def path(self, source, target, horizon, capacity, price):
        """Find the minimum priced path subject to both travel budgets."""
        if source == target:
            return []
        times = self.distances(target, False)
        fuels = self.distances(target, True)
        if times[source] > horizon or fuels[source] > capacity:
            return None
        labels = [[] for _ in self.duration]
        # A node keeps its incoming command and parent index for reconstruction.
        nodes = [(0, 0, 0, source, -1, -1)]
        queue = [(times[source], 0)]
        while queue:
            _, index = heapq.heappop(queue)
            cost, elapsed, used, pos, _, _ = nodes[index]
            frontier = labels[pos]
            if any(t <= elapsed and f <= used and v <= cost for t, f, v in frontier):
                continue
            if pos == target:
                commands = []
                while nodes[index][4] >= 0:
                    _, _, _, _, index, cmd = nodes[index]
                    commands.append(cmd)
                return commands[::-1]
            frontier[:] = [(t, f, v) for t, f, v in frontier
                           if not (elapsed <= t and used <= f and cost <= v)]
            frontier.append((elapsed, used, cost))
            elapsed += self.duration[pos]
            used += self.fuel[pos]
            cost += self.duration[pos] + price.get(pos, 0)
            for cmd, dest in self.edges[pos]:
                if elapsed + times[dest] <= horizon and used + fuels[dest] <= capacity:
                    heapq.heappush(queue, (cost + times[dest], len(nodes)))
                    nodes.append((cost, elapsed, used, dest, index, cmd))
        return None


def split_route(board, agent, commands):
    """Cut at each first stocked stop and at the existing end of the route."""
    start = pos = agent.pos
    first = 0
    visited = {pos}
    for j, cmd in enumerate(commands):
        if cmd < 0:
            continue
        pos = board.neighbor(pos, cmd)
        spot = board.spots.get(pos)
        if spot and spot.stocks > 0 and pos not in visited:
            yield start, pos, commands[first:j + 1]
            start, first = pos, j + 1
            visited.add(pos)
    if first < len(commands):
        yield start, pos, commands[first:]


def marginal_prices(board, grid, own, earlier, following, after, later, weight):
    prices = {}
    for p in following.keys() | later.keys():
        if board.cells[p] != Terrain.ROAD:
            continue
        dt = grid.duration[p]
        # Smooth around each threshold so multiple patrols can jointly move
        # a busy corridor below the threshold over repeated replacements.
        penalty = 0
        for use, base in ((following[p], earlier[p] + own[p]),
                          (later[p], after[p] + own[p])):
            if not use:
                continue
            for delta in (-3, -2, -1, 0, 1):
                before = 1 << status(board, base + delta)
                after_move = 1 << status(board, base + delta + dt)
                penalty += use * (after_move - before)
            penalty += min(use, 6) * dt
        if penalty:
            prices[p] = weight * penalty
    return prices


def rewrite_patrol(board, grid, agent, commands, days_traffic, uses, steps, weight):
    # Preserve the stock stops and end position. Spend unused movement time on
    # alternate paths, including time formerly allocated to explicit waits.
    legs = list(split_route(board, agent, commands))
    new = []
    own, earlier, after = days_traffic
    _, elapsed, total_fuel, route_traffic = grid.trace(agent.pos, commands)
    move_steps = elapsed + sum(cmd for cmd in commands if cmd < 0)
    slack = steps - move_steps
    fuel_slack = min(6, max(0, agent.fuel - total_fuel))
    traffic = own - route_traffic
    traffic.update(grid.trace(agent.pos, [cmd for cmd in commands if cmd >= 0])[3])
    for source, end, original in legs:
        _, duration, fuel, old = grid.trace(source, [cmd for cmd in original if cmd >= 0])
        if source == end:
            new.extend(cmd for cmd in original if cmd >= 0)
            continue
        traffic.subtract(old)
        price = marginal_prices(board, grid, traffic, earlier, uses[0], after, uses[1], weight)
        chosen = grid.path(source, end, duration + min(6, slack), fuel + fuel_slack, price)
        if chosen is None:
            raise RuntimeError('Existing leg vanished from the travel budgets')
        _, actual, used, updated = grid.trace(source, chosen)
        original_rank = duration + sum(price.get(p, 0) * (count // grid.duration[p])
                                       for p, count in old.items())
        candidate_rank = actual + sum(price.get(p, 0) * (count // grid.duration[p])
                                      for p, count in updated.items())
        if candidate_rank >= original_rank:
            new.extend(cmd for cmd in original if cmd >= 0)
            traffic.update(old)
            continue
        new.extend(chosen)
        slack += duration - actual
        fuel_slack += fuel - used
        traffic.update(updated)
    return new


def match_cost(board, initial, archive, first):
    travel, delayed = 0, 0
    for day in range(first, len(archive)):
        before = archive[day - 1] if day else initial
        roads = next_roads(board, before.traffic)
        uses = departures(board, before, archive[day].rows[day]['actions'])
        for p, count in uses.items():
            duration = board.costs(p, roads)[0]
            travel += count * duration
            delayed += count * (duration - board.costs(p, {})[0])
    return travel, delayed


def optimize(board, roles, archive, *, passes, weight):
    initial = State(board.initial_agents(roles), (), frozenset(), 0, 0, ())
    tanker, = (i for i, kind in enumerate(roles) if kind == Kind.REFUEL)
    repair = WindowSearch(board, iterations=1, proposals=1, scale=0, seed=0, handoff=False)
    stats = Counter()
    for sweep in range(passes):
        accepted = 0
        for day in range(len(archive) - 1):
            before = archive[day - 1] if day else initial
            roads = next_roads(board, before.traffic)
            grid = Grid(board, roads)
            steps = board.day_steps[day]
            earlier = before.traffic[-1] if before.traffic else Counter()
            after = archive[day + 1].traffic[-1]
            uses = [
                departures(board, archive[day + d - 1], archive[day + d].rows[day + d]['actions'])
                if day + d < len(archive) else Counter() for d in (1, 2)
            ]
            key = archive[-1].score(), tuple(-x for x in match_cost(board, initial, archive, day))
            patrols = [i for i, a in enumerate(before.agents) if a.kind == Kind.PATROL]
            # Evaluate a fleet change and then allow an individual reroute when
            # one patrol prevents the joint proposal from reusing the suffix.
            for indices in (patrols, *([i] for i in patrols)):
                row = archive[day].rows[day]
                proposal = list(row['actions'])
                own = archive[day].traffic[-1].copy()
                for i in indices:
                    agent = before.agents[i]
                    new = rewrite_patrol(board, grid, agent, proposal[i], (own, earlier, after),
                                         uses, steps, weight)
                    own.subtract(grid.trace(agent.pos, proposal[i])[3])
                    own.update(grid.trace(agent.pos, new)[3])
                    proposal[i] = new
                if proposal == row['actions']:
                    continue
                stats['proposals'] += 1
                updated = extend(board, before, proposal, day, roads=roads)
                if updated is None:
                    updated = repair.reschedule(before, roads, proposal, day, archive[day].agents[tanker].pos, {})
                if updated is None or len(updated.brands) < len(archive[day].brands):
                    continue
                trial = repair.continuation(updated, archive, day, tanker)
                if trial is None:
                    continue
                candidate = trial[-1].score(), tuple(-x for x in match_cost(board, initial, trial, day))
                if candidate <= key:
                    continue
                key, archive = candidate, trial
                accepted += 1
                stats['accepted'] += 1
                if len(indices) > 1:
                    stats['accepted_joint'] += 1
        print('pass', sweep + 1, 'accepted', accepted, 'score', archive[-1].score(),
              'movement and delay', match_cost(board, initial, archive, 0), flush=True)
        if not accepted:
            break
    return archive[-1], dict(stats)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture', type=Path, required=True)
    parser.add_argument('--warm-run', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--passes', type=int, default=3)
    parser.add_argument('--weight', type=int, default=1)
    args = parser.parse_args()
    if min(args.passes, args.weight) < 1:
        parser.error('Passes and weight must be positive')
    fixture = args.fixture.read_bytes()
    digest = hashlib.sha256(fixture).hexdigest()
    config = json.loads(fixture)
    board = Board.from_json(config)
    match = json.loads(args.warm_run.read_text())
    if match.get('fixture_sha256', digest) != digest or match.get('config', config) != config:
        parser.error('Warm run belongs to a different fixture')
    roles = match.get('agent_types') or match['roles']
    if board.players != 1 or roles.count(Kind.REFUEL) != 1 or not 1 <= roles.count(Kind.PATROL) <= 6:
        parser.error('This experiment requires a single-team Practice board with one tanker')
    _, archive = load_hints(board, roles, match)
    initial = State(board.initial_agents(roles), (), frozenset(), 0, 0, ())
    cost_before = match_cost(board, initial, archive, 0)
    ensure_tanker()
    start = time.perf_counter()
    best, stats = optimize(board, roles, archive, passes=args.passes, weight=args.weight)
    score = list(best.score())
    proof = replay(config, best.rows, roles, final=score, full_record=False)
    _, updated_archive = load_hints(board, roles, {'rows': best.rows, 'score': score})
    cost_after = match_cost(board, initial, updated_archive, 0)
    sources = ['experiments/legacy/practice_traffic.py', 'experiments/legacy/practice_window.py',
               'experiments/legacy/practice_trajectory.py', 'hexudon/tanker_timeline.py',
               'hexudon/native/src/tanker_timeline.cpp']
    payload = {
        'fixture': str(args.fixture), 'fixture_sha256': digest, 'warm_run': str(args.warm_run),
        'roles': roles, 'baseline_score': list(archive[-1].score()), 'score': score,
        'movement_delay_before': cost_before, 'movement_delay_after': cost_after,
        'parameters': {'passes': args.passes, 'weight': args.weight},
        'source_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in sources},
        'elapsed_seconds': time.perf_counter() - start, 'stats': stats,
        'rows': best.rows, 'replay': proof,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + '\n')
    print('verified', score, proof, flush=True)


if __name__ == '__main__':
    main()
