"""Deterministic-work Beam + ALNS over visit lists and mobile refuelling events.

This first implementation uses the established movement oracle. It does not claim
to implement BOA*, D* Lite, or a multi-day forecast.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import random

from .greedy import Plan, Schedule, plan_day as greedy_day
from .models import Agent, Board, Kind
from .routing import Router
from .simulator import simulate_day


class CachedRouter(Router):
    def __init__(self, board, roads):
        super().__init__(board, roads)
        self.pairs = {}

    def route(self, source, target, *, economy=False):
        key = source, target, economy
        if key not in self.pairs:
            self.pairs[key] = super().route(source, target, economy=economy)
        return self.pairs[key]


@dataclass
class HybridPlan(Plan):
    diagnostics: dict = field(default_factory=dict)
    continuation: dict | None = None


@dataclass
class Decoded:
    plan: Plan
    goals: tuple[tuple[int, ...], ...]
    positions: tuple[int, ...]
    times: tuple[int, ...]
    fuels: tuple[int, ...]
    visited: tuple[frozenset[int], ...]
    stock: dict[int, int]


class Decoder:
    opportunistic = 0.0  # goal7 research switch, set by the harness; 0 disables
    station_weight = 0.0  # goal7 research: rank meetings by tanker travel too (station-style refuelling)
    station_slack = -1  # goal7: if >= 0, least tanker travel among meetings within this many steps of the earliest
    # BR12 H-A (Maini et al. 2018 coverage test): if > 0, a patrol whose next leg would leave it with less than
    # reach x (fuel needed to drive back to the tanker's current cell) meets the tanker first when it can.
    reach = 0.0
    stats = {'commit': 0, 'tried': 0, 'gap_ok': 0, 'better': 0, 'used': 0}
    insert = False  # research (EDD-lite): serve a new meeting inside the tanker's idle gap before its committed one
    def __init__(self, board, agents, roads, steps, brands, threshold, *, router=None, refuel_points=0):
        self.board, self.agents, self.roads, self.steps = board, agents, roads, steps
        self.brands, self.threshold = set(brands), threshold
        self.patrols = tuple(i for i, a in enumerate(agents) if a.kind == Kind.PATROL)
        self.tankers = tuple(i for i, a in enumerate(agents) if a.kind == Kind.REFUEL)
        self.router = router if router is not None else CachedRouter(board, roads)
        self.refuel_points = refuel_points
        self.opportunistic = Decoder.opportunistic
        self.native_search = None
        self.cache = {}
        self.nearby = {}
        self.evaluations = 0

    def key(self, plan):
        result = plan.result
        return (len(self.brands | result.brands), len(result.brands), result.servings,
                sum(a.fuel for a in result.agents if a.kind == Kind.PATROL))

    def fill_rank(self, i, pos, route, car, today, stock):
        spot = self.board.spots[pos]
        return (spot.brand not in self.brands | today, spot.brand not in today,
                -(car.time + route.time), -route.time, -i, -pos)

    def decode(self, goals, *, fill):
        signature = tuple(tuple(row) for row in goals)
        key = signature, fill
        if key in self.cache:
            return self.cache[key]
        self.evaluations += 1
        b, router, steps = self.board, self.router, self.steps
        schedules = [Schedule(a.pos, a.fuel) for a in self.agents]
        stock = {p: s.stocks for p, s in b.spots.items()}
        today = set()
        meetings = []
        realized = [[] for _ in schedules]
        commit = {}  # tanker -> (actions copy, pos, time) before its last committed meeting, + (meeting pos, finish)

        def reserve(i, cells):
            for pos in cells:
                car = schedules[i]
                if pos in stock and pos not in car.visited:
                    car.visited.add(pos)
                    if stock[pos] > 0:
                        stock[pos] -= 1
                        today.add(b.spots[pos].brand)

        if steps:
            for i in self.patrols:
                reserve(i, [schedules[i].pos])

        def move(i, route):
            schedules[i].move(route, patrol=i in self.patrols)
            if i in self.patrols:
                reserve(i, route.cells[1:])

        def refuel(i, target):
            car = schedules[i]
            choices = []
            direct = router.route(car.pos, target)
            for j in self.tankers:
                tanker = schedules[j]
                # Both endpoints and cells on the planned approach are candidates.
                points = {car.pos, tanker.pos, target}
                if direct and len(direct.cells) > 2:
                    points.add(direct.cells[len(direct.cells) // 2])
                if self.refuel_points:
                    # Additional positions along both approaches and nearby food
                    # points; every meeting still needs exact resource checks.
                    if direct:
                        stride = max(1, len(direct.cells) // self.refuel_points)
                        points.update(direct.cells[::stride])
                    # R3: same ranking, memoised per (patrol cell, tanker cell); roads are fixed per decoder.
                    nkey = car.pos, tanker.pos
                    nearby = self.nearby.get(nkey)
                    if nearby is None:
                        nearby = self.nearby[nkey] = sorted(b.spots, key=lambda p: (
                            (r.time if (r := router.route(car.pos, p)) else 10**9) +
                            (r.time if (r := router.route(tanker.pos, p)) else 10**9), p))[:self.refuel_points]
                    points.update(nearby)
                for pos in sorted(points):
                    approach = router.feasible(car.pos, pos, steps - car.time, car.fuel)
                    service = router.route(tanker.pos, pos)
                    onward = router.feasible(pos, target, steps, b.fuel_limit)
                    if not (approach and service and onward):
                        continue
                    finish = max(car.time + approach.time, tanker.time + service.time) + 1
                    if finish + onward.time <= steps:
                        rank = (finish + onward.time + Decoder.station_weight * service.time,
                                finish - car.time - approach.time, service.time, j, pos)
                        choices.append((rank, j, pos, finish, approach, service, None))
                    if Decoder.insert and j in commit:
                        Decoder.stats['tried'] += 1
                        snap_actions, snap_pos, snap_time, kpos, kfinish = commit[j]
                        r1 = router.route(snap_pos, pos)
                        r2 = router.route(pos, kpos)
                        if r1 is None or r2 is None:
                            continue
                        fin = max(car.time + approach.time, snap_time + r1.time) + 1
                        if fin + r2.time <= kfinish - 1:
                            Decoder.stats['gap_ok'] += 1
                        if fin + r2.time <= kfinish - 1 and fin + onward.time <= steps and fin < finish:
                            Decoder.stats['better'] += 1
                            rank = (fin + onward.time, fin - car.time - approach.time, r1.time, j, pos)
                            choices.append((rank, j, pos, fin, approach, r1, (r2, commit[j])))
            if not choices:
                return False
            if Decoder.station_slack >= 0:
                earliest = min(c[0][0] for c in choices)
                near = [c for c in choices if c[0][0] <= earliest + Decoder.station_slack]
                _, j, pos, finish, approach, service, ins = min(near, key=lambda x: (x[5].time, x[0]))
            else:
                _, j, pos, finish, approach, service, ins = min(choices, key=lambda x: x[0])
            move(i, approach)
            if ins is None:
                commit[j] = (list(schedules[j].actions), schedules[j].pos, schedules[j].time, pos, finish)
                Decoder.stats['commit'] += 1
                move(j, service)
                schedules[i].wait_until(finish)
                schedules[j].wait_until(finish)
            else:  # rebuild the tanker tail
                Decoder.stats['used'] += 1  # snapshot -> this meeting -> the committed meeting, unchanged finish
                r2, (snap_actions, snap_pos, snap_time, kpos, kfinish) = ins
                tk = schedules[j]
                tk.actions, tk.pos, tk.time = list(snap_actions), snap_pos, snap_time
                move(j, service)
                schedules[i].wait_until(finish)
                tk.wait_until(finish)
                commit[j] = (list(tk.actions), tk.pos, tk.time, kpos, kfinish)
                move(j, r2)
                tk.wait_until(kfinish)
            schedules[i].fuel = b.fuel_limit
            meetings.append({'patrol': i, 'refueler': j, 'pos': pos, 'step': finish})
            return True

        def visit(i, target):
            car = schedules[i]
            if target in car.visited or stock.get(target, 0) <= 0:
                return False
            if self.opportunistic and self.tankers and car.fuel < b.fuel_limit * self.opportunistic:
                # Research (goal7): meet an idle tanker at the patrol's next stop when the tanker gets there
                # first, so the patrol tops up without waiting instead of running dry later.
                approach = router.feasible(car.pos, target, steps - car.time, car.fuel)
                if approach is not None:
                    arrive = car.time + approach.time
                    best = None
                    for j in self.tankers:
                        tanker = schedules[j]
                        service = router.route(tanker.pos, target) if tanker.pos != target else None
                        reach = tanker.time + (service.time if service else 0)
                        if (service is not None or tanker.pos == target) and reach <= arrive and arrive + 1 <= steps:
                            if best is None or (reach, j) < best[:2]:
                                best = (reach, j, service)
                    if best is not None:
                        _, j, service = best
                        move(i, approach)
                        if service is not None:
                            commit.pop(j, None)
                            move(j, service)
                        schedules[i].wait_until(arrive + 1)
                        schedules[j].wait_until(arrive + 1)
                        schedules[i].fuel = b.fuel_limit
                        meetings.append({'patrol': i, 'refueler': j, 'pos': target, 'step': arrive + 1})
                        realized[i].append(target)
                        return True
            route = router.feasible(car.pos, target, steps - car.time, car.fuel)
            low = car.fuel < b.fuel_limit * self.threshold
            if Decoder.reach and route is not None and not low and self.tankers:
                back = [router.route(target, schedules[j].pos, economy=True) if schedules[j].pos != target else None
                        for j in self.tankers]
                need = min((r.fuel if r else 0) if schedules[j].pos == target or r else 10**9
                           for j, r in zip(self.tankers, back))
                low = car.fuel - route.fuel < Decoder.reach * need
            if (route is None or low) and refuel(i, target):
                car = schedules[i]
                if target in car.visited:
                    realized[i].append(target)
                    return True
                route = router.feasible(car.pos, target, steps - car.time, car.fuel)
            if route is None:
                return False
            move(i, route)
            realized[i].append(target)
            return True

        cursors = [0] * len(schedules)
        while True:
            eligible = [i for i in self.patrols if cursors[i] < len(signature[i])]
            if not eligible:
                break
            i = min(eligible, key=lambda j: (schedules[j].time, j))
            target = signature[i][cursors[i]]
            cursors[i] += 1
            visit(i, target)

        if fill:
            blocked = set()
            # R3: reachable spots per patrol depend only on (pos, time, fuel); recompute them only when that changes.
            order = sorted(b.spots)
            reach = {}
            for _ in range(max(1, len(b.spots) * max(1, len(self.patrols)))):
                candidates = []
                for i in self.patrols:
                    car = schedules[i]
                    state = car.pos, car.time, car.fuel
                    entry = reach.get(i)
                    if entry is None or entry[0] != state:
                        rows = []
                        for pos in order:
                            route = router.feasible(car.pos, pos, steps - car.time, car.fuel)
                            if route is None:
                                route = router.route(car.pos, pos)
                                if not self.tankers or route is None or car.time + route.time + 1 > steps:
                                    continue
                            rows.append((pos, route))
                        entry = reach[i] = (state, rows)
                    for pos, route in entry[1]:
                        if pos in car.visited or stock[pos] <= 0 or (i, pos) in blocked:
                            continue
                        rank = self.fill_rank(i, pos, route, car, today, stock)
                        candidates.append((rank, i, pos))
                if not candidates:
                    break
                _, i, pos = max(candidates, key=lambda x: x[0])
                if not visit(i, pos):
                    blocked.add((i, pos))

        # Save the open endpoints for Beam expansion before adding end-of-day waits.
        positions = tuple(s.pos for s in schedules)
        times = tuple(s.time for s in schedules)
        fuels = tuple(s.fuel for s in schedules)
        visited = tuple(frozenset(s.visited) for s in schedules)
        for j in self.tankers:
            choices = []
            for i in self.patrols:
                route = router.route(schedules[j].pos, schedules[i].pos)
                if route and max(schedules[j].time + route.time, schedules[i].time) + 1 <= steps:
                    choices.append((schedules[i].fuel, route.time, i, route))
            if choices:
                _, _, _, route = min(choices, key=lambda x: x[:3])
                move(j, route)
        for s in schedules:
            s.wait_until(steps)
        actions = [s.actions for s in schedules]
        result = simulate_day(b, self.agents, self.roads, actions, steps)
        decoded = Decoded(Plan(actions, result, meetings), tuple(tuple(row) for row in realized),
                          positions, times, fuels, visited, dict(stock))
        self.cache[key] = decoded
        return decoded

    def extensions(self, decoded, limit):
        candidates = []
        today = decoded.plan.result.brands
        for i in self.patrols:
            for pos, spot in sorted(self.board.spots.items()):
                if pos in decoded.visited[i] or decoded.stock[pos] <= 0:
                    continue
                route = self.router.route(decoded.positions[i], pos)
                if route is None or decoded.times[i] + route.time > self.steps:
                    continue
                rank = (spot.brand not in self.brands | today, spot.brand not in today,
                        -(decoded.times[i] + route.time), -route.time, -i, -pos)
                candidates.append((rank, i, pos))
        return [(i, pos) for _, i, pos in sorted(candidates, reverse=True)[:limit]]


def visits_from_actions(board, agents, actions):
    goals = [[] for _ in agents]
    for i, (agent, commands) in enumerate(zip(agents, actions, strict=True)):
        if agent.kind != Kind.PATROL:
            continue
        pos, seen = agent.pos, {agent.pos}
        for command in commands:
            if command >= 0:
                pos = board.neighbor(pos, command)
                if pos in board.spots and pos not in seen:
                    seen.add(pos)
                    goals[i].append(pos)
    return tuple(tuple(row) for row in goals)


def destroy(goals, decoder, rng, operator, fraction):
    rows = [list(row) for row in goals]
    entries = [(i, j, p) for i in decoder.patrols for j, p in enumerate(rows[i])]
    if not entries:
        return rows, []
    number = max(1, round(len(entries) * fraction))
    if operator == 0:
        chosen = rng.sample(entries, min(number, len(entries)))
    elif operator == 1:
        anchor = rng.choice(entries)[2]
        chosen = sorted(entries, key=lambda e: (decoder.router.route(anchor, e[2]).time, e))[:number]
    elif operator == 2:
        car = rng.choice([i for i in decoder.patrols if rows[i]])
        start = rng.randrange(len(rows[car]))
        chosen = [(car, j, rows[car][j]) for j in range(start, min(len(rows[car]), start + number))]
    else:
        brand = decoder.board.spots[rng.choice(entries)[2]].brand
        chosen = [e for e in entries if decoder.board.spots[e[2]].brand == brand]
    removed = [p for i, j, p in chosen]
    for i, j, p in sorted(chosen, reverse=True):
        del rows[i][j]
    return rows, removed


def repair(rows, removed, decoder, rng):
    # Regret-2 insertion can transfer a removed visit to a different patrol.
    remaining = list(removed)
    extra = [p for p in sorted(decoder.board.spots) if all(p not in row for row in rows)]
    if extra:
        remaining.extend(rng.sample(extra, min(2, len(extra))))
    router = decoder.router
    while remaining:
        choices = []
        existing_brands = {decoder.board.spots[p].brand for row in rows for p in row}
        counts = {}
        for row in rows:
            for pos in row:
                counts[pos] = counts.get(pos, 0) + 1
        lengths = {}
        for i in decoder.patrols:
            nodes = [decoder.agents[i].pos] + rows[i]
            lengths[i] = sum(router.route(a, b).time for a, b in zip(nodes, nodes[1:]))
        for job, pos in enumerate(remaining):
            if counts.get(pos, 0) >= decoder.board.spots[pos].stocks:
                continue
            insertions = []
            for i in decoder.patrols:
                if pos in rows[i]:
                    continue
                for index in range(len(rows[i]) + 1):
                    before = rows[i][index - 1] if index else decoder.agents[i].pos
                    delta = router.route(before, pos).time
                    if index < len(rows[i]):
                        after = rows[i][index]
                        delta += router.route(pos, after).time - router.route(before, after).time
                    if lengths[i] + delta <= decoder.steps:
                        insertions.append((delta, i, index))
            if not insertions:
                continue
            insertions.sort()
            best = insertions[0]
            regret = insertions[1][0] - best[0] if len(insertions) > 1 else decoder.steps
            rank = (decoder.board.spots[pos].brand not in existing_brands, regret, -best[0], -pos, -job)
            choices.append((rank, job, best))
        if not choices:
            break
        _, job, (_, i, index) = max(choices, key=lambda x: x[0])
        rows[i].insert(index, remaining.pop(job))
    return tuple(tuple(row) for row in rows)


def plan_day(board: Board, agents: list[Agent], roads: dict[int, int], steps: int, *,
             collected_brands=None, refuel_threshold=.25, seed=0, search=None) -> HybridPlan:
    options = {'beam_width': 4, 'beam_depth': 6, 'branch_factor': 6,
               'alns_iterations': 32, 'destroy_fraction': .2}
    options.update(search or {})
    if any(type(options[k]) is not int or options[k] < 0 for k in
           ('beam_width', 'beam_depth', 'branch_factor', 'alns_iterations')):
        raise ValueError('Search counts must be non-negative integers')
    if options['beam_width'] < 1 or options['branch_factor'] < 1 or not 0 < options['destroy_fraction'] <= 1:
        raise ValueError('Invalid beam or destruction configuration')
    rng = random.Random(seed)
    baseline = greedy_day(board, agents, roads, steps, collected_brands=collected_brands,
                          refuel_threshold=refuel_threshold)
    decoder = Decoder(board, agents, roads, steps, collected_brands or (), refuel_threshold)
    best = baseline
    history = []
    weights = [1, 1, 1, 1]

    def consider(decoded, origin):
        nonlocal best
        if decoder.key(decoded.plan) > decoder.key(best):
            best = decoded.plan
            history.append({'origin': origin, 'score': list(decoder.key(best)[:3])})

    empty = tuple(() for _ in agents)
    beam = [decoder.decode(empty, fill=False)]
    for depth in range(options['beam_depth']):
        candidates = {}
        for node in beam:
            for i, pos in decoder.extensions(node, options['branch_factor']):
                goals = [list(row) for row in node.goals]
                goals[i].append(pos)
                child = decoder.decode(goals, fill=False)
                if child.goals != node.goals:
                    candidates[child.goals] = child
        if not candidates:
            break
        beam = sorted(candidates.values(), key=lambda n: (decoder.key(n.plan), -sum(n.times), n.goals),
                      reverse=True)[:options['beam_width']]
    seeds = [visits_from_actions(board, agents, baseline.actions)] + [node.goals for node in beam]
    decoded_seeds = [decoder.decode(goals, fill=True) for goals in seeds]
    for candidate in decoded_seeds:
        consider(candidate, 'beam_seed')
    current = max(decoded_seeds, key=lambda n: decoder.key(n.plan))
    for iteration in range(options['alns_iterations']):
        operator = rng.choices(range(4), weights=weights, k=1)[0]
        rows, removed = destroy(current.goals, decoder, rng, operator, options['destroy_fraction'])
        goals = repair(rows, removed, decoder, rng)
        candidate = decoder.decode(goals, fill=True)
        before = decoder.key(best)
        consider(candidate, f'alns_{operator}')
        if decoder.key(best) > before:
            weights[operator] += 4
        if decoder.key(candidate.plan) >= decoder.key(current.plan):
            current = candidate
        elif rng.random() < .12 * (1 - iteration / max(1, options['alns_iterations'])):
            current = candidate
    # Verify the selected incumbent once more at the public boundary.
    result = simulate_day(board, agents, roads, best.actions, steps)
    return HybridPlan(best.actions, result, best.rendezvous, {
        'seed': seed, 'search': options, 'evaluated_candidates': decoder.evaluations,
        'unique_decodes': len(decoder.cache), 'operator_weights': weights,
        'improvements': history, 'baseline_score': list(decoder.key(baseline)[:3]),
        'selected_score': list(decoder.key(best)[:3]), 'fixed_work_budget': True})
