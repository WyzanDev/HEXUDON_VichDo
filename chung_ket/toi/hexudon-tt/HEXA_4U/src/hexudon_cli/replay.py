"""Standalone full-team HEXUDON day replay.

Simulator rules are ported without algorithm changes from
current/HEXUDON_Control_Panel_v5_5_ADAPTIVE_RESEARCH/offline_simulator.py
(simulate_day, _move_costs, _raw_neighbor) and beam_core.py
(DEFAULT_TERRAIN, extract_road_state, parse_day, normalize_road_status).
Provenance: repository source snapshot reviewed 2026-11-06. This module copies
only pure rules/normalization behavior and has no runtime dependency on that
repository, the Control Panel, solver code, or network access.
"""
from __future__ import annotations

from typing import Any

from .contracts import canonical_url, digest, validate_plan
from .core.day import (
    Board, DayState, ReplayError, Spot, simulate_day,
    TERRAIN as _TERRAIN, ROAD_STEPS as _ROAD_STEPS,
)
from .errors import CliError

_DAY_KEYS = {"day", "currentDay", "current_day", "dayIndex", "day_index"}
_STEP_KEYS = {"steps", "stepLimit", "step_limit", "daySteps", "day_steps", "maxSteps", "max_steps"}
_POS_KEYS = ("pos", "position", "cell", "cell_id", "cellId")
_FUEL_KEYS = ("fuel", "fuelRemaining", "fuel_remaining")
_TYPE_KEYS = ("type", "kind", "agent_type", "agentType")
_ROAD_KEYS = {
    "roadConditions", "road_conditions", "roadCondition", "road_condition",
    "roads", "traffic", "traffics", "roadState", "road_state",
}


def _fail(message: str, details: dict[str, Any] | None = None) -> None:
    raise CliError("VALIDATION_FAILED", message, 4, details or {})


def _is_int(value: Any) -> bool:
    return type(value) is int


def _int(value: Any, label: str, *, minimum: int | None = None) -> int:
    if not _is_int(value) or (minimum is not None and value < minimum):
        _fail(f"{label} must be an integer" + (f" >= {minimum}" if minimum is not None else ""))
    return value


def _walk(obj: Any, path: tuple[str, ...] = ()):
    yield path, obj
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield from _walk(value, path + (str(key),))
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            yield from _walk(value, path + (str(i),))


def _response_data(snapshot: dict[str, Any], name: str) -> dict[str, Any]:
    responses = snapshot.get("responses")
    if not isinstance(responses, dict):
        _fail("Snapshot must contain endpoint responses")
    response = responses.get(name)
    if not isinstance(response, dict) or response.get("ok") is not True:
        _fail(f"Snapshot resource '{name}' is missing or incomplete", {"resource": name})
    value = response.get("data")
    if not isinstance(value, dict):
        _fail(f"Snapshot resource '{name}' must contain a JSON object", {"resource": name})
    return value


def _optional_response_data(snapshot: dict[str, Any], name: str) -> dict[str, Any]:
    responses = snapshot.get("responses")
    response = responses.get(name) if isinstance(responses, dict) else None
    if not isinstance(response, dict) or response.get("ok") is not True:
        return {}
    value = response.get("data")
    if not isinstance(value, dict):
        _fail(f"Snapshot resource '{name}' must contain a JSON object", {"resource": name})
    return value


def _all_values(docs: tuple[dict[str, Any], ...], names: set[str]) -> list[Any]:
    wanted = {name.casefold() for name in names}
    out: list[Any] = []
    for doc in docs:
        for path, value in _walk(doc):
            if path and path[-1].casefold() in wanted:
                out.append(value)
    return out


def _one_value(docs: tuple[dict[str, Any], ...], names: set[str], label: str,
               predicate=lambda x: True) -> Any:
    values = [v for v in _all_values(docs, names) if predicate(v)]
    if not values:
        _fail(f"Snapshot is missing {label}")
    # Conflicting repeated values are ambiguous and must not be silently picked.
    first = values[0]
    if any(v != first for v in values[1:]):
        _fail(f"Snapshot contains conflicting {label}")
    return first


