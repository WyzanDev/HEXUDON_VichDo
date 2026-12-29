"""Static game description and the traffic rule shared by the offline simulator and the driver."""
from __future__ import annotations

from dataclasses import dataclass, field

STATUS_NAMES = ("smooth", "congested", "jammed")
ROAD_STEPS = (1, 2, 4)
EVEN = ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (0, -1))
ODD = ((-1, -1), (-1, 0), (0, 1), (1, 0), (1, -1), (0, -1))


@dataclass
class Game:
    height: int
    width: int
    cells: list[int]                 # flat, row-major; 0 plain 1 road 2 mountain 3 pond
    spots: list[dict]                # {"brand", "pos", "stocks"}
    agents: list[int]                # initial positions
    day_steps: list[int]
    day_seconds: list[float]
    fuel_limit: int
    players: int
    busy: float
    jammed: float
    selection_seconds: float = 30.0
    roads: list[int] = field(default_factory=list)
    defaults_used: list[str] = field(default_factory=list)   # config keys that were missing

    def __post_init__(self) -> None:
        self.roads = [c for c, t in enumerate(self.cells) if t == 1]

    @property
    def n_cells(self) -> int:
        return self.height * self.width

    @property
    def days(self) -> int:
        return len(self.day_steps)

    def brand_of_pos(self) -> dict[int, int]:
        return {s["pos"]: s["brand"] for s in self.spots}

    @classmethod
    def from_config(cls, cfg: dict) -> "Game":
        """Build from the BTC /config or /board shape (or a saved question file).

        Also accepts the looser shapes of third-party hosts: cells as a flat list,
        width/height/cells at the top level, agents as dicts with "pos".
        Missing thresholds fall back to busy 2 / jammed 4 (see `defaults_used`).
        """
        m = cfg.get("map") if isinstance(cfg.get("map"), dict) else {}
        width = int(m.get("width", cfg.get("width")))
        height = int(m.get("height", cfg.get("height")))
        raw = m.get("cells", cfg.get("cells"))
        cells = [int(v) for row in raw for v in row] if raw and isinstance(raw[0], list) else [int(v) for v in raw]
        if len(cells) != width * height:
            raise ValueError(f"map has {len(cells)} cells, expected {width}x{height}")
        agents = cfg.get("agents")
        if agents is None and cfg.get("teams"):
            agents = cfg["teams"][0]["agents"]
        agents = [int(a["pos"]) if isinstance(a, dict) else int(a) for a in (agents or [])]
        fuel = cfg.get("fuelLimits", cfg.get("fuelLimit"))
        steps = [int(x) for x in cfg["daySteps"]]
        missing = [k for k in ("busyThreshold", "jammedThreshold", "fuelLimits") if k not in cfg
                   and not (k == "fuelLimits" and "fuelLimit" in cfg)]
        game = cls(
            height=height, width=width, cells=cells,
            spots=[{"brand": int(s["brand"]), "pos": int(s["pos"]), "stocks": int(s["stocks"])} for s in cfg["spots"]],
            agents=agents,
            day_steps=steps,
            day_seconds=[float(x) for x in (cfg.get("daySeconds") or [30] * len(steps))],
            fuel_limit=int(fuel if fuel is not None else 100), players=max(1, int(cfg.get("players") or 1)),
            busy=float(cfg.get("busyThreshold", 2)), jammed=float(cfg.get("jammedThreshold", 4)),
            selection_seconds=float(cfg.get("agent_selection_time_limit") or 30.0),
        )
        game.defaults_used = missing
        return game

    def neighbor(self, pos: int, direction: int) -> int:
        row, col = divmod(pos, self.width)
        dr, dc = (EVEN if row % 2 == 0 else ODD)[direction]
        return (row + dr) * self.width + col + dc

    def server_stays(self, positions: list[int], actions: list[list[int]], statuses: dict[int, int],
                     steps: int) -> dict[int, int]:
        """Road stays of one day as the BTC server counts them.

        Matched against /api/game/replay road_condition: every agent's cell after
        each step counts, except after the first step of the day. An agent in the
        middle of a move is still on its source cell. Actions must be valid
        (already replay-checked); timing does not depend on fuel or other agents.
        """
        stays: dict[int, int] = {}
        for start, acts in zip(positions, actions):
            pos, t = start, 0
            track = []                       # position after steps 1..steps
            for a in acts:
                if a < 0:
                    dur, nxt = -a, pos
                else:
                    terr = self.cells[pos]
                    dur = ROAD_STEPS[statuses.get(pos, 0)] if terr == 1 else (3 if terr == 2 else 2)
                    nxt = self.neighbor(pos, a)
                track += [pos] * (dur - 1) + [nxt]
                pos = nxt
                t += dur
            track += [pos] * max(0, steps - len(track))
            for cell in track[1:steps]:
                if self.cells[cell] == 1:
                    stays[cell] = stays.get(cell, 0) + 1
        return stays

    def statuses_from_stays(self, prev1: dict[int, float] | None, prev2: dict[int, float] | None) -> dict[int, int]:
        """Road status (0/1/2) per road cell from the total stays of the two previous days."""
        out = {}
        for c in self.roads:
            total = (prev1 or {}).get(c, 0.0) + (prev2 or {}).get(c, 0.0)
            traffic = total / self.players
            out[c] = 0 if traffic < self.busy else (1 if traffic < self.jammed else 2)
        return out
