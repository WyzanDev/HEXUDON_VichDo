from __future__ import annotations
from . import buildprof

from dataclasses import dataclass, field
from array import array as _array
import os as _os
from collections import Counter

from .models import Agent, Board, Kind, Terrain
from . import workclock as _wc  # step 4 (pkg-wb): deterministic work counts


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


def _simulate_day_reference(board: Board, agents: list[Agent], roads: dict[int, int],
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


_NEIGHBORS = {}


def _neighbor_table(board):
    key = id(board)
    found = _NEIGHBORS.get(key)
    if found is None or found[0] is not board:
        if len(_NEIGHBORS) > 32:
            _NEIGHBORS.clear()
        found = _NEIGHBORS[key] = (board, [tuple(board.neighbor(p, d) for d in range(6)) for p in range(len(board.cells))])
    return found[1]


def simulate_day(board: Board, agents: list[Agent], roads: dict[int, int],
                 actions: list[list[int]], steps: int, *, capture: bool = False) -> DayResult:
    """S1 (speed, 19/11): same rules and errors as _simulate_day_reference; the frame-free path uses precomputed
    neighbour tables, per-call cost memo and a fixed tanker list; frames as in the reference."""
    if len(actions) != len(agents):
        raise InvalidPlan("actions must contain one row per agent")
    if steps < 0:
        raise InvalidPlan("Negative day length")
    for row in actions:
        if not isinstance(row, list) or any(type(x) is not int or x > 5 for x in row):
            raise InvalidPlan("Commands must be directions 0..5 or negative waits")
    cars = [a.copy() for a in agents]
    cells = board.cells
    for car in cars:
        if not 0 <= car.pos < len(cells) or cells[car.pos] == Terrain.POND:
            raise InvalidPlan("Agent starts outside passable map")
        if car.kind == Kind.PATROL and not 0 <= car.fuel <= board.fuel_limit:
            raise InvalidPlan("Invalid starting fuel")
    spots = board.spots
    stock = {p: sp.stocks for p, sp in spots.items()}
    n = len(cars)
    visited = [set() for _ in cars]
    brands = set()
    traffic = Counter()
    servings = 0
    indexes = [0] * n
    remaining = [0] * n
    destinations = [a.pos for a in cars]
    fuel_costs = [0] * n
    lengths = [len(row) for row in actions]
    neighbors = _neighbor_table(board)
    patrol = [car.kind == Kind.PATROL for car in cars]
    tankers = [car for car in cars if car.kind == Kind.REFUEL]
    patrols = [car for car in cars if car.kind == Kind.PATROL]
    limit = board.fuel_limit
    road = Terrain.ROAD
    costs = {}
    board_costs = board.costs

    frames = []

    def frame(step, collected):
        frames.append({"step": step, "agents": [
            {"cell": a.pos, "fuel": a.fuel if a.kind == Kind.PATROL else 0,
             "type": "patrol" if a.kind == Kind.PATROL else "refuel"} for a in cars],
            "collected": collected, "servings": servings, "types": len(brands)})

    if capture:
        frame(0, [])

    def refuel():
        if tankers:
            tanker_cells = {a.pos for a in tankers}
            for car in patrols:
                if car.pos in tanker_cells:
                    car.fuel = limit

    for step in range(steps):
        refuel()
        for i in range(n):
            car = cars[i]
            if remaining[i] == 0 and indexes[i] < lengths[i]:
                command = actions[i][indexes[i]]
                indexes[i] += 1
                if command < 0:
                    duration, dest, fuel = -command, car.pos, 0
                else:
                    dest = neighbors[car.pos][command]
                    if dest is None:
                        raise InvalidPlan(f"Agent {i}, step {step}: illegal direction {command} at {car.pos}")
                    cost = costs.get(car.pos)
                    if cost is None:
                        cost = costs[car.pos] = board_costs(car.pos, roads)
                    duration, fuel = cost
                    if not patrol[i]:
                        fuel = 0
                if step + duration > steps:
                    raise InvalidPlan(f"Agent {i}, step {step}: command crosses the day boundary")
                if car.fuel < fuel:
                    raise InvalidPlan(f"Agent {i}, step {step}: insufficient fuel")
                remaining[i], destinations[i], fuel_costs[i] = duration, dest, fuel
            if cells[car.pos] == road:
                traffic[car.pos] += 1
        for i in range(n):
            if remaining[i]:
                remaining[i] -= 1
                if remaining[i] == 0:
                    car = cars[i]
                    car.pos = destinations[i]
                    car.fuel -= fuel_costs[i]
        refuel()
        collected = [] if capture else None
        for i in range(n):
            if patrol[i]:
                pos = cars[i].pos
                if pos in stock and pos not in visited[i]:
                    visited[i].add(pos)
                    if stock[pos] > 0:
                        stock[pos] -= 1
                        servings += 1
                        brands.add(spots[pos].brand)
                        if capture:
                            collected.append(pos)
        if capture:
            frame(step + 1, collected)
    if any(indexes[i] != lengths[i] for i in range(n)):
        raise InvalidPlan("Plan contains commands after the end of the day")
    return DayResult(cars, servings, brands, stock, traffic, frames)


# ---- R16s native path (C++ kernel experiments/native/sim_day.cpp); falls back to the Python fast path ----
_NATIVE = {'lib': None, 'failed': False}
_BOARD_ARRAYS = {}
_ROAD_ARRAYS = {}


def _native_lib():
    if _NATIVE['lib'] is None and not _NATIVE['failed']:
        try:
            import ctypes, hashlib, os, subprocess
            from pathlib import Path
            root = Path(__file__).resolve().parents[1]
            source = buildprof.src(root, 'sim_day.cpp')
            digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
            binary = buildprof.bindir(root, 'next') / f'sim-day-{digest}.so'
            binary.parent.mkdir(parents=True, exist_ok=True)
            if not binary.exists():
                temporary = binary.with_name(binary.name + f'.building-{os.getpid()}')
                subprocess.run(['g++', '-std=c++17', '-O3', *buildprof.EXTRA, '-fPIC', '-shared', str(source), '-o', str(temporary)],
                               check=True, capture_output=True)
                temporary.replace(binary)
            lib = ctypes.CDLL(str(binary))
            fn = lib.sim_day
            P = ctypes.POINTER(ctypes.c_int)
            fn.argtypes = [ctypes.c_int, P, P, P, ctypes.c_int, P, P, P, ctypes.c_int, ctypes.c_int, P, P, P, P, P, P, P, P]
            fn.restype = ctypes.c_int
            _NATIVE['lib'] = (ctypes, fn)
        except Exception:
            _NATIVE['failed'] = True
    return _NATIVE['lib']


def _board_arrays(ctypes, board):
    key = id(board)
    found = _BOARD_ARRAYS.get(key)
    if found is None or found[0] is not board:
        if len(_BOARD_ARRAYS) > 32:
            _BOARD_ARRAYS.clear()
        n = len(board.cells)
        table = _neighbor_table(board)
        neighbors = (ctypes.c_int * (6 * n))(*[(-1 if d is None else d) for row in table for d in row])
        terrain = (ctypes.c_int * n)(*[int(t) for t in board.cells])
        stock = [-1] * n
        brand = {}
        for p, sp in board.spots.items():
            stock[p] = sp.stocks
        found = _BOARD_ARRAYS[key] = (board, neighbors, terrain, stock)
    return found[1], found[2], found[3]


def _road_array(ctypes, board, roads):
    key = id(roads)
    found = _ROAD_ARRAYS.get(key)
    if found is not None and found[0] is roads and found[1] == len(roads) and found[2] is board:
        return found[3]
    if len(_ROAD_ARRAYS) > 256:
        _ROAD_ARRAYS.clear()
    n = len(board.cells)
    status = [0] * n
    for p, v in roads.items():
        if type(v) is not int:
            return None  # unusual value types keep the Python semantics
        if type(p) is int and 0 <= p < n:
            status[p] = v if v in (0, 1, 2) else -1
    array = (ctypes.c_int * n)(*status)
    _ROAD_ARRAYS[key] = (roads, len(roads), board, array)
    return array


_python_simulate_day = simulate_day
_INT_ONLY = frozenset((int,))


def _simulate_day_x5(board: Board, agents: list[Agent], roads: dict[int, int],
                 actions: list[list[int]], steps: int, *, capture: bool = False) -> DayResult:
    """R16s: frame-free days run in the native kernel (same rules, errors rebuilt here); else the Python path."""
    _wc.add('sim')
    if capture:
        _wc.add('simcap', steps * len(agents))
    native = None if capture else _native_lib()
    if native is None:
        return _python_simulate_day(board, agents, roads, actions, steps, capture=capture)
    ctypes, fn = native
    if len(actions) != len(agents):
        raise InvalidPlan("actions must contain one row per agent")
    if steps < 0:
        raise InvalidPlan("Negative day length")
    for row in actions:
        # step 3 (pkg-cpp2): same test as any(type(x) is not int or x > 5 for x in row), without the generator
        if not isinstance(row, list) or (row and (not _INT_ONLY.issuperset(map(type, row)) or max(row) > 5)):
            raise InvalidPlan("Commands must be directions 0..5 or negative waits")
    cells = board.cells
    for car in agents:
        if not 0 <= car.pos < len(cells) or cells[car.pos] == Terrain.POND:
            raise InvalidPlan("Agent starts outside passable map")
        if car.kind == Kind.PATROL and not 0 <= car.fuel <= board.fuel_limit:
            raise InvalidPlan("Invalid starting fuel")
    n = len(cells)
    neighbors, terrain, stock0 = _board_arrays(ctypes, board)
    status = _road_array(ctypes, board, roads)
    if status is None:
        return _python_simulate_day(board, agents, roads, actions, steps, capture=capture)
    m = len(agents)
    I = ctypes.c_int
    kinds = (I * m)(*[int(a.kind) for a in agents])
    pos = (I * m)(*[a.pos for a in agents])
    fuel = (I * m)(*[a.fuel for a in agents])
    offsets, flat = [0], []
    for row in actions:
        flat.extend(row)
        offsets.append(len(flat))
    offs = (I * (m + 1))(*offsets)
    cmds = (I * max(1, len(flat)))(*flat)
    stock = (I * n)(*stock0)
    order = (I * n)()
    traffic = (I * n)()
    ntraffic, servings = I(0), I(0)
    info = (I * 5)()
    code = fn(n, neighbors, terrain, status, m, kinds, pos, fuel, board.fuel_limit, steps, offs, cmds, stock,
              order, traffic, ctypes.byref(ntraffic), info, ctypes.byref(servings))
    if code:
        kind = info[0]
        if kind == 1:
            raise InvalidPlan(f"Agent {info[1]}, step {info[2]}: illegal direction {info[3]} at {info[4]}")
        if kind == 2:
            raise InvalidPlan(f"Agent {info[1]}, step {info[2]}: command crosses the day boundary")
        if kind == 3:
            raise InvalidPlan(f"Agent {info[1]}, step {info[2]}: insufficient fuel")
        if kind == 4:
            board.costs(info[1], roads)  # raises the same ValueError as the Python path
            raise ValueError(f"Cell {info[1]} is impassable")
        raise InvalidPlan("Plan contains commands after the end of the day")
    cars = [a.copy() for a in agents]
    for i, car in enumerate(cars):
        car.pos, car.fuel = pos[i], fuel[i]
    spots = board.spots
    stock_out = {p: stock[p] for p in spots}
    brands = {spots[p].brand for p in spots if stock[p] < stock0[p]}
    counter = Counter()
    for k in range(ntraffic.value):
        p = order[k]
        counter[p] = traffic[p]
    return DayResult(cars, servings.value, brands, stock_out, counter, [])


def _simulate_day_s2(board: Board, agents: list[Agent], roads: dict[int, int],
                 actions: list[list[int]], steps: int, *, capture: bool = False) -> DayResult:
    """R16s: frame-free days run in the native kernel (same rules, errors rebuilt here); else the Python path."""
    _wc.add('sim')
    if capture:
        _wc.add('simcap', steps * len(agents))
    native = None if capture else _native_lib()
    if native is None:
        return _python_simulate_day(board, agents, roads, actions, steps, capture=capture)
    ctypes, fn = native
    if len(actions) != len(agents):
        raise InvalidPlan("actions must contain one row per agent")
    if steps < 0:
        raise InvalidPlan("Negative day length")
    for row in actions:
        # step 3 (pkg-cpp2): same test as any(type(x) is not int or x > 5 for x in row), without the generator
        if not isinstance(row, list) or (row and (not _INT_ONLY.issuperset(map(type, row)) or max(row) > 5)):
            raise InvalidPlan("Commands must be directions 0..5 or negative waits")
    cells = board.cells
    for car in agents:
        if not 0 <= car.pos < len(cells) or cells[car.pos] == Terrain.POND:
            raise InvalidPlan("Agent starts outside passable map")
        if car.kind == Kind.PATROL and not 0 <= car.fuel <= board.fuel_limit:
            raise InvalidPlan("Invalid starting fuel")
    n = len(cells)
    neighbors, terrain, stock0 = _board_arrays(ctypes, board)
    stock_tpl, spot_pb = _s2_board(board, stock0)
    status = _road_array(ctypes, board, roads)
    if status is None:
        return _python_simulate_day(board, agents, roads, actions, steps, capture=capture)
    m = len(agents)
    I = ctypes.c_int
    offsets, flat = [0], []
    for row in actions:
        flat.extend(row)
        offsets.append(len(flat))
    _arr = _array
    kinds_p = _arr('i', [int(a.kind) for a in agents])
    pos_p = _arr('i', [a.pos for a in agents])
    fuel_p = _arr('i', [a.fuel for a in agents])
    offs_p = _arr('i', offsets)
    cmds_p = _arr('i', flat if flat else [0])
    kinds, pos, fuel = (I * m).from_buffer(kinds_p), (I * m).from_buffer(pos_p), (I * m).from_buffer(fuel_p)
    offs, cmds = (I * (m + 1)).from_buffer(offs_p), (I * len(cmds_p)).from_buffer(cmds_p)
    stock_p = _arr('i', stock_tpl)
    stock = (I * n).from_buffer(stock_p)
    order_p = _arr('i', stock_tpl_zero(n))
    traffic_p = _arr('i', stock_tpl_zero(n))
    order, traffic = (I * n).from_buffer(order_p), (I * n).from_buffer(traffic_p)
    ntraffic, servings = I(0), I(0)
    info = (I * 5)()
    code = fn(n, neighbors, terrain, status, m, kinds, pos, fuel, board.fuel_limit, steps, offs, cmds, stock,
              order, traffic, ctypes.byref(ntraffic), info, ctypes.byref(servings))
    if code:
        kind = info[0]
        if kind == 1:
            raise InvalidPlan(f"Agent {info[1]}, step {info[2]}: illegal direction {info[3]} at {info[4]}")
        if kind == 2:
            raise InvalidPlan(f"Agent {info[1]}, step {info[2]}: command crosses the day boundary")
        if kind == 3:
            raise InvalidPlan(f"Agent {info[1]}, step {info[2]}: insufficient fuel")
        if kind == 4:
            board.costs(info[1], roads)  # raises the same ValueError as the Python path
            raise ValueError(f"Cell {info[1]} is impassable")
        raise InvalidPlan("Plan contains commands after the end of the day")
    cars = [a.copy() for a in agents]
    for i, car in enumerate(cars):
        car.pos, car.fuel = pos_p[i], fuel_p[i]
    spots = board.spots
    stock_out = {p: stock_p[p] for p in spots}
    brands = {br for p, br in spot_pb if stock_p[p] < stock0[p]}
    counter = Counter()
    for k in range(ntraffic.value):
        p = order_p[k]
        counter[p] = traffic_p[p]
    return DayResult(cars, servings.value, brands, stock_out, counter, [])


_S2_BOARD = {}
_ZEROS = {}


def _s2_board(board, stock0):
    found = _S2_BOARD.get(id(board))
    if found is None or found[0] is not board:
        if len(_S2_BOARD) > 32:
            _S2_BOARD.clear()
        found = _S2_BOARD[id(board)] = (board, _array('i', stock0), [(p, sp.brand) for p, sp in board.spots.items()])
    return found[1], found[2]


def stock_tpl_zero(n):
    z = _ZEROS.get(n)
    if z is None:
        z = _ZEROS[n] = _array('i', bytes(4 * n))
    return z


def simulate_day(board: Board, agents: list[Agent], roads: dict[int, int],
                 actions: list[list[int]], steps: int, *, capture: bool = False) -> DayResult:
    """S2 (pkg-cur-x6): HEXUDON_S2_SIM=1 (default) cached ctypes stock template + array-backed buffers; 0 = x5 path;
    verify = run both and compare results (container types and insertion order via repr) and errors."""
    mode = _os.environ.get('HEXUDON_S2_SIM', '1')
    if mode == '1' and agents:
        try:
            return _simulate_day_s2(board, agents, roads, actions, steps, capture=capture)
        except (OverflowError, TypeError, BufferError):
            _wc.add('sim', -1)  # the x5 path counts the call again
            if capture:
                _wc.add('simcap', -steps * len(agents))
            return _simulate_day_x5(board, agents, roads, actions, steps, capture=capture)
    if mode != 'verify' and (mode != '1' or not agents):
        return _simulate_day_x5(board, agents, roads, actions, steps, capture=capture)
    res = []
    saved = None
    for fn in (_simulate_day_x5, _simulate_day_s2):
        if fn is _simulate_day_s2:
            saved = _wc.snapshot()  # the work clock counts calls: the checking run must not add units
        try:
            res.append(('ok', fn(board, agents, roads, [list(r) if isinstance(r, list) else r for r in actions], steps, capture=capture)))
        except Exception as ex:  # noqa: BLE001
            res.append(('err', type(ex).__name__, str(ex), ex))
        if saved is not None:
            with _wc._LOCK:
                _wc.COUNTS.clear()
                _wc.COUNTS.update(saved)
    if repr(res[0][:3]) != repr(res[1][:3]) if res[0][0] == 'err' and res[1][0] == 'err' else repr(res[0]) != repr(res[1]):
        import sys as _sys; print('S2 VERIFY sim mismatch', repr(res[0])[:600], repr(res[1])[:600], file=_sys.stderr, flush=True)
        raise RuntimeError(f'S2 VERIFY simulate_day mismatch: {res[0]!r:.400} vs {res[1]!r:.400}')
    if res[0][0] == 'err':
        raise res[0][3]
    return res[0][1]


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
