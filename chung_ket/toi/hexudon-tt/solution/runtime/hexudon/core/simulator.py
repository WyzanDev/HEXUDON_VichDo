from __future__ import annotations

from dataclasses import dataclass, field
from collections import Counter

from hexudon.core.models import Agent, Board, Kind, Terrain


class InvalidPlan(ValueError):
    """The entire submitted day must be rejected, not silently truncated."""


@dataclass
class DayResult:
    agents: list[Agent]
    servings: int
    brands: set[int]
    stock: dict[int, int]
    traffic: Counter
    frames: list[dict] = field(default_factory=list)


class FixedTankerReplay:
    """Replay individual patrol commands against a cached tanker schedule."""

    def __init__(self, board, roads, tankers, actions, steps):
        self.board, self.roads, self.steps = board, roads, steps
        trace = simulate_day(board, tankers, roads, actions, steps, capture=True)
        self.occupancy = {}
        for frame in trace.frames:
            bit = 1 << frame['step']
            for agent in frame['agents']:
                pos = agent['cell']
                self.occupancy[pos] = self.occupancy.get(pos, 0) | bit
        self.moves = {}

    def _refills(self, pos, start, stop):
        # A car may refuel at any occupied integer frame in [start, stop).
        return (self.occupancy.get(pos, 0) >> start) & ((1 << (stop - start)) - 1)

    def _move(self, pos, command):
        key = pos, command
        if key not in self.moves:
            dest = self.board.neighbor(pos, command)
            if dest is None:
                raise InvalidPlan("Illegal direction in patrol route")
            self.moves[key] = (dest, *self.board.costs(pos, self.roads))
        return self.moves[key]

    def patrol(self, agent, commands):
        if not isinstance(commands, list) or any(type(command) is not int or command > 5
                                                 for command in commands):
            raise InvalidPlan("Commands must be directions 0..5 or negative waits")
        board, steps = self.board, self.steps
        pos, fuel = agent.pos, agent.fuel
        if not 0 <= pos < len(board.cells) or board.cells[pos] == Terrain.POND:
            raise InvalidPlan("Agent starts outside passable map")
        if not 0 <= fuel <= board.fuel_limit:
            raise InvalidPlan("Invalid starting fuel")
        visited = set()
        elapsed = 0
        for command in commands:
            if command < 0:
                dest, duration, cost = pos, -command, 0
            else:
                dest, duration, cost = self._move(pos, command)
            end = elapsed + duration
            if end > steps:
                raise InvalidPlan("Command crosses the day boundary")
            if self._refills(pos, elapsed, elapsed + 1):
                fuel = board.fuel_limit
            if fuel < cost:
                raise InvalidPlan("Insufficient fuel at command start")
            if self._refills(pos, elapsed + 1, end):
                fuel = board.fuel_limit
            fuel -= cost
            if end > 1 and pos in board.spots:
                visited.add(pos)
            pos, elapsed = dest, end
            if self._refills(pos, end, end + 1):
                fuel = board.fuel_limit
            if pos in board.spots:
                visited.add(pos)
        if elapsed < steps:
            if self._refills(pos, elapsed, steps + 1):
                fuel = board.fuel_limit
            if pos in board.spots:
                visited.add(pos)
        return Agent(agent.kind, pos, fuel), visited


