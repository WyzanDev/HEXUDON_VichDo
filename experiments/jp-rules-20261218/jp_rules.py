"""HEXUDON day and match rules as the Japanese 37th KOSEN PROCON server applies them.

Source: Q&A その1 A6, A7, A10, A22, A25-A27, A48, A53, A55 and the Q6 supplement with its step table
(docs/reference/kosen37-takamatsu/). Per step k = 1..N the reflection phase runs, in this order:

  1.1 fuel: a move that completes at step k costs its fuel now (terrain of the source cell); a patrol with
      less fuel than that makes the whole plan invalid;
  1.2 move: positions update;
  1.3 udon: a patrol on a spot it has not taken from today takes one serving if stock is left
      (lower agent index first);
  1.4 refuel: a patrol on the same cell as any refueler is filled to the limit;
  1.5 traffic: every agent (refuelers too) on a road cell adds one stay to that cell.

Then, for k = 0..N-1, the action phase starts the next action of each idle agent (a move takes the steps of its
source cell under today's road status; a wait -w takes w steps). Step 0 has only the action phase, so a patrol
standing on a spot at dawn takes its serving at step 1 if it is still there; the last step has only the reflection
phase. A plan that does not fill exactly N steps, leaves the board, enters a pond or runs out of fuel is rejected
whole (A6); a team without a valid plan waits all day (A55); a team without a type selection gets all patrols (A53).

Road status for day d: (stays of day d-1 + stays of day d-2, all teams) / players, compared with the busy and jammed
thresholds (status 0 below busy, 1 below jammed, 2 otherwise).
"""
from __future__ import annotations

from dataclasses import dataclass, field

PLAIN, ROAD, MOUNTAIN, POND = 0, 1, 2, 3
ROAD_STEPS = {0: 1, 1: 2, 2: 4}
# even rows are shifted right (A1); direction 0 upper-left, 1 upper-right, 2 right, 3 lower-right, 4 lower-left, 5 left
_EVEN = ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (0, -1))
_ODD = ((-1, -1), (-1, 0), (0, 1), (1, 0), (1, -1), (0, -1))


class InvalidPlan(ValueError):
    def __init__(self, reason: str, **context):
        super().__init__(f"{reason} {context}" if context else reason)
        self.reason = reason
        self.context = context


@dataclass(frozen=True)
class Board:
    width: int
    height: int
    cells: tuple[int, ...]
    spots: dict[int, tuple[int, int]]          # cell -> (brand, stock)
    fuel_limit: int

    @classmethod
    def from_config(cls, cfg: dict) -> "Board":
        m = cfg["map"]
        cells = m["cells"]
        if cells and isinstance(cells[0], list):
            cells = [c for row in cells for c in row]
        return cls(int(m["width"]), int(m["height"]), tuple(int(c) for c in cells),
                   {int(s["pos"]): (int(s["brand"]), int(s["stocks"])) for s in cfg["spots"]},
                   int(cfg.get("fuelLimits", cfg.get("fuelLimit"))))

    def neighbor(self, pos: int, d: int) -> int:
        if not 0 <= d <= 5:
            return -1
        r, c = divmod(pos, self.width)
        dr, dc = (_EVEN if r % 2 == 0 else _ODD)[d]
        r, c = r + dr, c + dc
        if not (0 <= r < self.height and 0 <= c < self.width):
            return -1
        return r * self.width + c

    def move_cost(self, pos: int, status: dict[int, int]) -> tuple[int, int]:
        t = self.cells[pos]
        if t == ROAD:
            return ROAD_STEPS[int(status.get(pos, 0))], 2
        if t == MOUNTAIN:
            return 3, 2
        return 2, 1

    @property
    def roads(self) -> list[int]:
        return [i for i, t in enumerate(self.cells) if t == ROAD]


@dataclass
class DayResult:
    positions: list[int]
    fuels: list[int]
    brands: set[int]
    servings: int
    stays: dict[int, int]                       # road cell -> stays (all cells when count_all)
    collected: list[list[int]] = field(default_factory=list)   # per agent: cells it took a serving from


