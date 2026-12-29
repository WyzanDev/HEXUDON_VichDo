from __future__ import annotations

"""Pure local HEXUDON match simulator used by the Offline Lab.

This module never performs HTTP requests.  It receives a board/config JSON,
feeds one selected C++ strategy one day at a time, and resolves the returned
actions according to the official rules used by this project.
"""

from dataclasses import dataclass
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from . import _beam_core as core


class OfflineSimulationError(RuntimeError):
    pass


def _walk(obj: Any):
    yield obj
    if isinstance(obj, dict):
        for value in obj.values():
            yield from _walk(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _walk(value)


def parse_int_list(value: Any) -> List[int]:
    if value is None:
        return []
    if isinstance(value, list):
        out: List[int] = []
        for x in value:
            i = core.as_int(x, None)
            if i is None:
                raise OfflineSimulationError("Danh sách chứa giá trị không phải số nguyên.")
            out.append(int(i))
        return out
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        for ch in "[]()":
            text = text.replace(ch, "")
        parts = [p.strip() for p in text.replace(";", ",").split(",") if p.strip()]
        try:
            return [int(p) for p in parts]
        except ValueError as exc:
            raise OfflineSimulationError("Hãy nhập danh sách số nguyên, ví dụ: 558,998,130,955") from exc
    raise OfflineSimulationError("Định dạng danh sách số nguyên không hợp lệ.")


def extract_initial_positions(doc: Dict[str, Any], override: Any = None) -> List[int]:
    explicit = parse_int_list(override)
    if explicit:
        return explicit

    # Common vector keys first.
    keys = {"positions", "agentPositions", "agent_positions", "initialPositions", "initial_positions"}
    for node in _walk(doc):
        if not isinstance(node, dict):
            continue
        for key in keys:
            value = node.get(key)
            if isinstance(value, list) and value and all(core.as_int(x, None) is not None for x in value):
                return [int(core.as_int(x, 0) or 0) for x in value]

    # Then list-of-agent-records.
    for node in _walk(doc):
        if not isinstance(node, dict):
            continue
        agents = node.get("agents")
        if not isinstance(agents, list) or not agents:
            continue
        if all(core.as_int(x, None) is not None for x in agents):
            return [int(core.as_int(x, 0) or 0) for x in agents]
        positions: List[int] = []
        good = True
        for agent in agents:
            if not isinstance(agent, dict):
                good = False
                break
            p = core.as_int(core.first_key(agent, ["pos", "position", "cell", "cell_id", "cellId"]), None)
            if p is None:
                good = False
                break
            positions.append(int(p))
        if good and positions:
            return positions
    return []


def extract_types(doc: Dict[str, Any], count: int, override: Any = None) -> List[int]:
    explicit = parse_int_list(override)
    if explicit:
        if len(explicit) != count:
            raise OfflineSimulationError(f"Danh sách loại xe có {len(explicit)} phần tử nhưng có {count} xe.")
        if any(x not in (0, 1) for x in explicit):
            raise OfflineSimulationError("Loại xe chỉ nhận 0 = tuần tra, 1 = tiếp xăng.")
        return explicit

    keys = {"types", "agentTypes", "agent_types"}
    for node in _walk(doc):
        if not isinstance(node, dict):
            continue
        for key in keys:
            value = node.get(key)
            if isinstance(value, list) and len(value) == count:
                vals = [core.as_int(x, None) for x in value]
                if all(v in (0, 1) for v in vals):
                    return [int(v) for v in vals if v is not None]
    return []


def smooth_road_state(board: core.Board) -> Dict[int, str]:
    return {i: "smooth" for i, t in enumerate(board.cells) if core.DEFAULT_TERRAIN.get(t) == "road"}


def auto_agent_types(board: core.Board, positions: Sequence[int]) -> List[int]:
    if not positions:
        raise OfflineSimulationError("Không có vị trí xe để tự chọn loại xe.")
    # Keep one refueling car, matching the project's normal auto-selection policy.
    day = core.DayState(
        day=0,
        step_limit=(board.day_steps[0] if board.day_steps else 1),
        positions=list(positions),
        fuels=[board.fuel_limit] * len(positions),
        types=[None] * len(positions),
        road_state=smooth_road_state(board),
        raw={},
    )
    hm = core.HexMap(board, day, dict(core.DEFAULT_TERRAIN))
    refuel = core.choose_refuel_agent(hm, list(positions), [sp.pos for sp in board.spots])
    types = [0] * len(positions)
    if 0 <= refuel < len(types):
        types[refuel] = 1
    return types


def validate_match_input(doc: Dict[str, Any], positions_override: Any = None, types_override: Any = None,
                         type_mode: str = "auto") -> Dict[str, Any]:
    if not isinstance(doc, dict):
        raise OfflineSimulationError("Input ván phải là một JSON object.")
    try:
        board = core.parse_board(doc)
    except Exception as exc:
        raise OfflineSimulationError(f"Không đọc được map/config: {exc}") from exc
    if not (8 <= board.height <= 32 and 8 <= board.width <= 32):
        raise OfflineSimulationError(
            f"Theo luật, chiều cao/rộng bản đồ phải trong 8–32; input hiện là {board.height}x{board.width}."
        )
    if not board.day_steps:
        raise OfflineSimulationError("Input chưa có daySteps.")
    if not (4 <= len(board.day_steps) <= 10):
        raise OfflineSimulationError(f"Theo luật, một trận phải có 4–10 ngày; input hiện có {len(board.day_steps)} ngày.")
    if any(int(x) <= 0 for x in board.day_steps):
        raise OfflineSimulationError("Mọi phần tử daySteps phải là số nguyên dương.")
    day_seconds = doc.get("daySeconds")
    if day_seconds is not None:
        if not isinstance(day_seconds, list) or len(day_seconds) != len(board.day_steps):
            raise OfflineSimulationError("daySeconds phải là mảng có cùng số phần tử với daySteps.")
        if any(not isinstance(x, (int, float)) or float(x) <= 0 for x in day_seconds):
            raise OfflineSimulationError("Mọi phần tử daySeconds phải là số dương.")
    if int(board.fuel_limit) <= 0:
        raise OfflineSimulationError("fuelLimits phải là số nguyên dương.")
    players = core.as_int(doc.get("players"), 1)
    if players is None or int(players) < 1:
        raise OfflineSimulationError("players phải là số nguyên >= 1.")
    unknown = sorted(set(board.cells) - set(core.DEFAULT_TERRAIN))
    if unknown:
        raise OfflineSimulationError(f"Có mã địa hình chưa hỗ trợ: {unknown}")

    ncell = board.height * board.width
    spot_positions: Set[int] = set()
    for sp in board.spots:
        if sp.pos < 0 or sp.pos >= ncell:
            raise OfflineSimulationError(f"Spot ở vị trí {sp.pos} nằm ngoài bản đồ.")
        spot_positions.add(sp.pos)
        if core.DEFAULT_TERRAIN.get(board.cells[sp.pos]) != "plain":
            raise OfflineSimulationError(f"Theo luật, spot {sp.pos} phải nằm trên ô Đồng bằng.")

    # The official problem states that every passable cell belongs to one connected component.
    passable = [i for i, t in enumerate(board.cells) if core.DEFAULT_TERRAIN.get(t) != "pond"]
    if passable:
        seen = {passable[0]}
        queue = [passable[0]]
        for p in queue:
            for d in range(6):
                q = _raw_neighbor(p, d, board.width, board.height)
                if q >= 0 and core.DEFAULT_TERRAIN.get(board.cells[q]) != "pond" and q not in seen:
                    seen.add(q)
                    queue.append(q)
        if len(seen) != len(passable):
            raise OfflineSimulationError(
                f"Các ô có thể di chuyển không liên thông: chỉ nối được {len(seen)}/{len(passable)} ô."
            )

    positions = extract_initial_positions(doc, positions_override)
    if not positions:
        raise OfflineSimulationError(
            "JSON này chưa chứa vị trí xe ban đầu. Nhập ô khởi đầu ở trường “Vị trí xe ban đầu”, ví dụ 558,998,130,955."
        )
    if not (3 <= len(positions) <= 8):
        raise OfflineSimulationError(f"Số xe phải từ 3 đến 8; hiện có {len(positions)}.")
    for i, p in enumerate(positions):
        if p < 0 or p >= ncell:
            raise OfflineSimulationError(f"Xe {i} có vị trí {p} nằm ngoài bản đồ.")
        terrain = core.DEFAULT_TERRAIN.get(board.cells[p])
        if terrain != "plain":
            raise OfflineSimulationError(
                f"Theo luật, xe {i} phải bắt đầu trên ô Đồng bằng; vị trí {p} hiện là {terrain or 'không xác định'}."
            )
        if p in spot_positions:
            raise OfflineSimulationError(f"Theo luật, vị trí xuất phát của xe {i} không được trùng spot {p}.")

    # parse_board is intentionally tolerant and normalizes stock <= 0 to 1.
    # For Offline Lab, validate the raw official-format records strictly instead.
    raw_spots = doc.get("spots")
    if isinstance(raw_spots, list):
        if len(raw_spots) != len(board.spots):
            raise OfflineSimulationError("Mọi phần tử spots phải có brand, pos và stocks hợp lệ.")
        for idx, raw_spot in enumerate(raw_spots):
            if not isinstance(raw_spot, dict):
                raise OfflineSimulationError(f"spots[{idx}] phải là JSON object.")
            stock = core.as_int(raw_spot.get("stocks"), None)
            if stock is None or stock < 1 or stock > len(positions):
                raise OfflineSimulationError(
                    f"Stock tối đa tại spots[{idx}] là {raw_spot.get('stocks')!r}, ngoài phạm vi 1..{len(positions)} theo số xe của đội."
                )
    else:
        for sp in board.spots:
            if sp.stocks < 1 or sp.stocks > len(positions):
                raise OfflineSimulationError(
                    f"Stock tối đa tại spot {sp.pos} là {sp.stocks}, ngoài phạm vi 1..{len(positions)} theo số xe của đội."
                )

    if type_mode == "custom":
        types = extract_types(doc, len(positions), types_override)
        if not types:
            raise OfflineSimulationError("Chế độ loại xe tùy chỉnh cần danh sách 0/1.")
    elif type_mode == "from_json":
        types = extract_types(doc, len(positions), None)
        if not types:
            raise OfflineSimulationError("Không tìm thấy types/agentTypes trong JSON.")
    else:
        types = auto_agent_types(board, positions)

    if board.busy_threshold is None or board.jammed_threshold is None:
        if len(board.day_steps) > 1:
            raise OfflineSimulationError("Input cần busyThreshold và jammedThreshold để mô phỏng traffic từ Ngày 2.")

    return {
        "board": board,
        "positions": positions,
        "types": types,
        "game_id": str(doc.get("game_id") or doc.get("gameId") or "offline"),
        "days": len(board.day_steps),
        "map_size": f"{board.height}x{board.width}",
        "agents": len(positions),
        "spots": len(board.spots),
        "brands": len({sp.brand for sp in board.spots}),
        "fuel_limit": board.fuel_limit,
        "busy_threshold": board.busy_threshold,
        "jammed_threshold": board.jammed_threshold,
        "players": int(players or 1),
        "traffic_exact_single_player": int(players or 1) == 1,
        "is_practice": bool(board.is_practice),
        "day_seconds": [float(x) for x in day_seconds] if isinstance(day_seconds, list) else [],
    }


def road_state_for_day(board: core.Board, day: int, traffic_history: Sequence[Dict[int, int]], teams: int = 1
                       ) -> Tuple[Dict[int, str], Dict[int, float]]:
    roads = [i for i, t in enumerate(board.cells) if core.DEFAULT_TERRAIN.get(t) == "road"]
    if day == 0:
        return ({p: "smooth" for p in roads}, {p: 0.0 for p in roads})
    if board.busy_threshold is None or board.jammed_threshold is None:
        raise OfflineSimulationError("Thiếu ngưỡng traffic cho Ngày 2 trở đi.")
    teams = max(1, int(teams))
    state: Dict[int, str] = {}
    volume: Dict[int, float] = {}
    for p in roads:
        total = 0
        if day - 1 >= 0 and day - 1 < len(traffic_history):
            total += int(traffic_history[day - 1].get(p, 0))
        if day >= 2 and day - 2 < len(traffic_history):
            total += int(traffic_history[day - 2].get(p, 0))
        v = total / teams
        volume[p] = v
        if v < board.busy_threshold:
            state[p] = "smooth"
        elif v < board.jammed_threshold:
            state[p] = "congested"
        else:
            state[p] = "jammed"
    return state, volume


def _raw_neighbor(pos: int, direction: int, width: int, height: int) -> int:
    if direction < 0 or direction > 5:
        return -1
    r, c = divmod(pos, width)
    even = ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (0, -1))
    odd = ((-1, -1), (-1, 0), (0, 1), (1, 0), (1, -1), (0, -1))
    dr, dc = (even if r % 2 == 0 else odd)[direction]
    rr, cc = r + dr, c + dc
    if rr < 0 or rr >= height or cc < 0 or cc >= width:
        return -1
    return rr * width + cc


