"""Pure V5.5 board/day parsing and collected-brand helpers.

Copied from the V5.5 baseline with its network client, hardcoded game/token
configuration, CLI, and standalone Python planner removed.
"""
from __future__ import annotations
import copy
import heapq
import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple
# Action direction mapping used by the public HEXUDON client implementation:
# 0 UL, 1 UR, 2 R, 3 DR, 4 DL, 5 L.
DIR_NAMES = {0: "UL", 1: "UR", 2: "R", 3: "DR", 4: "DL", 5: "L"}

# Default terrain encoding. Override from CLI if the server build differs.
# 0 plain, 1 mountain, 2 pond, 3 road
DEFAULT_TERRAIN = {0: "plain", 1: "road", 2: "mountain", 3: "pond"}
STEP_COST = {"plain": 2, "mountain": 3, "pond": 10**9}
FUEL_COST = {"plain": 1, "mountain": 2, "pond": 10**9, "road": 2}


def save_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def first_key(d: Dict[str, Any], names: Sequence[str], default=None):
    for n in names:
        if n in d:
            return d[n]
    return default


def walk(obj: Any, path: Tuple[str, ...] = ()):
    yield path, obj
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from walk(v, path + (str(k),))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk(v, path + (str(i),))


def find_value_by_key(obj: Any, keys: Set[str], predicate=lambda x: True):
    keys_l = {k.lower() for k in keys}
    for path, value in walk(obj):
        if path and path[-1].lower() in keys_l and predicate(value):
            return value, path
    return None, None


def find_all_dict_lists(obj: Any, key_candidates: Set[str]) -> List[Tuple[Tuple[str, ...], List[dict]]]:
    out = []
    keys_l = {k.lower() for k in key_candidates}
    for path, value in walk(obj):
        if path and path[-1].lower() in keys_l and isinstance(value, list) and all(isinstance(x, dict) for x in value):
            out.append((path, value))
    return out


def as_int(x: Any, default: Optional[int] = None) -> Optional[int]:
    if isinstance(x, bool):
        return int(x)
    if isinstance(x, int):
        return x
    if isinstance(x, float) and x.is_integer():
        return int(x)
    if isinstance(x, str):
        try:
            return int(x)
        except ValueError:
            pass
    return default


@dataclass
class Spot:
    brand: int
    pos: int
    stocks: int


@dataclass
class Board:
    height: int
    width: int
    cells: List[int]
    spots: List[Spot]
    fuel_limit: int
    day_steps: List[int]
    busy_threshold: Optional[int] = None
    jammed_threshold: Optional[int] = None
    is_practice: Optional[bool] = None
    players: int = 1


@dataclass
class DayState:
    day: int
    step_limit: int
    positions: List[int]
    fuels: List[int]
    types: List[Optional[int]]
    road_state: Dict[int, str]
    raw: Any = None


def _flatten_cells(cells: Any, width: int, height: int) -> List[int]:
    if isinstance(cells, list) and len(cells) == height and all(isinstance(r, list) for r in cells):
        flat = [as_int(v, -999) for row in cells for v in row]
        if len(flat) == width * height:
            return flat
    if isinstance(cells, list) and len(cells) == width * height:
        return [as_int(v, -999) for v in cells]
    raise ValueError(f"Unsupported map.cells shape; expected {height}x{width} or flat {height*width}")


