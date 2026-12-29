from __future__ import annotations

from dataclasses import dataclass, field
from collections import Counter

from .models import Agent, Board, Kind, Terrain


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


def next_roads(board: Board, history: list[Counter], *, players: int | None = None) -> dict[int, int]:
    """History counters must include ALL teams; local-only prediction is a forecast."""
    count = board.players if players is None else players
    if count < 1:
        raise ValueError("players must be positive")
    totals = sum(history[-2:], Counter())
    return {p: 2 if totals[p] / count >= board.jammed_threshold else
            1 if totals[p] / count >= board.busy_threshold else 0
            for p, t in enumerate(board.cells) if t == Terrain.ROAD}