def _move_costs(board: core.Board, road_state: Dict[int, str], day: int, pos: int) -> Tuple[int, int]:
    terrain = core.DEFAULT_TERRAIN.get(board.cells[pos])
    if terrain == "plain":
        return 2, 1
    if terrain == "mountain":
        return 3, 2
    if terrain == "road":
        status = road_state.get(pos)
        if day == 0 and status is None:
            status = "smooth"
        if status not in {"smooth", "congested", "jammed"}:
            raise OfflineSimulationError(f"Ô đường {pos} chưa có traffic hợp lệ.")
        return {"smooth": 1, "congested": 2, "jammed": 4}[status], 2
    if terrain == "pond":
        raise OfflineSimulationError(f"Không thể đứng/di chuyển từ ô Ao {pos}.")
    raise OfflineSimulationError(f"Mã địa hình không hỗ trợ tại ô {pos}.")


@dataclass
class _ActiveCommand:
    remaining: int = 0
    target: Optional[int] = None
    direction: Optional[int] = None
    action_index: int = -1


def simulate_day(board: core.Board, day_state: core.DayState, actions: Sequence[Sequence[int]]) -> Dict[str, Any]:
    n = len(day_state.positions)
    if len(actions) != n:
        raise OfflineSimulationError(f"Solver trả {len(actions)} mảng action nhưng có {n} xe.")
    positions = list(day_state.positions)
    fuels = list(day_state.fuels)
    types = [int(t) if t in (0, 1) else 0 for t in day_state.types]
    indices = [0] * n
    active = [_ActiveCommand() for _ in range(n)]
    road_stay: Dict[int, int] = {}
    visited: List[Set[int]] = [set() for _ in range(n)]
    stock_left = {sp.pos: int(sp.stocks) for sp in board.spots}
    spot_by_pos = {sp.pos: sp for sp in board.spots}
    day_brands: Set[int] = set()
    servings = 0
    fuel_spent = [0] * n
    pending_cost = [0] * n
    refuel_events = 0
    arrivals = 0

    # The server collects at day start as well as on arrival. A spot occupied
    # at the end of yesterday's replay is therefore visited immediately.
    for i, position in enumerate(positions):
        sp = spot_by_pos.get(position)
        if types[i] != 0 or sp is None:
            continue
        visited[i].add(position)
        if stock_left.get(position, 0) > 0:
            stock_left[position] -= 1
            servings += 1
            day_brands.add(int(sp.brand))

    def start_command(agent: int, step_number: int) -> None:
        nonlocal active
        arr = actions[agent]
        if indices[agent] >= len(arr):
            raise OfflineSimulationError(
                f"Xe {agent}: hết action trước khi đủ {day_state.step_limit} bước (tại step {step_number + 1})."
            )
        action = arr[indices[agent]]
        indices[agent] += 1
        if not isinstance(action, int):
            raise OfflineSimulationError(f"Xe {agent}: action #{indices[agent]} không phải số nguyên.")
        if action < 0:
            wait = abs(action)
            if wait <= 0:
                raise OfflineSimulationError(f"Xe {agent}: lệnh chờ không hợp lệ.")
            active[agent] = _ActiveCommand(wait, None, None, indices[agent] - 1)
            return
        if action > 5:
            raise OfflineSimulationError(f"Xe {agent}: hướng {action} không hợp lệ.")
        move_steps, fuel_cost = _move_costs(board, day_state.road_state, day_state.day, positions[agent])
        target = _raw_neighbor(positions[agent], action, board.width, board.height)
        if target < 0:
            raise OfflineSimulationError(
                f"Xe {agent}: action #{indices[agent]} hướng {action} đi ra ngoài bản đồ từ ô {positions[agent]}."
            )
        if core.DEFAULT_TERRAIN.get(board.cells[target]) == "pond":
            raise OfflineSimulationError(
                f"Xe {agent}: action #{indices[agent]} đi từ ô {positions[agent]} vào Ao {target}."
            )
        if types[agent] == 0:
            if fuels[agent] < fuel_cost:
                raise OfflineSimulationError(
                    f"Xe {agent}: thiếu xăng tại action #{indices[agent]} ({fuels[agent]} < {fuel_cost})."
                )
            pending_cost[agent] = fuel_cost
        active[agent] = _ActiveCommand(move_steps, target, action, indices[agent] - 1)

    def refill() -> None:
        nonlocal refuel_events
        refuels = [i for i, kind in enumerate(types) if kind == 1]
        for patrol in (i for i, kind in enumerate(types) if kind == 0):
            if any(positions[r] == positions[patrol] for r in refuels) and fuels[patrol] < board.fuel_limit:
                fuels[patrol] = board.fuel_limit
                refuel_events += 1

    for step in range(day_state.step_limit):
        refill()
        for i in range(n):
            if active[i].remaining <= 0:
                start_command(i, step)

        # A stay-step belongs to the cell occupied for this whole step, including
        # movement delay and explicit WAIT. This is also the overlap interval
        # used for automatic refueling.
        for p in positions:
            if core.DEFAULT_TERRAIN.get(board.cells[p]) == "road":
                road_stay[p] = road_stay.get(p, 0) + 1

        completed_moves: List[int] = []
        for i in range(n):
            active[i].remaining -= 1
            if active[i].remaining == 0 and active[i].target is not None:
                completed_moves.append(i)

        # Arrivals are resolved at the end of the step.
        for i in completed_moves:
            fuels[i] -= pending_cost[i]
            fuel_spent[i] += pending_cost[i]
            pending_cost[i] = 0
            positions[i] = int(active[i].target)  # type: ignore[arg-type]
            arrivals += 1
            if types[i] != 0:
                continue
            sp = spot_by_pos.get(positions[i])
            if sp is None or positions[i] in visited[i]:
                continue
            visited[i].add(positions[i])
            if stock_left.get(positions[i], 0) <= 0:
                continue
            stock_left[positions[i]] -= 1
            servings += 1
            day_brands.add(int(sp.brand))
        refill()

    for i in range(n):
        if active[i].remaining != 0:
            raise OfflineSimulationError(f"Xe {i}: lệnh cuối chưa hoàn tất khi ngày kết thúc.")
        if indices[i] != len(actions[i]):
            raise OfflineSimulationError(
                f"Xe {i}: plan còn {len(actions[i]) - indices[i]} action sau khi đã đủ {day_state.step_limit} bước."
            )

    return {
        "positions": positions,
        "fuels": fuels,
        "types": types,
        "road_stay": road_stay,
        "day_brands": sorted(day_brands),
        "servings": servings,
        "fuel_spent": fuel_spent,
        "refuel_events": refuel_events,
        "arrivals": arrivals,
        "visited_spots_per_agent": [len(v) for v in visited],
        "stock_left": stock_left,
    }


