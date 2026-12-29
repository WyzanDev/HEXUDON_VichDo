"""Deterministic-work Beam + ALNS over visit lists and mobile refuelling events.

This first implementation uses the established movement oracle. It does not claim
to implement BOA*, D* Lite, or a multi-day forecast.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import random

from .greedy import Plan, Schedule, plan_day as greedy_day
from .models import Agent, Board, Kind
from .routing import Route, Router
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


@dataclass(frozen=True)
class Leg:
    """AFR (24/11): one leg of a patrol's look-ahead window. idx = position in the window, fuel = fuel on arrival."""
    idx: int
    cell: int
    route: Route
    eta: int
    fuel: int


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
    # AFR (24/11, runs/tanker-schedule-20261124/DESIGN.md §1b): arrive-first rendezvous. When the projected fuel runs
    # out within the patrol's next afr_k goals, meet the tanker at one of those goals where the tanker (leaving from its
    # free time) arrives no later than the patrol; least tanker travel first. afr_k = 0 is R9 (no AFR code runs).
    afr_k = 0
    afr_theta = None  # projected fuel floor at the window end (share of tank); None -> self.threshold
    afr_maxfill = 0.6  # skip a candidate meeting whose patrol fuel on arrival is above this share
    afr_edf = True  # EDF guard against the other patrols' projected deadlines
    afr_late = True  # tanker leaves as late as possible (waits where it is, then drives)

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
        self.afr_stats = {'checked': 0, 'fired': 0, 'no_candidate': 0, 'edf_blocked': 0}

    def _afr_legs(self, pos, time, fuel, window, visited, stock):
        """Chain feasible legs over `window`; goals already visited (also on an earlier leg of this window) or out of
        stock are skipped as visit() would. Returns (legs, broke): broke = a leg was infeasible (chain stopped)."""
        legs, seen = [], set(visited)
        for idx, g in enumerate(window):
            if g in seen or stock.get(g, 0) <= 0:
                continue
            route = self.router.feasible(pos, g, self.steps - time, fuel)
            if route is None:
                return legs, True
            time, fuel, pos = time + route.time, fuel - route.fuel, g
            seen.update(route.cells[1:])
            legs.append(Leg(idx, g, route, time, fuel))
        return legs, False

    def _afr_run_out(self, legs, broke):
        theta = Decoder.afr_theta if Decoder.afr_theta is not None else self.threshold
        return broke or (bool(legs) and legs[-1].fuel < theta * self.board.fuel_limit)

    def _afr_deadline(self, q, schedules, signature, cursors, stock, memo):
        """(ETA, cell) of the last feasible goal in q's next afr_k goals if q runs out inside them, else None."""
        car = schedules[q]
        key = q, car.pos, car.time, car.fuel, cursors[q]
        if key not in memo:
            out = None
            window = list(signature[q][cursors[q]:cursors[q] + Decoder.afr_k])
            if window:
                legs, broke = self._afr_legs(car.pos, car.time, car.fuel, window, car.visited, stock)
                if self._afr_run_out(legs, broke):
                    out = (legs[-1].eta, legs[-1].cell) if legs else (car.time, car.pos)
            memo[key] = out
        return memo[key]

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
                        choices.append((rank, j, pos, finish, approach, service))
            if not choices:
                return False
            if Decoder.station_slack >= 0:
                earliest = min(c[0][0] for c in choices)
                near = [c for c in choices if c[0][0] <= earliest + Decoder.station_slack]
                _, j, pos, finish, approach, service = min(near, key=lambda x: (x[5].time, x[0]))
            else:
                _, j, pos, finish, approach, service = min(choices, key=lambda x: x[0])
            move(i, approach)
            move(j, service)
            schedules[i].wait_until(finish)
            schedules[j].wait_until(finish)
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
        afr_memo = {}

        def travel(source, target):
            if source == target:
                return 0
            route = router.route(source, target)
            return None if route is None else route.time

        def violates_edf(i, j, cell, eta):
            # Do not lock tanker j at (cell, eta) when another patrol q could be served before its projected deadline
            # now, but no longer after this commitment.
            tanker = schedules[j]
            for q in self.patrols:
                if q == i:
                    continue
                dl = self._afr_deadline(q, schedules, signature, cursors, stock, afr_memo)
                if dl is None:
                    continue
                d_q, cell_q = dl
                now = travel(tanker.pos, cell_q)
                if now is None or d_q < tanker.time + now:
                    continue
                after = travel(cell, cell_q)
                if after is None or d_q < eta + after:
                    return True
            return False

        def afr_visit(i, window):
            car = schedules[i]
            legs, broke = self._afr_legs(car.pos, car.time, car.fuel, window, car.visited, stock)
            if not legs or not self._afr_run_out(legs, broke):
                return None
            self.afr_stats['checked'] += 1
            limit = b.fuel_limit
            choices = []
            for k, leg in enumerate(legs):
                if leg.fuel > Decoder.afr_maxfill * limit:
                    continue
                for j in self.tankers:
                    tanker = schedules[j]
                    service = None
                    if tanker.pos != leg.cell:
                        service = router.route(tanker.pos, leg.cell)
                        if service is None:
                            continue
                    tr = service.time if service is not None else 0
                    if tanker.time + tr > leg.eta:
                        continue  # the tanker would not be first
                    if Decoder.afr_edf and violates_edf(i, j, leg.cell, leg.eta):
                        self.afr_stats['edf_blocked'] += 1
                        continue
                    choices.append(((tr, -leg.eta, j, leg.cell), k, j, service))
            if not choices:
                self.afr_stats['no_candidate'] += 1
                return None
            _, k, j, service = min(choices, key=lambda c: c[0])
            leg = legs[k]
            if service is not None:
                if Decoder.afr_late:
                    schedules[j].wait_until(leg.eta - service.time)
                move(j, service)
            schedules[j].wait_until(leg.eta)
            for step in legs[:k + 1]:
                move(i, step.route)
                realized[i].append(step.cell)
            schedules[i].fuel = limit
            meetings.append({'patrol': i, 'refueler': j, 'pos': leg.cell, 'step': leg.eta, 'afr': True})
            self.afr_stats['fired'] += 1
            return leg.idx + 1

        while True:
            eligible = [i for i in self.patrols if cursors[i] < len(signature[i])]
            if not eligible:
                break
            i = min(eligible, key=lambda j: (schedules[j].time, j))
            target = signature[i][cursors[i]]
            if Decoder.afr_k:
                consumed = afr_visit(i, list(signature[i][cursors[i]:cursors[i] + Decoder.afr_k]))
                if consumed is not None:
                    cursors[i] += consumed
                    continue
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
                if Decoder.afr_k and afr_visit(i, [pos]) is not None:
                    continue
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