def _first_direct(docs: tuple[dict[str, Any], ...], names: tuple[str, ...],
                  predicate=lambda x: True) -> Any | None:
    candidates = []
    for doc in docs:
        for name in names:
            if name in doc and predicate(doc[name]):
                candidates.append(doc[name])
    if not candidates:
        return None
    first = candidates[0]
    if any(item != first for item in candidates[1:]):
        _fail(f"Snapshot contains conflicting {names[0]}")
    return first


def _btc_practice_board_team_suffix(
    target: dict[str, Any], board_doc: dict[str, Any], value: str, target_game_id: Any
) -> str | None:
    """Return a strictly formatted practice-team suffix for a BTC board ID."""
    if (target.get("adapter") != "btc" or target.get("mode") != "practice"
            or board_doc.get("is_practice") is not True
            or not isinstance(target_game_id, str) or not target_game_id):
        return None
    return _team_suffix_for_target(value, target_game_id)


def _team_suffix_for_target(value: str, target_game_id: str) -> str | None:
    if not isinstance(target_game_id, str) or not target_game_id:
        return None
    prefix = target_game_id + ":"
    if not value.startswith(prefix):
        return None
    suffix = value[len(prefix):]
    # Team IDs are canonical positive ASCII decimal values (for example, 54).
    # Reject zero, leading zeroes, Unicode digits, signs, and extra separators.
    return suffix if _is_canonical_team_suffix(suffix) else None


def _is_canonical_team_suffix(value: str) -> bool:
    return bool(value) and value.isascii() and value.isdecimal() and value[0] != "0"


def _looks_like_team_scoped_id(value: str) -> bool:
    # Without an explicit target, even a malformed colon suffix is ambiguous;
    # leave it blocked instead of treating it as an ordinary game ID.
    return ":" in value


def _board(snapshot: dict[str, Any], config: dict[str, Any], board_doc: dict[str, Any]) -> Board:
    docs = (board_doc, config)
    map_nodes = [
        node for doc in docs for _, node in _walk(doc)
        if isinstance(node, dict) and {"height", "width", "cells"} <= set(node)
    ]
    if not map_nodes:
        _fail("Snapshot is missing map height, width, or cells")
    map_node = map_nodes[0]
    for other in map_nodes[1:]:
        if any(map_node.get(k) != other.get(k) for k in ("height", "width", "cells")):
            _fail("Snapshot contains conflicting map definitions")
    height = _int(map_node["height"], "map.height", minimum=1)
    width = _int(map_node["width"], "map.width", minimum=1)
    if not (8 <= height <= 32 and 8 <= width <= 32):
        _fail("Map dimensions are outside the official 8..32 range")
    cells_value = map_node["cells"]
    if (isinstance(cells_value, list) and len(cells_value) == height
            and all(isinstance(row, list) for row in cells_value)):
        if any(len(row) != width for row in cells_value):
            _fail("Map rows have inconsistent width")
        flat = [cell for row in cells_value for cell in row]
    elif isinstance(cells_value, list) and len(cells_value) == width * height:
        flat = cells_value
    else:
        _fail("Map cells must be a complete rectangular array")
    cells: list[int] = []
    for i, value in enumerate(flat):
        cell = _int(value, f"map.cells[{i}]")
        if cell not in _TERRAIN:
            _fail("Snapshot contains an unknown terrain code", {"cell_index": i, "actual": cell})
        cells.append(cell)

    spots_raw = _one_value(docs, {"spots"}, "spot list", lambda x: isinstance(x, list))
    if not spots_raw:
        _fail("Snapshot must contain at least one spot")
    spots: list[Spot] = []
    seen_positions: set[int] = set()
    for index, item in enumerate(spots_raw):
        if not isinstance(item, dict):
            _fail(f"spots[{index}] must be an object")
        brand = _int(next((item[k] for k in ("brand", "chain", "type", "franchise") if k in item), None),
                     f"spots[{index}].brand", minimum=0)
        pos = _int(next((item[k] for k in _POS_KEYS if k in item), None),
                   f"spots[{index}].pos", minimum=0)
        stock = _int(next((item[k] for k in ("stocks", "stock", "maxStock", "max_stock") if k in item), None),
                     f"spots[{index}].stocks", minimum=1)
        if pos >= len(cells):
            _fail(f"spots[{index}] lies outside the map")
        if cells[pos] != 0:
            _fail(f"spots[{index}] must be on plain terrain")
        if pos in seen_positions:
            _fail(f"Multiple spots occupy cell {pos}")
        seen_positions.add(pos)
        spots.append(Spot(brand, pos, stock))

    fuel_limit = _int(_one_value(docs, {
        "fuelLimits", "fuelLimit", "fuel_limit", "maxFuel", "max_fuel",
    }, "actual fuel capacity", _is_int), "fuel capacity", minimum=1)
    day_steps_raw = _one_value(docs, {
        "daySteps", "day_steps", "stepsPerDay", "steps_per_day",
    }, "daySteps", lambda x: isinstance(x, list))
    day_steps = tuple(_int(v, f"daySteps[{i}]", minimum=1) for i, v in enumerate(day_steps_raw))
    if not day_steps:
        _fail("daySteps must not be empty")
    return Board(height, width, tuple(cells), tuple(spots), fuel_limit, day_steps)


