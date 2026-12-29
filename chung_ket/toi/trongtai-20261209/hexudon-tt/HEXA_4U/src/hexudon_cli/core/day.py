"""Pure, full-team simulation for one HEXUDON day.

The transition semantics originate in the project's independent Control Panel
simulator. This module neither reads API snapshots nor performs network I/O.
"""

from dataclasses import dataclass
from typing import Any


TERRAIN = {0: "plain", 1: "road", 2: "mountain", 3: "pond"}
MOVEMENT = {"plain": (2, 1), "mountain": (3, 2)}
ROAD_STEPS = {"smooth": 1, "congested": 2, "jammed": 4}


@dataclass(frozen=True)
class Spot:
    brand: int
    pos: int
    stocks: int


@dataclass(frozen=True)
class Board:
    height: int
    width: int
    cells: tuple[int, ...]
    spots: tuple[Spot, ...]
    fuel_limit: int
    day_steps: tuple[int, ...]


@dataclass(frozen=True)
class DayState:
    day: int
    step_limit: int
    positions: tuple[int, ...]
    fuels: tuple[int, ...]
    types: tuple[int, ...]
    road_state: dict[int, str]


@dataclass
class _ActiveCommand:
    remaining: int = 0
    target: int | None = None


class ReplayError(ValueError):
    """A plan cannot be simulated against this state."""

    def __init__(self, message: str, details: dict[str, Any] | None = None,
                 *, reason: str | None = None, context: dict[str, Any] | None = None):
        super().__init__(message)
        self.details = details or {}
        self.reason = reason
        self.context = context or {}


def _fail(message: str, details: dict[str, Any] | None = None, *,
          reason: str | None = None, context: dict[str, Any] | None = None) -> None:
    raise ReplayError(message, details, reason=reason, context=context)


def _raw_neighbor(pos: int, direction: int, width: int, height: int) -> int:
    if direction < 0 or direction > 5:
        return -1
    row, col = divmod(pos, width)
    even = ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (0, -1))
    odd = ((-1, -1), (-1, 0), (0, 1), (1, 0), (1, -1), (0, -1))
    dr, dc = (even if row % 2 == 0 else odd)[direction]
    row += dr
    col += dc
    if row < 0 or row >= height or col < 0 or col >= width:
        return -1
    return row * width + col


def _move_costs(board: Board, road_state: dict[int, str], pos: int, *, day: int) -> tuple[int, int]:
    terrain = TERRAIN.get(board.cells[pos])
    if terrain == "road":
        status = road_state.get(pos)
        if status not in ROAD_STEPS:
            _fail("Road cell has no supported traffic condition", {"cell": pos},
                  reason="invalid_traffic", context={"cell": pos, "day": day, "traffic": status})
        return ROAD_STEPS[status], 2
    if terrain == "pond":
        _fail("Cannot move from pond terrain", {"cell": pos},
              reason="pond_source", context={"cell": pos, "day": day})
    if terrain not in MOVEMENT:
        _fail("Unsupported terrain", {"cell": pos},
              reason="unsupported_terrain", context={"cell": pos, "terrain": board.cells[pos], "day": day})
    return MOVEMENT[terrain]