def fuel_distance_to_refs(board: core.Board, refs: Sequence[int]) -> List[int]:
    """Minimum patrol fuel needed to reach any reference cell.

    Fuel is charged on the source cell, so this is a reverse Dijkstra whose
    relaxation cost belongs to the predecessor.  Keeping it beside the exact
    simulator prevents benchmark/UI geometry from drifting apart again.
    """
    import heapq

    n = board.width * board.height
    inf = 10**9
    dist = [inf] * n
    queue: list[tuple[int, int]] = []
    for ref in refs:
        p = int(ref)
        if 0 <= p < n and core.DEFAULT_TERRAIN.get(board.cells[p]) != "pond" and dist[p] != 0:
            dist[p] = 0
            heapq.heappush(queue, (0, p))
    while queue:
        cost, pos = heapq.heappop(queue)
        if cost != dist[pos]:
            continue
        for direction in range(6):
            prev = _raw_neighbor(pos, direction, board.width, board.height)
            if prev < 0:
                continue
            terrain = core.DEFAULT_TERRAIN.get(board.cells[prev])
            if terrain == "pond" or terrain is None:
                continue
            step_fuel = 2 if terrain in {"road", "mountain"} else 1
            candidate = cost + step_fuel
            if candidate < dist[prev]:
                dist[prev] = candidate
                heapq.heappush(queue, (candidate, prev))
    return dist