def parse_board(*docs: Any) -> Board:
    docs = [d for d in docs if isinstance(d, dict)]
    if not docs:
        raise ValueError("No JSON object available for board parsing")

    map_obj = None
    container = None
    for doc in docs:
        for _, node in walk(doc):
            if isinstance(node, dict) and {"height", "width", "cells"}.issubset(node.keys()):
                map_obj = node
                container = doc
                break
        if map_obj:
            break
    if not map_obj:
        raise ValueError("Cannot find map object with height/width/cells in config/board")

    height = as_int(map_obj["height"])
    width = as_int(map_obj["width"])
    if not height or not width:
        raise ValueError("Invalid map height/width")
    cells = _flatten_cells(map_obj["cells"], width, height)

    spots_raw = None
    for doc in docs:
        v, _ = find_value_by_key(doc, {"spots"}, lambda x: isinstance(x, list))
        if isinstance(v, list):
            spots_raw = v
            break
    spots: List[Spot] = []
    if spots_raw:
        for s in spots_raw:
            if not isinstance(s, dict):
                continue
            brand = as_int(first_key(s, ["brand", "chain", "type", "franchise"]))
            pos = as_int(first_key(s, ["pos", "position", "cell", "cell_id", "cellId"]))
            stocks = as_int(first_key(s, ["stocks", "stock", "maxStock", "max_stock"]), 1)
            if brand is not None and pos is not None:
                spots.append(Spot(brand, pos, max(1, stocks or 1)))
    if not spots:
        raise ValueError("Cannot find spots in config/board")

    fuel_limit = None
    day_steps = None
    busy = jammed = None
    is_practice = None
    players = None
    for doc in docs:
        if fuel_limit is None:
            v, _ = find_value_by_key(doc, {"fuelLimits", "fuelLimit", "fuel_limit", "maxFuel", "max_fuel"}, lambda x: as_int(x) is not None)
            fuel_limit = as_int(v)
        if day_steps is None:
            v, _ = find_value_by_key(doc, {"daySteps", "day_steps", "stepsPerDay", "steps_per_day"}, lambda x: isinstance(x, list))
            if isinstance(v, list):
                day_steps = [as_int(x, 0) or 0 for x in v]
        if busy is None:
            v, _ = find_value_by_key(doc, {"busyThreshold", "busy_threshold"}, lambda x: as_int(x) is not None)
            busy = as_int(v)
        if jammed is None:
            v, _ = find_value_by_key(doc, {"jammedThreshold", "jammed_threshold", "jamThreshold", "jam_threshold"}, lambda x: as_int(x) is not None)
            jammed = as_int(v)
        if is_practice is None:
            v, _ = find_value_by_key(doc, {"is_practice", "isPractice", "practice"}, lambda x: isinstance(x, bool))
            if isinstance(v, bool):
                is_practice = v
        if players is None:
            v, _ = find_value_by_key(doc, {"players", "playerCount", "player_count"}, lambda x: as_int(x) is not None)
            players = as_int(v)

    if fuel_limit is None:
        raise ValueError("Cannot find fuel limit in config/board")
    if not day_steps:
        # Day endpoint can still supply the current day's step limit. Keep placeholder.
        day_steps = []

    return Board(
        height=height, width=width, cells=cells, spots=spots,
        fuel_limit=fuel_limit, day_steps=day_steps,
        busy_threshold=busy, jammed_threshold=jammed,
        is_practice=is_practice, players=max(1, int(players or 1)),
    )


def _extract_agent_records(doc: dict) -> Optional[List[dict]]:
    # Prefer keys explicitly named agents/myAgents/teamAgents.
    candidates = find_all_dict_lists(doc, {"agents", "myAgents", "my_agents", "teamAgents", "team_agents"})
    best = None
    best_score = -1
    for _, arr in candidates:
        if not arr:
            continue
        score = 0
        sample = arr[0]
        if any(k in sample for k in ["pos", "position", "cell", "cell_id", "cellId"]):
            score += 3
        if any(k in sample for k in ["fuel", "fuelRemaining", "fuel_remaining"]):
            score += 2
        if any(k in sample for k in ["type", "kind", "agent_type", "agentType"]):
            score += 1
        if score > best_score:
            best_score, best = score, arr
    return best if best_score >= 3 else None