def simulate_day(board: Board, state: DayState, actions: list[list[int]]) -> dict[str, Any]:
    """Replay a full day and return state, score and diagnostics.

    Inputs must already be normalized; action values use the strict CLI contract.
    Patrols refill at the start of each step before commands begin, and again
    after arrivals at the boundary. A move's fuel is checked when its command
    starts and charged only when the move arrives, before that boundary refill.
    The caller owns board/team validation and adapts legacy inputs.
    """
    n = len(state.positions)
    if len(actions) != n:
        _fail("Action agent count does not match current team state",
              reason="action_count", context={"action_agents": len(actions), "team_agents": n})
    positions = list(state.positions)
    fuels = list(state.fuels)
    types = list(state.types)
    indices = [0] * n
    active = [_ActiveCommand() for _ in range(n)]
    road_stay: dict[int, int] = {}
    visited: list[set[int]] = [set() for _ in range(n)]
    stock_left = {spot.pos: spot.stocks for spot in board.spots}
    spots = {spot.pos: spot for spot in board.spots}
    brands: set[int] = set()
    servings = 0
    fuel_spent = [0] * n
    pending_cost = [0] * n
    refuel_events = 0
    arrivals = 0

    # The server collects at day start as well as on arrival. A spot occupied
    # at the end of yesterday's replay is therefore visited immediately.
    for i, position in enumerate(positions):
        spot = spots.get(position)
        if types[i] != 0 or spot is None:
            continue
        visited[i].add(position)
        if stock_left.get(position, 0) > 0:
            stock_left[position] -= 1
            servings += 1
            brands.add(spot.brand)

    def start(agent: int, step: int) -> None:
        action_index = indices[agent]
        if action_index >= len(actions[agent]):
            _fail("Agent action list ended before the day step limit",
                  {"agent_index": agent, "action_index": action_index, "step": step},
                  reason="actions_exhausted",
                  context={"agent": agent, "action_index": action_index,
                           "step": step + 1, "step_limit": state.step_limit, "day": state.day})
        action = actions[agent][action_index]
        indices[agent] += 1
        if type(action) is not int:
            _fail("Action must be an integer", {"agent_index": agent, "action_index": action_index},
                  reason="action_type", context={"agent": agent, "action_number": action_index + 1,
                                                  "action": action, "day": state.day})
        if action < 0:
            wait = abs(action)
            if wait <= 0:
                _fail("Wait action must be negative", {"agent_index": agent, "action_index": action_index},
                      reason="invalid_wait", context={"agent": agent, "action_number": action_index + 1,
                                                       "action": action, "day": state.day})
            active[agent] = _ActiveCommand(wait)
            return
        source = positions[agent]
        if action > 5:
            _fail("Direction must be in the range 0..5", {"agent_index": agent, "action_index": action_index},
                  reason="invalid_direction", context={"agent": agent, "action_number": action_index + 1,
                                                        "direction": action, "source": source, "day": state.day})
        move_steps, fuel_cost = _move_costs(board, state.road_state, source, day=state.day)
        target = _raw_neighbor(positions[agent], action, board.width, board.height)
        if target < 0:
            _fail("Move leaves the board", {"agent_index": agent, "action_index": action_index,
                                             "step": step, "from": source, "direction": action},
                  reason="out_of_bounds", context={"agent": agent, "action_number": action_index + 1,
                                                    "source": source, "direction": action,
                                                    "step": step + 1, "day": state.day})
        if board.cells[target] == 3:
            _fail("Move enters pond terrain", {"agent_index": agent, "action_index": action_index,
                                                "step": step, "to": target},
                  reason="pond_target", context={"agent": agent, "action_number": action_index + 1,
                                                  "source": source, "target": target,
                                                  "direction": action, "step": step + 1, "day": state.day})
        if types[agent] == 0:
            if fuels[agent] < fuel_cost:
                _fail("Insufficient fuel for move", {"agent_index": agent, "action_index": action_index,
                                                     "step": step, "fuel": fuels[agent],
                                                     "required_fuel": fuel_cost},
                      reason="insufficient_fuel", context={"agent": agent, "action_number": action_index + 1,
                                                           "source": source, "direction": action,
                                                           "fuel": fuels[agent], "required_fuel": fuel_cost,
                                                           "step": step + 1, "day": state.day})
            pending_cost[agent] = fuel_cost
        active[agent] = _ActiveCommand(move_steps, target)

    def refill() -> None:
        nonlocal refuel_events
        refuelers = [i for i, kind in enumerate(types) if kind == 1]
        for patrol in (i for i, kind in enumerate(types) if kind == 0):
            if any(positions[r] == positions[patrol] for r in refuelers) and fuels[patrol] < board.fuel_limit:
                fuels[patrol] = board.fuel_limit
                refuel_events += 1

    for step in range(state.step_limit):
        refill()
        for i in range(n):
            if active[i].remaining <= 0:
                start(i, step)
        for position in positions:
            if board.cells[position] == 1:
                road_stay[position] = road_stay.get(position, 0) + 1
        completed: list[int] = []
        for i in range(n):
            active[i].remaining -= 1
            if active[i].remaining == 0 and active[i].target is not None:
                completed.append(i)
        for i in completed:
            fuels[i] -= pending_cost[i]
            fuel_spent[i] += pending_cost[i]
            pending_cost[i] = 0
            positions[i] = int(active[i].target)
            arrivals += 1
            spot = spots.get(positions[i])
            if types[i] != 0 or spot is None or positions[i] in visited[i]:
                continue
            visited[i].add(positions[i])
            if stock_left.get(positions[i], 0) <= 0:
                continue
            stock_left[positions[i]] -= 1
            servings += 1
            brands.add(spot.brand)
        refill()

    for agent in range(n):
        if active[agent].remaining != 0:
            _fail("Final action remains incomplete at end of day",
                  {"agent_index": agent, "remaining_steps": active[agent].remaining},
                  reason="action_incomplete", context={"agent": agent,
                                                        "remaining_steps": active[agent].remaining,
                                                        "step_limit": state.step_limit, "day": state.day})
        if indices[agent] != len(actions[agent]):
            _fail("Action list contains commands after the day step limit",
                  {"agent_index": agent, "unused_actions": len(actions[agent]) - indices[agent]},
                  reason="actions_unused", context={"agent": agent,
                                                     "unused_actions": len(actions[agent]) - indices[agent],
                                                     "step_limit": state.step_limit, "day": state.day})
    return {
        "positions": positions, "fuels": fuels, "types": types,
        "brands": sorted(brands), "servings": servings,
        "road_stay": road_stay, "stock_left": stock_left,
        "fuel_spent": fuel_spent, "refuel_events": refuel_events,
        "arrivals": arrivals, "visited_spots_per_agent": [len(value) for value in visited],
    }