def terminal_health(board: core.Board, day_state: core.DayState, result: Dict[str, Any]) -> Dict[str, int]:
    """Exact terminal fuel/service health derived only from validated day state."""
    positions = [int(x) for x in (result.get("positions") or [])]
    fuels = [int(x) for x in (result.get("fuels") or [])]
    raw_types = result.get("types") or day_state.types
    types = [int(x) if x in (0, 1) else 0 for x in raw_types]
    if len(positions) != len(types) or len(fuels) != len(types):
        raise OfflineSimulationError("Không tính được terminal health vì vector agent không đồng nhất.")
    refs = [positions[i] for i, kind in enumerate(types) if kind == 1]
    patrols = [i for i, kind in enumerate(types) if kind == 0]
    to_ref = fuel_distance_to_refs(board, refs)
    stranded = reserve = fuel_sum = 0
    for idx in patrols:
        pos, fuel = positions[idx], fuels[idx]
        fuel_sum += fuel
        need = to_ref[pos] if 0 <= pos < len(to_ref) else 10**9
        if need > fuel:
            stranded += 1
        else:
            reserve += fuel - need
    return {
        "stranded": stranded,
        "reserve": reserve,
        "fuel_sum": fuel_sum,
        "refuel_agents": len(refs),
        "patrol_agents": len(patrols),
    }


def brand_difficulty(board: core.Board, day_state: core.DayState) -> Dict[int, int]:
    """Rank brands by scarcity first and current travel distance second.

    The value is deliberately a heuristic, not an official score.  It uses only
    the current snapshot and is shared by production selection and benchmarks.
    """
    frequency = Counter(int(spot.brand) for spot in board.spots)
    patrols = [
        int(day_state.positions[i])
        for i, kind in enumerate(day_state.types)
        if int(kind or 0) == 0
    ]
    graph = core.HexMap(board, day_state, core.DEFAULT_TERRAIN)
    difficulty: Dict[int, int] = {}
    for brand, count in frequency.items():
        nearest = 10**6
        for spot in board.spots:
            if int(spot.brand) != brand:
                continue
            for position in patrols:
                distance = graph.shortest_steps_unlimited(position, int(spot.pos))
                if distance is not None:
                    nearest = min(nearest, int(distance))
        difficulty[brand] = 1_000_000 // max(1, count) + 100 * min(nearest, 10_000)
    return difficulty


def traffic_summary(state: Dict[int, str]) -> Dict[str, int]:
    out = {"smooth": 0, "congested": 0, "jammed": 0}
    for v in state.values():
        if v in out:
            out[v] += 1
    return out