def _road_status(value: Any) -> str:
    if isinstance(value, dict):
        candidates = [value[k] for k in ("status", "state", "condition", "name", "level") if k in value]
        if len(candidates) != 1:
            _fail("Road condition record must contain exactly one status field")
        value = candidates[0]
    if isinstance(value, str):
        normalized = value.casefold().replace("_", " ").strip()
        if "smooth" in normalized or normalized in {"free", "normal", "0"}:
            return "smooth"
        if "congest" in normalized or "busy" in normalized or normalized == "1":
            return "congested"
        if "jam" in normalized or normalized == "2":
            return "jammed"
    if _is_int(value):
        return {0: "smooth", 1: "congested", 2: "jammed"}.get(value, "")
    return ""


def _road_state(board: Board, day_doc: dict[str, Any], state_doc: dict[str, Any],
                day: int) -> dict[int, str]:
    road_cells = [i for i, code in enumerate(board.cells) if _TERRAIN[code] == "road"]
    if not road_cells:
        state = {}
    else:
        values = []
        for doc in (day_doc, state_doc):
            values.extend(v for v in _all_values((doc,), _ROAD_KEYS) if isinstance(v, (list, dict)))
        parsed: dict[int, str] = {}
        for value in values:
            candidate: dict[int, str] = {}
            if isinstance(value, dict):
                for key, status in value.items():
                    if isinstance(status, dict):
                        pos = next((status[k] for k in _POS_KEYS if k in status), key)
                        status_value = status
                    else:
                        pos = key
                        status_value = status
                    try:
                        position = int(pos)
                    except (ValueError, TypeError):
                        continue
                    if 0 <= position < len(board.cells) and position in road_cells:
                        candidate[position] = _road_status(status_value)
            else:
                if len(value) == len(board.cells) and all(not isinstance(x, dict) for x in value):
                    candidate = {p: _road_status(value[p]) for p in road_cells}
                elif len(value) == len(road_cells) and all(not isinstance(x, dict) for x in value):
                    candidate = {p: _road_status(v) for p, v in zip(road_cells, value)}
                else:
                    for item in value:
                        if not isinstance(item, dict):
                            continue
                        pos = next((item[k] for k in _POS_KEYS if k in item), None)
                        status = next((item[k] for k in ("status", "state", "condition", "traffic", "level") if k in item), None)
                        if pos is not None and status is not None:
                            try:
                                position = int(pos)
                            except (ValueError, TypeError):
                                continue
                            if 0 <= position < len(board.cells) and position in road_cells:
                                candidate[position] = _road_status(status)
            if candidate:
                if parsed and parsed != candidate:
                    _fail("Day and state responses contain conflicting road conditions")
                parsed = candidate
        if day == 0:
            # The official initial condition is smooth. Preserve explicit
            # matching values and reject contradictions rather than hiding them.
            if any(status != "smooth" for status in parsed.values()):
                _fail("Day-zero road conditions contradict the smooth-road rule")
            state = {p: parsed.get(p, "smooth") for p in road_cells}
        else:
            state = parsed
        missing = sorted(set(road_cells) - set(state))
        if missing:
            _fail("Current road conditions are incomplete", {"missing_road_cells": missing})
    if any(status not in _ROAD_STEPS for status in state.values()):
        _fail("Current road conditions contain an unknown status")
    return state