def simulate_day(board: Board, positions, fuels, kinds, status: dict[int, int], actions, steps: int,
                 count_all: bool = False) -> DayResult:
    n = len(positions)
    if not isinstance(actions, list) or len(actions) != n:
        raise InvalidPlan("action_count", expected=n)
    for row in actions:
        if not isinstance(row, list) or any(type(a) is not int or a == 0 and False for a in row):
            raise InvalidPlan("action_type")
    pos = [int(p) for p in positions]
    fuel = [int(f) if k == 0 else 0 for f, k in zip(fuels, kinds)]
    kinds = [int(k) for k in kinds]
    idx = [0] * n
    left = [0] * n                 # steps until the current action completes
    target = [-1] * n              # destination of the current move, -1 for a wait
    cost = [0] * n
    stock = {c: s for c, (b, s) in board.spots.items()}
    taken: list[set[int]] = [set() for _ in range(n)]
    brands: set[int] = set()
    servings = 0
    stays: dict[int, int] = {}
    collected: list[list[int]] = [[] for _ in range(n)]

    def action_phase(step: int) -> None:
        for i in range(n):
            if left[i] > 0:
                continue
            if idx[i] >= len(actions[i]):
                raise InvalidPlan("actions_exhausted", agent=i, step=step)
            a = actions[i][idx[i]]
            idx[i] += 1
            if a < 0:
                left[i], target[i], cost[i] = -a, -1, 0
            else:
                nxt = board.neighbor(pos[i], a)
                if nxt < 0:
                    raise InvalidPlan("out_of_bounds", agent=i, step=step, source=pos[i], direction=a)
                if board.cells[nxt] == POND:
                    raise InvalidPlan("pond_target", agent=i, step=step, target=nxt)
                dur, f = board.move_cost(pos[i], status)
                left[i], target[i], cost[i] = dur, nxt, (f if kinds[i] == 0 else 0)
            if step + left[i] > steps:
                raise InvalidPlan("crosses_day_end", agent=i, step=step)

    action_phase(0)
    for step in range(1, steps + 1):
        done = []
        for i in range(n):
            left[i] -= 1
            if left[i] == 0:
                done.append(i)
        for i in done:                                   # 1.1 fuel
            if target[i] >= 0 and kinds[i] == 0:
                if fuel[i] < cost[i]:
                    raise InvalidPlan("insufficient_fuel", agent=i, step=step, fuel=fuel[i], required=cost[i])
                fuel[i] -= cost[i]
        for i in done:                                   # 1.2 move
            if target[i] >= 0:
                pos[i] = target[i]
        for i in range(n):                               # 1.3 udon, lower index first
            if kinds[i] != 0 or pos[i] not in board.spots or pos[i] in taken[i]:
                continue
            if stock[pos[i]] > 0:
                taken[i].add(pos[i])
                stock[pos[i]] -= 1
                servings += 1
                brands.add(board.spots[pos[i]][0])
                collected[i].append(pos[i])
        tanker = {pos[j] for j in range(n) if kinds[j] == 1}
        for i in range(n):                               # 1.4 refuel
            if kinds[i] == 0 and pos[i] in tanker:
                fuel[i] = board.fuel_limit
        for i in range(n):                               # 1.5 traffic
            if count_all or board.cells[pos[i]] == ROAD:
                stays[pos[i]] = stays.get(pos[i], 0) + 1
        if step < steps:
            action_phase(step)
    for i in range(n):
        if idx[i] != len(actions[i]):
            raise InvalidPlan("actions_unused", agent=i, unused=len(actions[i]) - idx[i])
    return DayResult(pos, [f if k == 0 else 0 for f, k in zip(fuel, kinds)], brands, servings, stays, collected)


def statuses(board: Board, prev1: dict | None, prev2: dict | None, players: int, busy: int, jammed: int) -> dict:
    out = {}
    for c in board.roads:
        traffic = ((prev1 or {}).get(c, 0) + (prev2 or {}).get(c, 0)) / max(1, players)
        out[c] = 0 if traffic < busy else (1 if traffic < jammed else 2)
    return out


def q6_example() -> dict:
    """The official Q6 supplement case and its published final state."""
    board = Board(4, 1, (ROAD, ROAD, PLAIN, PLAIN), {2: (0, 4)}, 3)
    positions = [0, 0, 0, 0, 2, 3, 3, 2]
    kinds = [0] * 7 + [1]
    actions = [[2, 2, 2, -1], [-1, 2, 2, 2], [-2, 2, 2, -1], [-3, 2, -2], [5, 5, -2], [5, 5, -2], [-2, 5, 5],
               [5, 5, -2]]
    return dict(board=board, positions=positions, fuels=[3] * 7 + [0], kinds=kinds, status={0: 0, 1: 1},
                actions=actions, steps=6,
                expect=dict(positions=[3, 3, 2, 1, 0, 1, 1, 0], fuels=[0, 0, 1, 1, 3, 1, 1],
                            servings_per_agent=[1, 1, 0, 0, 1, 1, 0], stays={0: 12, 1: 17, 2: 12, 3: 7}))