def extract_road_state(board: Board, *docs: Any) -> Dict[int, str]:
    """Parse road conditions from /day, /state, or compatible payloads.

    The practice server has been observed returning road_condition as either:
      * a mapping keyed by cell id,
      * a list of {pos,status} records,
      * a flat list for every map cell, or
      * a compact flat list containing only road cells in row-major order.
    Day 2+ must use the server-provided values; silently treating unknown roads
    as jammed can make a plan consume fewer steps on the server than locally.
    """
    keys = {
        "roadConditions", "road_conditions", "roadCondition", "road_condition",
        "roads", "traffic", "traffics", "roadState", "road_state",
    }
    road_positions = [i for i, cell in enumerate(board.cells) if DEFAULT_TERRAIN.get(cell) == "road"]
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        value, _ = find_value_by_key(doc, keys)
        if isinstance(value, dict):
            out: Dict[int, str] = {}
            for k, st in value.items():
                p = as_int(k)
                if p is None and isinstance(st, dict):
                    p = as_int(first_key(st, ["pos", "cell", "position", "cell_id", "cellId"]))
                    st = first_key(st, ["status", "state", "condition", "traffic", "level"], st)
                if p is not None and 0 <= p < len(board.cells) and DEFAULT_TERRAIN.get(board.cells[p]) == "road":
                    out[p] = normalize_road_status(st)
            if out:
                return out
        elif isinstance(value, list):
            out: Dict[int, str] = {}
            if len(value) == len(board.cells) and all(not isinstance(x, dict) for x in value):
                for p in road_positions:
                    out[p] = normalize_road_status(value[p])
            elif len(value) == len(road_positions) and all(not isinstance(x, dict) for x in value):
                for p, st in zip(road_positions, value):
                    out[p] = normalize_road_status(st)
            else:
                for item in value:
                    if not isinstance(item, dict):
                        continue
                    p = as_int(first_key(item, ["pos", "cell", "position", "cell_id", "cellId"]))
                    st = first_key(item, ["status", "state", "condition", "traffic", "level"])
                    if p is not None and st is not None and 0 <= p < len(board.cells) and DEFAULT_TERRAIN.get(board.cells[p]) == "road":
                        out[p] = normalize_road_status(st)
            if out:
                return out
    return {}


def parse_day(day_doc: dict, board: Board, config_doc: Optional[dict] = None, state_doc: Optional[dict] = None) -> DayState:
    day = None
    for key in ["day", "currentDay", "current_day", "dayIndex", "day_index"]:
        v, _ = find_value_by_key(day_doc, {key}, lambda x: as_int(x) is not None)
        if v is not None:
            day = as_int(v)
            break
    if day is None:
        raise ValueError("Cannot find current day number in /day response")

    # Step limit. The live HEXUDON server uses a zero-based day index
    # (first playable day is API day=0), while the public rules call it Day 1.
    # Prefer an explicit value from /day, then /state.steps_today, then daySteps[day].
    step_limit = None
    for keyset in [
        {"steps", "stepLimit", "step_limit", "daySteps", "day_steps", "maxSteps", "max_steps"},
    ]:
        v, _ = find_value_by_key(day_doc, keyset, lambda x: as_int(x) is not None)
        if v is not None:
            step_limit = as_int(v)
            break

    if step_limit is None and isinstance(state_doc, dict):
        v, _ = find_value_by_key(
            state_doc,
            {"steps_today", "stepsToday", "step_limit", "stepLimit", "max_steps", "maxSteps"},
            lambda x: as_int(x) is not None,
        )
        if v is not None:
            step_limit = as_int(v)

    # Observed server convention: API day 0 == human Day 1.
    if step_limit is None and 0 <= day < len(board.day_steps):
        step_limit = board.day_steps[day]

    # Compatibility fallback for older/alternate one-based payloads.
    if step_limit is None and 1 <= day <= len(board.day_steps):
        step_limit = board.day_steps[day - 1]

    if step_limit is None:
        raise ValueError(f"Cannot find current day step limit (API day={day})")

    positions: List[int] = []
    fuels: List[int] = []
    types: List[Optional[int]] = []

    records = _extract_agent_records(day_doc)
    if records is None and config_doc:
        records = _extract_agent_records(config_doc)

    if records:
        for a in records:
            pos = as_int(first_key(a, ["pos", "position", "cell", "cell_id", "cellId"]))
            fuel = as_int(first_key(a, ["fuel", "fuelRemaining", "fuel_remaining"]), board.fuel_limit)
            typ = as_int(first_key(a, ["type", "kind", "agent_type", "agentType"]), None)
            if pos is None:
                raise ValueError(f"Agent record has no position: {a}")
            positions.append(pos)
            fuels.append(board.fuel_limit if fuel is None else fuel)
            types.append(typ)
    else:
        # Separate vector style.
        pos_v, pos_path = find_value_by_key(day_doc, {"positions", "agentPositions", "agent_positions"})
        fuel_v, fuel_path = find_value_by_key(day_doc, {"fuels", "fuel", "agentFuels", "agent_fuels"})
        type_v, type_path = find_value_by_key(day_doc, {"types", "agentTypes", "agent_types"})
        if pos_path is not None:
            if not isinstance(pos_v, list) or any(isinstance(x, bool) or as_int(x) is None for x in pos_v):
                raise ValueError("Agent positions must be an integer vector")
            positions = [as_int(x) for x in pos_v]

            def parse_vector(value: Any, path: Any, label: str, default: Any) -> list:
                # Preserve compatibility for omitted vectors, but never invent
                # fuel or agent types when the server supplied inconsistent data.
                if path is None:
                    return [default] * len(positions)
                if not isinstance(value, list) or len(value) != len(positions):
                    raise ValueError(f"Agent {label} vector length does not match positions")
                if any(isinstance(x, bool) or as_int(x) is None for x in value):
                    raise ValueError(f"Agent {label} must be an integer vector")
                return [as_int(x) for x in value]

            fuels = parse_vector(fuel_v, fuel_path, "fuels", board.fuel_limit)
            types = parse_vector(type_v, type_path, "types", None)

    if not positions:
        raise ValueError("Cannot locate team agent positions in /day response")
    if len(fuels) != len(positions):
        raise ValueError("Agent fuels vector length does not match positions")
    if len(types) != len(positions):
        raise ValueError("Agent types vector length does not match positions")

    # Road conditions are day-specific. Prefer /day, then fall back to /state
    # because the practice server exposes road_condition there as well.
    road_state = extract_road_state(board, day_doc, state_doc)

    return DayState(day, step_limit, positions, fuels, types, road_state, raw=day_doc)