def _team_state(day_doc: dict[str, Any], state_doc: dict[str, Any],
                board: Board) -> tuple[list[int], list[int], list[int]]:
    # Only team-scoped day/state records or vectors are accepted. A multi-team
    # list is deliberately not selected by array position.
    records: list[Any] = []
    for doc in (day_doc,):
        for key in ("agents", "myAgents", "my_agents", "teamAgents", "team_agents"):
            value = doc.get(key)
            if isinstance(value, list):
                records.append(value)
    vector_docs = (day_doc,)
    if not records and not any(k in day_doc for k in ("positions", "agentPositions", "agent_positions")):
        if any(k in state_doc for k in ("teams", "allTeams", "all_teams")):
            _fail("Multi-team state cannot be used without an explicit authenticated-team selector")
        for key in ("agents", "myAgents", "my_agents", "teamAgents", "team_agents"):
            value = state_doc.get(key)
            if isinstance(value, list):
                records.append(value)
        vector_docs = (state_doc,)
    positions: list[int] = []
    fuels: list[int] = []
    types: list[int] = []
    if records:
        arrays = records
        chosen = arrays[0]
        if any(arr != chosen for arr in arrays[1:]):
            _fail("Day and state responses contain conflicting team agent lists")
        if not 3 <= len(chosen) <= 8:
            _fail("Team agent count must be between 3 and 8")
        for index, agent in enumerate(chosen):
            if not isinstance(agent, dict):
                _fail("Team agent record must be an object", {"agent_index": index})
            pos = _int(next((agent[k] for k in _POS_KEYS if k in agent), None),
                       f"agents[{index}].position", minimum=0)
            fuel = _int(next((agent[k] for k in _FUEL_KEYS if k in agent), None),
                        f"agents[{index}].fuel", minimum=0)
            typ = _int(next((agent[k] for k in _TYPE_KEYS if k in agent), None),
                       f"agents[{index}].type")
            positions.append(pos)
            fuels.append(fuel)
            types.append(typ)
    else:
        vectors = []
        for doc in vector_docs:
            pos = next((doc[k] for k in ("positions", "agentPositions", "agent_positions") if k in doc), None)
            fuel = next((doc[k] for k in ("fuels", "fuel", "agentFuels", "agent_fuels") if k in doc), None)
            typ = next((doc[k] for k in ("types", "agentTypes", "agent_types") if k in doc), None)
            if pos is not None or fuel is not None or typ is not None:
                vectors.append((pos, fuel, typ))
        if not vectors:
            _fail("Snapshot lacks team-scoped positions, fuel, and types")
        if any(item != vectors[0] for item in vectors[1:]):
            _fail("Day and state responses contain conflicting team vectors")
        pos_v, fuel_v, type_v = vectors[0]
        if not isinstance(pos_v, list) or not isinstance(fuel_v, list) or not isinstance(type_v, list):
            _fail("Team vectors positions/fuels/types must all be present")
        if not 3 <= len(pos_v) <= 8 or len(fuel_v) != len(pos_v) or len(type_v) != len(pos_v):
            _fail("Team vectors must have matching lengths for 3 to 8 agents")
        positions = [_int(v, f"positions[{i}]", minimum=0) for i, v in enumerate(pos_v)]
        fuels = [_int(v, f"fuels[{i}]", minimum=0) for i, v in enumerate(fuel_v)]
        types = [_int(v, f"types[{i}]") for i, v in enumerate(type_v)]
    if any(t not in (0, 1) for t in types):
        _fail("Agent types must be 0 (patrol) or 1 (refuel)")
    if any(pos >= len(board.cells) for pos in positions):
        _fail("An agent position lies outside the map")
    if any(board.cells[pos] == 3 for pos in positions):
        _fail("An agent cannot start on pond terrain")
    if any(fuel > board.fuel_limit for fuel in fuels):
        _fail("An agent fuel value exceeds actual fuel capacity")
    return positions, fuels, types


