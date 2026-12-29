"""Replan one patrol over a complete Practice match while replaying the fleet."""
from __future__ import annotations

import argparse
from collections import Counter
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import random
import subprocess
import time

from practice_trajectory import (
    ROOT, Metric, State, build_matrix, ensure_ils, ensure_tanker, extend, load_hints,
    movement_timeline, patrol_columns, replay, signature,
)
from practice_traffic import Grid, marginal_prices
from practice_window import WindowSearch, delay, departures, shorten, stitch
from hexudon.core.models import Board, Kind
from hexudon.core.simulator import InvalidPlan, next_roads
from hexudon.tanker.tanker_elastic import plan as plan_elastic


class PatrolBeam:
    def __init__(self, board, *, width, iterations, seed, profiles, elastic_wait):
        self.board, self.width, self.iterations, self.seed = board, width, iterations, seed
        self.profiles = profiles
        self.elastic_wait = elastic_wait
        self.points = sorted(p for p, spot in board.spots.items() if spot.stocks > 0)
        self.index = {p: j for j, p in enumerate(self.points)}
        self.masks = {p: 1 << j for p, j in self.index.items()}
        brands = {b: j for j, b in enumerate(sorted({board.spots[p].brand for p in self.points}))}
        self.brand_row = ' '.join(str(1 << brands[board.spots[p].brand]) for p in self.points)
        self.repair = WindowSearch(board, iterations=1, proposals=1, scale=0, seed=0, handoff=False)
        self.stats = Counter()

    @lru_cache(maxsize=16)
    def routing(self, roads_key, prices_key):
        return Metric(self.board, dict(roads_key), dict(prices_key))

    @lru_cache(maxsize=16)
    def matrices(self, roads_key, prices_key):
        metric = self.routing(roads_key, prices_key)
        horizon = max(self.board.day_steps)
        return [build_matrix(metric, self.points, self.masks, horizon, p) for p in self.points]

    @lru_cache(maxsize=12)
    def grid(self, roads_key):
        return Grid(self.board, dict(roads_key))

    def reschedule(self, state, roads, proposal, day, end_pos, prices):
        updated = self.repair.reschedule(state, roads, proposal, day, end_pos, prices)
        if updated is not None or not self.elastic_wait:
            return updated
        steps = self.board.day_steps
        next_steps = steps[day + 1] if day + 1 < len(steps) else 0
        self.stats['elastic_calls'] += 1
        try:
            adjusted = plan_elastic(self.board, roads, state.agents, proposal, steps[day],
                                    target_fuel=next_steps * 6 // 5, max_wait=self.elastic_wait,
                                    penalties=prices, end_pos=end_pos)
        except (InvalidPlan, subprocess.TimeoutExpired):
            return None
        if adjusted is None:
            return None
        self.stats['elastic_feasible'] += 1
        return extend(self.board, state, adjusted, day, roads=roads)

    def templates(self, state, current, previous, day, patrol, roads, metric):
        """Re-time archived actions and keep the other agents' terminal cells."""
        steps = self.board.day_steps[day]
        incumbent = current.rows[day]['actions']
        actions = list(incumbent)
        covered = set()
        for i, agent in enumerate(state.agents):
            if i == patrol:
                continue
            try:
                cells = movement_timeline(self.board, roads, agent, actions[i], steps)[0]
            except InvalidPlan:
                commands = shorten(self.board, roads, agent, actions[i], steps, current.agents[i].pos, metric)
                if commands is None:
                    return None, []
                actions[i] = commands
                cells = movement_timeline(self.board, roads, agent, commands, steps)[0]
            if agent.kind == Kind.PATROL:
                covered.update(self.board.spots[p].brand for p in set(cells[1:]) & self.index.keys())
        agent = state.agents[patrol]
        old_start = previous.agents[patrol].pos
        if agent.pos != old_start:
            seeds = stitch(self.board, roads, agent, old_start, actions[patrol], steps, metric, covered)
            return actions, seeds
        try:
            movement_timeline(self.board, roads, agent, actions[patrol], steps)
        except InvalidPlan:
            commands = shorten(self.board, roads, agent, actions[patrol], steps, current.agents[patrol].pos, metric)
            return actions, [commands] if commands is not None else []
        return actions, [actions[patrol]]

    def expand(self, state, archive, initial, day, patrol, tanker, day_uses, orders, seed):
        board = self.board
        steps = board.day_steps[day]
        roads = next_roads(board, state.traffic)
        roads_key = tuple((p, kind) for p, kind in roads.items() if kind)
        base_metric = self.routing(roads_key, ())
        previous = archive[day - 1] if day else initial
        actions, base = self.templates(state, archive[day], previous, day, patrol, roads, base_metric)
        if actions is None:
            return []
        agent = state.agents[patrol]
        earlier = state.traffic[-1] if state.traffic else Counter()
        own = archive[day].traffic[-1]
        after = archive[day + 1].traffic[-1] if day + 1 < len(archive) else Counter()
        # Use the recorded fleet traffic to price road use. A second metric
        # chooses corridors and a fuel budget that the fastest metric can miss.
        grid = self.grid(roads_key)
        prices = marginal_prices(board, grid, own, earlier, day_uses[0], after, day_uses[1], 1)
        toll = tuple(sorted((p, value // max(1, 2 * grid.duration[p])) for p, value in prices.items()))
        profiles = [((), min(2 * steps, max(agent.fuel, board.fuel_limit)))]
        if self.profiles == 2:
            profiles.append((toll, max(agent.fuel, min(board.fuel_limit, steps))))
        if self.profiles == 3:
            profiles.extend(((toll, max(agent.fuel, min(board.fuel_limit, steps))), ((), agent.fuel)))

        trial_routes = {tuple(cmd): cmd for cmd in base}
        route_orders = [orders]
        if base:
            cells = movement_timeline(board, roads, agent, base[0], steps)[0]
            stitched_order = list(dict.fromkeys(p for p in cells if p in self.index))
            if stitched_order != orders:
                route_orders = [stitched_order, orders]
        for k, (price_key, fuel) in enumerate(profiles):
            metric = self.routing(roads_key, price_key)
            matrix = self.matrices(roads_key, price_key)
            columns = patrol_columns(board, state, roads, steps, metric, self.points, self.index,
                                     matrix, self.brand_row, patrol, route_orders[:2 if k == 0 else 1],
                                     seed=seed + k * 711, iterations=self.iterations, limit=fuel)
            for col in columns:
                trial_routes.setdefault(tuple(col.commands), col.commands)
        result, failed = [], []
        for commands in trial_routes.values():
            proposal = list(actions)
            proposal[patrol] = commands
            updated = extend(board, state, proposal, day, roads=roads)
            self.stats['day_replays'] += 1
            if updated is not None:
                result.append(updated)
            else:
                cells, spent, _ = movement_timeline(board, roads, agent, commands, steps)
                pickups = set(cells[1:]) & self.index.keys()
                failed.append(((len(pickups), -spent[-1]), proposal))
        # Reuse one alternate tanker schedule across the other patrol routes.
        for _, proposal in sorted(failed, key=lambda row: row[0], reverse=True)[:2]:
            updated = self.reschedule(state, roads, proposal, day, archive[day].agents[tanker].pos, prices)
            if updated is None:
                continue
            result.append(updated)
            if len(failed) > 2:
                row = updated.rows[day]['actions']
                for _, alternative in failed:
                    if alternative == proposal:
                        continue
                    with_tanker = list(row)
                    with_tanker[patrol] = alternative[patrol]
                    candidate = extend(board, state, with_tanker, day, roads=roads)
                    self.stats['day_replays'] += 1
                    if candidate is not None:
                        result.append(candidate)
            break
        return result

    def run_patrol(self, initial, archive, patrol, tanker, sweep):
        beam = [initial]
        board = self.board
        all_uses = [
            departures(board, archive[d - 1] if d else initial, s.rows[d]['actions'])
            for d, s in enumerate(archive)
        ]
        free = self.routing((), ())
        access = {}

        def access_cost(pos):
            if pos not in access:
                distances = sorted(r.time for p in self.points if (r := free.route(pos, p)) is not None)
                access[pos] = sum(distances[:4])
            return access[pos]

        for day, incumbent in enumerate(archive):
            actions = incumbent.rows[day]['actions']
            prev = archive[day - 1] if day else initial
            road_ref = next_roads(board, prev.traffic)
            cells = movement_timeline(board, road_ref, prev.agents[patrol], actions[patrol],
                                      board.day_steps[day])[0]
            orders = list(dict.fromkeys(p for p in cells if p in self.index))
            day_uses = [(all_uses[d] if d < len(archive) else Counter()) for d in (day + 1, day + 2)]
            proposals = [incumbent]
            for j, state in enumerate(beam):
                seed = self.seed + 1009 * sweep + 101 * day + 211 * j + 29 * patrol
                proposals.extend(self.expand(state, archive, initial, day, patrol, tanker,
                                             day_uses, orders, seed))
            final = day + 1 == len(archive)
            if final:
                return max(proposals, key=State.score)
            next_steps = board.day_steps[day + 1]
            after = archive[day + 1].traffic[-1]

            def rank(candidate):
                agent = candidate.agents[patrol]
                recent = candidate.traffic[-2] if len(candidate.traffic) > 1 else Counter()
                own = candidate.traffic[-1]
                impact = delay(board, recent, own, day_uses[0])
                impact += delay(board, after, own, day_uses[1])
                debt = sum(max(0, next_steps - a.fuel) for a in candidate.agents if a.kind == Kind.PATROL)
                brands, types, portions = candidate.score()
                return (brands, types, 32 * portions - impact - 2 * access_cost(agent.pos) - debt // 6,
                        portions, agent.fuel)

            beam, deferred, seen, ends = [], [], set(), set()
            for candidate in sorted(proposals, key=rank, reverse=True):
                key = signature(candidate)
                if key in seen:
                    continue
                seen.add(key)
                endpoint = candidate.agents[patrol].pos
                if endpoint in ends:
                    deferred.append(candidate)
                    continue
                ends.add(endpoint)
                beam.append(candidate)
                if len(beam) == self.width:
                    break
            beam.extend(deferred[:self.width - len(beam)])
        raise ValueError('Empty practice match')

    def search(self, roles, archive, passes):
        initial = State(self.board.initial_agents(roles), (), frozenset(), 0, 0, ())
        tanker, = (i for i, kind in enumerate(roles) if kind == Kind.REFUEL)
        patrols = [i for i, kind in enumerate(roles) if kind == Kind.PATROL]
        rng = random.Random(self.seed)
        for sweep in range(passes):
            rng.shuffle(patrols)
            improved = False
            for patrol in patrols:
                best = self.run_patrol(initial, archive, patrol, tanker, sweep)
                print('pass', sweep + 1, 'patrol', patrol, archive[-1].score(), '->', best.score(), flush=True)
                if best.score() <= archive[-1].score():
                    continue
                improved = True
                self.stats['accepted'] += 1
                _, archive = load_hints(self.board, roles, {'rows': best.rows, 'score': list(best.score())})
            if not improved:
                break
        return archive[-1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture', type=Path, required=True)
    parser.add_argument('--warm-run', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--width', type=int, default=5)
    parser.add_argument('--iterations', type=int, default=90)
    parser.add_argument('--passes', type=int, default=2)
    parser.add_argument('--seed', type=int, default=20261125)
    parser.add_argument('--profiles', type=int, default=2, choices=(1, 2, 3))
    parser.add_argument('--elastic-wait', type=int, default=0, help='Maximum extra wait for a tanker contact')
    args = parser.parse_args()
    if min(args.width, args.iterations, args.passes) < 1 or min(args.seed, args.elastic_wait) < 0:
        parser.error('Invalid search budget')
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
    if not 1 <= sum(s.stocks > 0 for s in board.spots.values()) <= 63:
        parser.error('This experiment requires between 1 and 63 stocked spots')
    _, archive = load_hints(board, roles, match)
    ensure_ils()
    ensure_tanker()
    start = time.perf_counter()
    runner = PatrolBeam(board, width=args.width, iterations=args.iterations, seed=args.seed,
                        profiles=args.profiles, elastic_wait=args.elastic_wait)
    best = runner.search(roles, archive, args.passes)
    score = list(best.score())
    proof = replay(config, best.rows, roles, final=score, full_record=False)
    sources = ['experiments/legacy/practice_patrol_beam.py', 'experiments/legacy/practice_traffic.py',
               'experiments/legacy/practice_window.py', 'experiments/legacy/practice_trajectory.py',
               'hexudon/tanker_timeline.py', 'hexudon/tanker_elastic.py', 'hexudon/native/src/tanker_timeline.cpp',
               'hexudon/native/src/patrol_ils.cpp']
    payload = {
        'fixture': str(args.fixture), 'fixture_sha256': digest, 'warm_run': str(args.warm_run),
        'roles': roles, 'baseline_score': list(archive[-1].score()), 'score': score,
        'parameters': {k: getattr(args, k) for k in ('width', 'iterations', 'passes', 'seed', 'profiles',
                                                    'elastic_wait')},
        'source_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in sources},
        'elapsed_seconds': time.perf_counter() - start, 'stats': dict(runner.stats),
        'rows': best.rows, 'replay': proof,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + '\n')
    print('verified', score, proof, flush=True)


if __name__ == '__main__':
    main()