def normalize_road_status(x: Any) -> str:
    if isinstance(x, dict):
        x = first_key(x, ["status", "state", "condition", "name", "level"], "unknown")
    if isinstance(x, str):
        s = x.lower().replace("_", " ").strip()
        if "smooth" in s or s in {"free", "normal", "0"}:
            return "smooth"
        if "congest" in s or "busy" in s or s == "1":
            return "congested"
        if "jam" in s or s == "2":
            return "jammed"
        return s
    if isinstance(x, (int, float)):
        return {0: "smooth", 1: "congested", 2: "jammed"}.get(int(x), "unknown")
    return "unknown"


def extract_collected_brands(*docs: Any) -> Set[int]:
    """Extract match-long collected brand ids without mistaking catalog brands for score.

    The API response schemas are open, so spelling variants are accepted, but a
    bare ``brands`` list is only trusted under score/history/collected context.
    This keeps the parser tolerant without recursively accepting unrelated data.
    """
    brands: Set[int] = set()
    explicit = {
        "brandids", "collectedbrands", "matchbrands", "servedbrands",
        "matchbrandids", "distinctbrands", "udontypes",
    }
    context_words = {"collected", "history", "match", "result", "score", "served"}
    for doc in docs:
        if doc is None:
            continue
        for path, v in walk(doc):
            if not path or not isinstance(v, list):
                continue
            key = "".join(ch for ch in path[-1].lower() if ch.isalnum())
            parent_context = {"".join(ch for ch in p.lower() if ch.isalnum()) for p in path[:-1]}
            contextual_bare = key == "brands" and any(any(w in p for w in context_words) for p in parent_context)
            if key in explicit or contextual_bare:
                for x in v:
                    if isinstance(x, dict):
                        x = first_key(x, ["brand", "brand_id", "brandId", "id"])
                    i = as_int(x)
                    if i is not None:
                        brands.add(i)
    return brands