def normalize(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Normalize a complete snapshot into strict team-scoped replay state."""
    if not isinstance(snapshot, dict):
        _fail("Snapshot must be a JSON object")
    if snapshot.get("schema_version") not in {"hexudon.snapshot/v1", "hexudon.cli.snapshot/v1", None}:
        _fail("Unsupported snapshot schema version")
    if snapshot.get("complete_for_submit") is not True:
        _fail("Snapshot is not marked complete_for_submit=true")
    config = _response_data(snapshot, "config")
    board_doc = _optional_response_data(snapshot, "board")
    day_doc = _response_data(snapshot, "day")
    state_doc = _optional_response_data(snapshot, "state")
    board = _board(snapshot, config, board_doc)

    day_val = _one_value((day_doc, state_doc), _DAY_KEYS, "current API day", _is_int)
    day = _int(day_val, "API day", minimum=0)
    step_candidates = _all_values((day_doc, state_doc), _STEP_KEYS)
    step_candidates = [v for v in step_candidates if _is_int(v) and v > 0]
    if step_candidates:
        step_limit = step_candidates[0]
        if any(v != step_limit for v in step_candidates[1:]):
            _fail("Day and state responses contain conflicting step limits")
    elif day < len(board.day_steps):
        step_limit = board.day_steps[day]
    else:
        _fail("Snapshot is missing a current-day step limit")
    if day >= len(board.day_steps):
        _fail("Current API day is outside daySteps")
    if board.day_steps[day] != step_limit:
        # Explicit API steps can be authoritative but must not contradict known rules.
        _fail("Current step limit conflicts with configured daySteps",
              {"expected": board.day_steps[day], "actual": step_limit})

    positions, fuels, types = _team_state(day_doc, state_doc, board)
    roads = _road_state(board, day_doc, state_doc, day)

    target = snapshot.get("target")
    if not isinstance(target, dict):
        target = {}
    response_game_ids = []
    for resource, doc in (("config", config), ("board", board_doc), ("day", day_doc), ("state", state_doc)):
        for key in ("game_id", "gameId"):
            value = doc.get(key)
            if isinstance(value, str) and value:
                response_game_ids.append((resource, value))
    explicit_target_game_id = target.get("game_id")
    target_game_id = target.get("game_id") or snapshot.get("game_id")
    if (not isinstance(explicit_target_game_id, str) or not explicit_target_game_id) and any(
        resource == "board" and _looks_like_team_scoped_id(value)
        for resource, value in response_game_ids
    ):
        _fail("A practice team-scoped board ID requires an explicit target game_id")
    if response_game_ids:
        if target_game_id:
            board_suffixes = []
            for resource, value in response_game_ids:
                if value == target_game_id:
                    continue
                if resource == "board":
                    suffix = _btc_practice_board_team_suffix(
                        target, board_doc, value, explicit_target_game_id
                    )
                    if suffix is None:
                        _fail("Snapshot response game_id does not match target game_id")
                    board_suffixes.append(suffix)
            if board_suffixes and any(suffix != board_suffixes[0] for suffix in board_suffixes[1:]):
                _fail("Snapshot board responses disagree on practice team suffix")
            team_suffix = board_suffixes[0] if board_suffixes else None
            for resource, value in response_game_ids:
                if value == target_game_id or resource == "board":
                    continue
                suffix = _team_suffix_for_target(value, target_game_id)
                if team_suffix is None or suffix != team_suffix:
                    _fail("Snapshot response game_id does not match target game_id")
        elif any(value != response_game_ids[0][1] for _, value in response_game_ids[1:]):
            _fail("Snapshot endpoint responses disagree on game_id")
    deadline = None
    for doc in (day_doc, state_doc, config):
        candidates = _all_values((doc,), {
            "deadline", "deadlineAt", "deadline_at", "closesAt", "closes_at", "endsAt", "ends_at",
        })
        candidates = [v for v in candidates if isinstance(v, (str, int, float)) and not isinstance(v, bool)]
        if candidates:
            deadline = candidates[0]
            break
    state_payload = {
        "board": {
            "height": board.height,
            "width": board.width,
            "cells": list(board.cells),
            "spots": [{"brand": s.brand, "pos": s.pos, "stocks": s.stocks} for s in board.spots],
            "fuel_limit": board.fuel_limit,
            "day_steps": list(board.day_steps),
        },
        "day": day,
        "step_limit": step_limit,
        "agents": [
            {"position": p, "fuel": f, "type": t}
            for p, f, t in zip(positions, fuels, types)
        ],
        "road_state": {str(k): v for k, v in sorted(roads.items())},
    }
    return {
        "board": board,
        "day_state": DayState(day, step_limit, tuple(positions), tuple(fuels), tuple(types), roads),
        "normalized_state": state_payload,
        "replay_state_sha256": digest(state_payload),
        "target": target,
        "deadline": deadline,
        "game_id": target_game_id or (response_game_ids[0][1] if response_game_ids else None),
    }


def _simulate_day(board: Board, state: DayState, actions: list[list[int]]) -> dict[str, Any]:
    """Preserve the original CLI replay shape and error contract."""
    try:
        result = simulate_day(board, state, actions)
    except ReplayError as exc:
        raise CliError("VALIDATION_FAILED", str(exc), 4, exc.details) from exc
    return {key: result[key] for key in (
        "positions", "fuels", "brands", "servings", "road_stay", "stock_left",
    )}


def validate(plan: Any, snapshot: dict[str, Any]) -> dict[str, Any]:
    """Validate and replay a raw payload or versioned plan against snapshot."""
    original = plan
    payload = validate_plan(plan)
    if isinstance(original, dict) and ("kind" in original or "schema_version" in original):
        target = original.get("target")
        if not isinstance(target, dict) or not target.get("service", target.get("base_url")):
            _fail("Versioned plan must include a complete target object")
        snapshot_target = snapshot.get("target", {}) if isinstance(snapshot, dict) else {}
        if not isinstance(snapshot_target, dict):
            _fail("Snapshot must include a target object")
        if target.get("mode") != snapshot_target.get("mode"):
            _fail("Plan target does not match snapshot target", {"field": "mode"})
        if target.get("game_id") != snapshot_target.get("game_id"):
            _fail("Plan target does not match snapshot target", {"field": "game_id"})
        target_service = target.get("service", target.get("base_url"))
        snapshot_service = snapshot_target.get("service", snapshot_target.get("base_url"))
        if not snapshot_service or canonical_url(target_service) != canonical_url(snapshot_service):
            _fail("Plan target does not match snapshot target", {"field": "service"})
    normalized = normalize(snapshot)
    target_game = normalized.get("game_id")
    if target_game and payload["game_id"] != target_game:
        _fail("Plan game_id does not match snapshot target")
    if payload["day"] != normalized["day_state"].day:
        _fail("Plan API day does not match snapshot",
              {"expected": normalized["day_state"].day, "actual": payload["day"]})
    if len(payload["actions"]) != len(normalized["day_state"].positions):
        _fail("Plan agent count does not match snapshot",
              {"expected": len(normalized["day_state"].positions), "actual": len(payload["actions"])})
    replayed = _simulate_day(normalized["board"], normalized["day_state"], payload["actions"])
    return {
        "replay_state_sha256": normalized["replay_state_sha256"],
        "day": normalized["day_state"].day,
        "steps": normalized["day_state"].step_limit,
        "agent_count": len(normalized["day_state"].positions),
        "brands": len(replayed["brands"]),
        "brand_ids": replayed["brands"],
        "servings": replayed["servings"],
        "road_stay": {int(cell): int(count) for cell, count in replayed["road_stay"].items()},
        "final_positions": replayed["positions"],
        "final_fuel": replayed["fuels"],
        "warnings": [],
    }
