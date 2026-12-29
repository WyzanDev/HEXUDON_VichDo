from __future__ import annotations

from dataclasses import dataclass, field

import os as _os
from .models import Agent, Board, Kind
from .routing import Router, Route
from .simulator import DayResult, simulate_day


@dataclass
class Schedule:
    pos: int
    fuel: int
    time: int = 0
    actions: list[int] = field(default_factory=list)
    visited: set[int] = field(default_factory=set)

    def wait_until(self, time: int):
        if time > self.time:
            wait = time - self.time
            if self.actions and self.actions[-1] < 0:
                self.actions[-1] -= wait
            else:
                self.actions.append(-wait)
            self.time = time

    def move(self, route: Route, *, patrol: bool):
        self.actions.extend(route.directions)
        self.time += route.time
        self.pos = route.cells[-1]
        if patrol:
            self.fuel -= route.fuel


@dataclass
class Plan:
    actions: list[list[int]]
    result: DayResult
    rendezvous: list[dict]


def select_kinds(board: Board, refuelers: int = 1, policy: str = 'first') -> list[int]:
    if not 0 <= refuelers < len(board.starts):
        raise ValueError("refuelers must leave at least one patrol")
    if policy not in ('first', 'last', 'central'):
        raise ValueError('Unknown role-selection policy')
    order = list(range(len(board.starts)))
    if policy == 'last':
        order.reverse()
    elif policy == 'central':
        router = Router(board, {})
        def centrality(i):
            routes = [router.route(board.starts[i], p) for p in board.starts]
            return sum(r.time if r else 10**9 for r in routes), i
        order.sort(key=centrality)
    selected = set(order[:refuelers])
    return [int(Kind.REFUEL if i in selected else Kind.PATROL) for i in range(len(board.starts))]


def plan_day(board: Board, agents: list[Agent], roads: dict[int, int], steps: int,
             *, collected_brands: set[int] | None = None,
             refuel_threshold: float = 0.25) -> Plan:
    if not 0 <= refuel_threshold <= 1:
        raise ValueError("refuel_threshold must be between 0 and 1")
    router = Router(board, roads)
    schedules = [Schedule(a.pos, a.fuel) for a in agents]
    patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
    tankers = [i for i, a in enumerate(agents) if a.kind == Kind.REFUEL]
    stocks = {p: s.stocks for p, s in board.spots.items()}
    global_brands = set(collected_brands or ())
    today: set[int] = set()
    meetings = []

    def reserve(i: int, cells):
        for pos in cells:
            s = schedules[i]
            if pos in board.spots and pos not in s.visited:
                s.visited.add(pos)
                if stocks[pos] > 0:
                    stocks[pos] -= 1
                    today.add(board.spots[pos].brand)
                    global_brands.add(board.spots[pos].brand)

    if steps:
        for i in patrols:
            reserve(i, [schedules[i].pos])

    def support(i: int) -> bool:
        p = schedules[i]
        choices = []
        for j in tankers:
            tanker = schedules[j]
            route = router.route(tanker.pos, p.pos)
            if route:
                finish = max(p.time, tanker.time + route.time) + (1 if _os.environ.get('HEXUDON_R1', '1') == '0' else 0)
                if finish < steps:
                    choices.append((finish, j, route))
        if not choices:
            return False
        finish, j, route = min(choices, key=lambda x: (x[0], x[1]))
        tanker = schedules[j]
        tanker.move(route, patrol=False)
        tanker.wait_until(finish)
        p.wait_until(finish)
        p.fuel = board.fuel_limit
        meetings.append({"patrol": i, "refueler": j, "pos": p.pos, "step": finish})
        return True

    # Each successful move consumes a new per-agent spot visit; support resets fuel.
    for _ in range(max(1, len(board.spots) * max(1, len(patrols)) * 4)):
        candidates = []
        needs_support = []
        for i in patrols:
            p = schedules[i]
            remaining = steps - p.time
            reachable_after_refill = False
            has_candidate = False
            for pos, spot in board.spots.items():
                if pos in p.visited or stocks[pos] <= 0:
                    continue
                route = router.feasible(p.pos, pos, remaining, p.fuel)
                if route:
                    has_candidate = True
                    # Match-wide variety, then daily variety, then portions.
                    # Within each class prefer the earliest arrival across all cars.
                    rank = (int(spot.brand not in global_brands), int(spot.brand not in today),
                            -(p.time + route.time), -route.time, -route.fuel, -i, -pos)
                    candidates.append((rank, i, route))
                elif router.feasible(p.pos, pos, remaining, board.fuel_limit):
                    reachable_after_refill = True
            if p.fuel < board.fuel_limit and (reachable_after_refill or has_candidate):
                if not has_candidate or p.fuel < board.fuel_limit * refuel_threshold:
                    needs_support.append((p.fuel, p.time, i))
        supported = False
        for _, _, i in sorted(needs_support):
            if support(i):
                supported = True
                break
        if supported:
            continue
        if not candidates:
            break
        _, i, route = max(candidates, key=lambda x: x[0])
        schedules[i].move(route, patrol=True)
        reserve(i, route.cells[1:])

    # Put unused tanker time toward the next day's lowest-fuel patrol.
    for j in tankers:
        tanker = schedules[j]
        choices = []
        for i in patrols:
            p = schedules[i]
            route = router.route(tanker.pos, p.pos)
            if route and max(tanker.time + route.time, p.time) + (1 if _os.environ.get('HEXUDON_R1', '1') == '0' else 0) <= steps:
                choices.append((p.fuel, route.time, i, route))
        if choices:
            _, _, i, route = min(choices, key=lambda x: x[:3])
            tanker.move(route, patrol=False)
            schedules[i].wait_until(steps)
        tanker.wait_until(steps)
    for s in schedules:
        s.wait_until(steps)
    actions = [s.actions for s in schedules]
    # This is mandatory: a heuristic must never send an unvalidated plan.
    result = simulate_day(board, agents, roads, actions, steps)
    return Plan(actions, result, meetings)