class HexMap:
    def __init__(self, board: Board, day: DayState, terrain_map: Dict[int, str]):
        self.b = board
        self.day = day
        self.terrain_map = terrain_map

    def rc(self, pos: int) -> Tuple[int, int]:
        return divmod(pos, self.b.width)

    def pos(self, r: int, c: int) -> Optional[int]:
        if 0 <= r < self.b.height and 0 <= c < self.b.width:
            return r * self.b.width + c
        return None

    def terrain(self, pos: int) -> str:
        code = self.b.cells[pos]
        return self.terrain_map.get(code, f"unknown:{code}")

    def neighbors(self, pos: int) -> List[Tuple[int, int]]:
        r, c = self.rc(pos)
        # Figure 1 uses odd rows shifted left relative to even rows.
        if r % 2 == 0:
            ds = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (0, -1)]
        else:
            ds = [(-1, -1), (-1, 0), (0, 1), (1, 0), (1, -1), (0, -1)]
        out = []
        for direction, (dr, dc) in enumerate(ds):
            q = self.pos(r + dr, c + dc)
            if q is not None and self.terrain(q) != "pond":
                out.append((direction, q))
        return out

    def move_step_cost(self, from_pos: int) -> int:
        t = self.terrain(from_pos)
        if t == "road":
            status = self.day.road_state.get(from_pos)
            if self.day.day == 0 and not status:
                status = "smooth"
            return {"smooth": 1, "congested": 2, "jammed": 4}.get(status or "", 4)
        return STEP_COST.get(t, 10**9)

    def move_fuel_cost(self, from_pos: int) -> int:
        return FUEL_COST.get(self.terrain(from_pos), 10**9)

    def shortest_with_fuel(self, start: int, goal: int, fuel_available: int) -> Optional[Tuple[int, int, List[int], List[int]]]:
        """Return (steps, fuel_used, dirs, cells_after_each_move)."""
        if start == goal:
            return 0, 0, [], []
        # Dijkstra over (pos, fuel_used), minimizing steps, then fuel.
        pq = [(0, 0, start)]
        best: Dict[Tuple[int, int], int] = {(start, 0): 0}
        prev: Dict[Tuple[int, int], Tuple[Tuple[int, int], int]] = {}
        end_state = None
        while pq:
            steps, fu, pos = heapq.heappop(pq)
            if best.get((pos, fu)) != steps:
                continue
            if pos == goal:
                end_state = (pos, fu)
                break
            sc = self.move_step_cost(pos)
            fc = self.move_fuel_cost(pos)
            if sc >= 10**8 or fc >= 10**8:
                continue
            nfu = fu + fc
            if nfu > fuel_available:
                continue
            for d, nxt in self.neighbors(pos):
                ns = steps + sc
                key = (nxt, nfu)
                if ns < best.get(key, 10**18):
                    best[key] = ns
                    prev[key] = ((pos, fu), d)
                    heapq.heappush(pq, (ns, nfu, nxt))
        if end_state is None:
            return None
        dirs_rev, cells_rev = [], []
        cur = end_state
        while cur[0] != start or cur[1] != 0:
            if cur not in prev:
                return None
            pcur, d = prev[cur]
            dirs_rev.append(d)
            cells_rev.append(cur[0])
            cur = pcur
        dirs = list(reversed(dirs_rev))
        cells = list(reversed(cells_rev))
        return best[end_state], end_state[1], dirs, cells

    def shortest_steps_unlimited(self, start: int, goal: int) -> Optional[int]:
        # Dijkstra without fuel dimension, used only for centrality / heuristics.
        if start == goal:
            return 0
        pq = [(0, start)]
        best = {start: 0}
        while pq:
            cost, pos = heapq.heappop(pq)
            if cost != best[pos]:
                continue
            if pos == goal:
                return cost
            sc = self.move_step_cost(pos)
            if sc >= 10**8:
                continue
            for _, nxt in self.neighbors(pos):
                nc = cost + sc
                if nc < best.get(nxt, 10**18):
                    best[nxt] = nc
                    heapq.heappush(pq, (nc, nxt))
        return None


def choose_refuel_agent(hm: HexMap, positions: List[int], spot_positions: List[int]) -> int:
    # Choose starting agent closest to the geographic/step center of useful spots.
    sample = spot_positions
    if len(sample) > 40:
        # deterministic spread sample
        stride = max(1, len(sample) // 40)
        sample = sample[::stride][:40]
    scores = []
    for i, p in enumerate(positions):
        vals = []
        for s in sample:
            d = hm.shortest_steps_unlimited(p, s)
            if d is not None:
                vals.append(d)
        score = sum(sorted(vals)[:min(12, len(vals))]) if vals else 10**9
        scores.append((score, i))
    return min(scores)[1]