def simulate_day(board: Board, agents: list[Agent], roads: dict[int, int],
                 actions: list[list[int]], steps: int, *, capture: bool = False) -> DayResult:
    if len(actions) != len(agents):
        raise InvalidPlan("actions must contain one row per agent")
    if steps < 0:
        raise InvalidPlan("Negative day length")
    for row in actions:
        if not isinstance(row, list) or any(type(x) is not int or x > 5 for x in row):
            raise InvalidPlan("Commands must be directions 0..5 or negative waits")
    cars = [a.copy() for a in agents]
    for car in cars:
        if not 0 <= car.pos < len(board.cells) or board.cells[car.pos] == Terrain.POND:
            raise InvalidPlan("Agent starts outside passable map")
        if car.kind == Kind.PATROL and not 0 <= car.fuel <= board.fuel_limit:
            raise InvalidPlan("Invalid starting fuel")
    stock = {p: s.stocks for p, s in board.spots.items()}
    visited: list[set[int]] = [set() for _ in cars]
    brands: set[int] = set()
    traffic: Counter = Counter()
    frames: list[dict] = []
    servings = 0
    indexes = [0] * len(cars)
    remaining = [0] * len(cars)
    destinations = [a.pos for a in cars]
    fuel_costs = [0] * len(cars)

    def frame(step: int, collected: list[int]):
        if capture:
            frames.append({"step": step, "agents": [
                {"cell": a.pos, "fuel": a.fuel if a.kind == Kind.PATROL else 0,
                 "type": "patrol" if a.kind == Kind.PATROL else "refuel"} for a in cars],
                "collected": collected, "servings": servings, "types": len(brands)})

    def refuel():
        tanker_cells = {a.pos for a in cars if a.kind == Kind.REFUEL}
        for car in cars:
            if car.kind == Kind.PATROL and car.pos in tanker_cells:
                car.fuel = board.fuel_limit

    frame(0, [])
    for step in range(steps):
        refuel()
        for i, car in enumerate(cars):
            if remaining[i] == 0 and indexes[i] < len(actions[i]):
                command = actions[i][indexes[i]]
                indexes[i] += 1
                if command < 0:
                    duration, dest, fuel = -command, car.pos, 0
                else:
                    dest = board.neighbor(car.pos, command)
                    if dest is None:
                        raise InvalidPlan(f"Agent {i}, step {step}: illegal direction {command} at {car.pos}")
                    duration, fuel = board.costs(car.pos, roads)
                    if car.kind == Kind.REFUEL:
                        fuel = 0
                if step + duration > steps:
                    raise InvalidPlan(f"Agent {i}, step {step}: command crosses the day boundary")
                if car.fuel < fuel:
                    raise InvalidPlan(f"Agent {i}, step {step}: insufficient fuel")
                remaining[i], destinations[i], fuel_costs[i] = duration, dest, fuel
            if board.cells[car.pos] == Terrain.ROAD:
                traffic[car.pos] += 1
        for i, car in enumerate(cars):
            if remaining[i]:
                remaining[i] -= 1
                if remaining[i] == 0:
                    car.pos = destinations[i]
                    car.fuel -= fuel_costs[i]
        refuel()
        collected = []
        for i, car in enumerate(cars):
            if car.kind == Kind.PATROL and car.pos in stock and car.pos not in visited[i]:
                visited[i].add(car.pos)
                if stock[car.pos] > 0:
                    stock[car.pos] -= 1
                    servings += 1
                    brands.add(board.spots[car.pos].brand)
                    collected.append(car.pos)
        frame(step + 1, collected)
    if any(indexes[i] != len(row) for i, row in enumerate(actions)):
        raise InvalidPlan("Plan contains commands after the end of the day")
    return DayResult(cars, servings, brands, stock, traffic, frames)


def pad_day_actions(board: Board, agents: list[Agent], roads: dict[int, int],
                    actions: list[list[int]], steps: int) -> list[list[int]]:
    """Make implicit end-of-day waits explicit for the server's exact-step API."""
    simulate_day(board, agents, roads, actions, steps)
    padded = []
    for agent, commands in zip(agents, actions, strict=True):
        pos, used = agent.pos, 0
        row = list(commands)
        for command in row:
            if command < 0:
                used -= command
            else:
                used += board.costs(pos, roads)[0]
                pos = board.neighbor(pos, command)
        if used < steps:
            row.append(-(steps - used))
        padded.append(row)
    return padded


def next_roads(board: Board, history: list[Counter], *, players: int | None = None) -> dict[int, int]:
    """History counters must include ALL teams; local-only prediction is a forecast."""
    count = board.players if players is None else players
    if count < 1:
        raise ValueError("players must be positive")
    totals = sum(history[-2:], Counter())
    return {p: 2 if totals[p] / count >= board.jammed_threshold else
            1 if totals[p] / count >= board.busy_threshold else 0
            for p, t in enumerate(board.cells) if t == Terrain.ROAD}
