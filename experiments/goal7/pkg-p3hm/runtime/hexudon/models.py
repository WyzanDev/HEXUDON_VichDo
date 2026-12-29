from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Any


class Terrain(IntEnum):
    PLAIN = 0
    ROAD = 1
    MOUNTAIN = 2
    POND = 3


class Kind(IntEnum):
    PATROL = 0
    REFUEL = 1


DIRECTION_NAMES = ("NW", "NE", "E", "SE", "SW", "W")


@dataclass(frozen=True)
class Spot:
    pos: int
    brand: int
    stocks: int


@dataclass
class Agent:
    kind: Kind
    pos: int
    fuel: int = 0

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Agent:
        kind = data.get("kind", data.get("type", 0))
        if isinstance(kind, str):
            kind = {"patrol": 0, "refuel": 1}[kind]
        return cls(Kind(kind), int(data.get("pos", data.get("cell", 0))),
                   int(data.get("fuel") or 0))

    def copy(self) -> Agent:
        return Agent(self.kind, self.pos, self.fuel)


@dataclass
class Board:
    width: int
    height: int
    cells: list[int]
    spots: dict[int, Spot]
    starts: list[int]
    fuel_limit: int
    day_steps: list[int]
    busy_threshold: float
    jammed_threshold: float
    players: int = 1

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Board:
        m = data["map"]
        h, w = int(m["height"]), int(m["width"])
        if len(m["cells"]) != h or any(len(row) != w for row in m["cells"]):
            raise ValueError("Map dimensions do not match cells")
        cells = [int(x) for row in m["cells"] for x in row]
        if any(x not in range(4) for x in cells):
            raise ValueError("Unknown terrain code")
        board = cls(w, h, cells, {s["pos"]: Spot(**s) for s in data["spots"]},
                    list(data.get("agents", [])), int(data["fuelLimits"]),
                    list(data["daySteps"]), float(data["busyThreshold"]),
                    float(data["jammedThreshold"]), int(data.get("players", 1)))
        if board.fuel_limit <= 0 or any(t <= 0 for t in board.day_steps):
            raise ValueError("Fuel capacity and day steps must be positive")
        for pos in board.starts + list(board.spots):
            if not 0 <= pos < w * h or board.cells[pos] != Terrain.PLAIN:
                raise ValueError(f"Start/spot {pos} must be on a plain")
        return board

    def neighbor(self, pos: int, direction: int) -> int | None:
        if not 0 <= pos < len(self.cells) or not 0 <= direction < 6:
            return None
        row, col = divmod(pos, self.width)
        p = row % 2
        dr, dc = ((-1, -p), (-1, 1-p), (0, 1), (1, 1-p), (1, -p), (0, -1))[direction]
        r, c = row + dr, col + dc
        if not (0 <= r < self.height and 0 <= c < self.width):
            return None
        dest = r * self.width + c
        return None if self.cells[dest] == Terrain.POND else dest

    def neighbors(self, pos: int):
        for direction in range(6):
            dest = self.neighbor(pos, direction)
            if dest is not None:
                yield direction, dest

    def costs(self, pos: int, roads: dict[int, int]) -> tuple[int, int]:
        terrain = self.cells[pos]
        if terrain == Terrain.PLAIN:
            return 2, 1
        if terrain == Terrain.MOUNTAIN:
            return 3, 2
        if terrain == Terrain.ROAD:
            status = roads.get(pos, 0)
            if status not in (0, 1, 2):
                raise ValueError(f"Invalid road status {status}")
            return (1, 2, 4)[status], 2
        raise ValueError(f"Cell {pos} is impassable")

    def initial_agents(self, kinds: list[int]) -> list[Agent]:
        if len(kinds) != len(self.starts):
            raise ValueError("One agent kind is required for each start")
        return [Agent(Kind(k), pos, self.fuel_limit if k == Kind.PATROL else 0)
                for k, pos in zip(kinds, self.starts)]


def road_statuses(data: dict[str, Any]) -> dict[int, int]:
    if "traffics" in data:
        return {int(x["pos"]): int(x["status"]) for x in data["traffics"]}
    return {int(k): int(v) for k, v in data.get("road_condition", {}).items()}
