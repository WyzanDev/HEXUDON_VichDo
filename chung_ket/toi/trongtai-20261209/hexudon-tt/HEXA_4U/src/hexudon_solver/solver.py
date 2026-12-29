"""Headless V5.5 Portfolio Stable planner.

The candidate engines and adaptive coordinator are extracted from the
V5.5 Control Panel. The CLI replay is the authority for snapshot normalization
and candidate validity; the copied V5.5 simulator supplies only the terminal
health and critical-brand tie-breaks used by the original selector.
"""
from __future__ import annotations

import copy
import json
import math
import subprocess
import time
from typing import Any

from hexudon_cli import replay as canonical_replay

from . import _beam_core as core
from . import _offline_simulator as offline
from . import native


class SolverError(ValueError):
    pass


PROFILE_BUDGET_MS = {
    "route_throughput": 3500,
    "route_deep": 4000,
    "route_stock": 4000,
    "mobile_progress": 1400,
    "mobile_service": 1400,
    "beam_rescue": 2500,
}
PRIMARY_LANES = (
    ("route_throughput", "route", 0),
    ("route_deep", "route", 0),
    ("route_stock", "route", 1),
    ("mobile_progress", "mobile_progress", 0),
)
RESCUE_LANES = (
    ("mobile_service", "mobile_service", 0),
    ("beam_rescue", "beam_refuel", 0),
)


def _response(snapshot: dict[str, Any], name: str) -> dict[str, Any]:
    response = (snapshot.get("responses") or {}).get(name)
    if not isinstance(response, dict) or response.get("ok") is not True or not isinstance(response.get("data"), dict):
        return {}
    return response["data"]


def _team_id(item: Any) -> str | None:
    if isinstance(item, dict):
        for key in ("team_id", "teamId", "player_id", "playerId", "id", "user_id", "userId"):
            if key in item and item[key] is not None:
                return str(item[key])
    return None


def _state_teams(state: dict[str, Any]) -> list[tuple[str | None, dict[str, Any]]]:
    teams = state.get("teams")
    if isinstance(teams, dict):
        return [(str(key), value) for key, value in teams.items() if isinstance(value, dict)]
    if isinstance(teams, list):
        return [(_team_id(item), item) for item in teams if isinstance(item, dict)]
    return []


def _resolve_team(snapshot: dict[str, Any], state: dict[str, Any], explicit_team_id: str | int | None) -> tuple[str | None, dict[str, Any] | None]:
    teams = _state_teams(state)
    target = snapshot.get("target") if isinstance(snapshot.get("target"), dict) else {}
    identity = snapshot.get("identity") if isinstance(snapshot.get("identity"), dict) else {}
    declared = explicit_team_id
    if declared is None:
        for source, key in ((target, "authenticated_team_id"), (target, "team_id"),
                            (identity, "team_id"), (snapshot, "authenticated_team_id")):
            if source.get(key) is not None:
                declared = source[key]
                break
    if declared is not None:
        wanted = str(declared)
        matched = [(tid, row) for tid, row in teams if tid == wanted or _team_id(row) == wanted]
        if len(matched) == 1:
            return matched[0]
        if teams:
            raise SolverError("Authenticated team selector does not identify exactly one state team")
    marked = [(tid, row) for tid, row in teams
              if any(row.get(key) is True for key in ("is_self", "isSelf", "authenticated", "is_authenticated", "isAuthenticated", "mine"))]
    if len(marked) == 1:
        return marked[0]
    if len(marked) > 1:
        raise SolverError("Snapshot marks more than one team as authenticated")
    # BTC practice boards may be team-scoped (`<game_id>_<team_id>`). The CLI
    # replay has already verified this suffix against target.game_id.
    try:
        from hexudon_cli.replay import _btc_practice_board_team_suffix
        board = _response(snapshot, "board")
        config = _response(snapshot, "config")
        board_id = next((doc.get(k) for doc in (board, config) for k in ("game_id", "gameId") if isinstance(doc.get(k), str)), None)
        if board_id:
            suffix = _btc_practice_board_team_suffix(target, board, board_id, target.get("game_id"))
            if suffix:
                matched = [(tid, row) for tid, row in teams if tid == str(suffix) or _team_id(row) == str(suffix)]
                if len(matched) == 1:
                    return matched[0]
                if teams:
                    raise SolverError("Team-scoped practice board does not identify a state team")
    except SolverError:
        raise
    except (ImportError, TypeError, ValueError):
        pass
    if len(teams) == 1:
        return teams[0]
    if not teams:
        # A team-scoped API day can be authoritative even when /state has no
        # teams collection. It is validated below by replay.normalize.
        return None, None
    raise SolverError("Snapshot has multiple teams and no authenticated-team selector")


def _distinct_type_ids(snapshot: dict[str, Any], team_id: str | None,
                       team: dict[str, Any] | None, state: dict[str, Any]) -> set[int]:
    scoped_docs: list[dict[str, Any]] = []
    if team is not None:
        scoped_docs.append(team)
    result = _response(snapshot, "result")
    for doc in (result, _response(snapshot, "history")):
        if not doc:
            continue
        records = [node for _, node in core.walk(doc) if isinstance(node, dict) and _team_id(node) is not None]
        if team_id is not None:
            matches = [node for node in records if _team_id(node) == team_id]
            if len(matches) > 1:
                raise SolverError("Snapshot contains multiple score records for the authenticated team")
            if matches:
                scoped_docs.extend(matches)
            elif records:
                raise SolverError("Snapshot has score records but none identify the authenticated team")
            elif not records:
                scoped_docs.append(doc)
        elif len(records) == 1:
            scoped_docs.extend(records)
        elif len(records) > 1:
            raise SolverError("Snapshot contains multiple score records without an authenticated-team selector")
        elif not records:
            scoped_docs.append(doc)
    if team is None and not scoped_docs:
        scoped_docs.append(state)
    collected: set[int] = set()
    for doc in scoped_docs:
        collected.update(core.extract_collected_brands(doc))
    # Values are often returned under the team's `distinct_types` key rather
    # than the older brand-ID field names understood by the generic extractor.
    for source in scoped_docs:
        for key in ("distinct_types", "distinctTypes", "match_distinct_types", "matchDistinctTypes"):
            if key not in source:
                continue
            value = source[key]
            if type(value) is int:
                if value and not collected:
                    raise SolverError("distinct_types is a count without brand IDs; exact match coverage cannot be resolved")
                continue
            if not isinstance(value, (list, tuple, set)):
                raise SolverError("distinct_types must contain the collected brand IDs")
            for item in value:
                if isinstance(item, dict):
                    item = next((item[k] for k in ("brand", "brand_id", "brandId", "type", "id") if k in item), None)
                if type(item) is int:
                    collected.add(item)
                elif isinstance(item, str) and item.strip().lstrip("+-").isdigit():
                    collected.add(int(item.strip()))
                else:
                    raise SolverError("distinct_types contains a brand ID that is not an integer")
    return collected


def _to_legacy_models(snapshot: dict[str, Any], normalized: dict[str, Any]) -> tuple[Any, Any]:
    b = normalized["board"]
    d = normalized["day_state"]
    board = core.Board(
        height=b.height, width=b.width, cells=list(b.cells),
        spots=[core.Spot(brand=s.brand, pos=s.pos, stocks=s.stocks) for s in b.spots],
        fuel_limit=b.fuel_limit, day_steps=list(b.day_steps),
        busy_threshold=None, jammed_threshold=None,
        is_practice=((snapshot.get("target") or {}).get("mode") == "practice"), players=1,
    )
    day = core.DayState(d.day, d.step_limit, list(d.positions), list(d.fuels), list(d.types), dict(d.road_state))
    config = _response(snapshot, "config")
    players = core.find_value_by_key(config, {"players", "playerCount", "player_count"}, lambda x: core.as_int(x) is not None)[0]
    busy = core.find_value_by_key(config, {"busyThreshold", "busy_threshold", "congestionThreshold", "congestion_threshold"}, lambda x: core.as_int(x) is not None)[0]
    jam = core.find_value_by_key(config, {"jammedThreshold", "jammed_threshold", "jamThreshold", "jam_threshold"}, lambda x: core.as_int(x) is not None)[0]
    if core.as_int(players) is not None:
        board.players = int(players)
    if core.as_int(busy) is not None:
        board.busy_threshold = int(busy)
    if core.as_int(jam) is not None:
        board.jammed_threshold = int(jam)
    return board, day


def _adapt_selector_snapshot(snapshot: dict[str, Any], normalized: dict[str, Any]) -> dict[str, Any]:
    """Give the V5.5 parser one unambiguous team-scoped day view."""
    clone = copy.deepcopy(snapshot)
    responses = clone.setdefault("responses", {})
    response = responses.get("day")
    if not isinstance(response, dict) or not isinstance(response.get("data"), dict):
        raise SolverError("Snapshot is missing a complete day response")
    data = response["data"]
    ds = normalized["day_state"]
    data["day"] = ds.day
    data["steps"] = ds.step_limit
    data["agents"] = [{"kind": int(t), "pos": int(p), "fuel": int(f)}
                      for p, f, t in zip(ds.positions, ds.fuels, ds.types)]
    data["road_condition"] = {str(k): v for k, v in ds.road_state.items()}
    return clone


def _score_candidate(actions: Any, lane: str, profile_id: str, stock_reservation: int,
                     snapshot: dict[str, Any], board: Any, day: Any, existing: set[int], game_id: str) -> dict[str, Any] | None:
    if not isinstance(actions, list):
        return None
    plan = {"game_id": game_id, "day": day.day, "actions": actions}
    try:
        canonical = canonical_replay.validate(plan, snapshot)
        legacy = offline.simulate_day(board, day, actions)
    except Exception:
        return None
    # Refuse drift between the canonical submit gate and the extracted V5.5
    # tie-break simulator; do not rank a plan one ruleset accepts differently.
    legacy_brands = sorted(int(x) for x in legacy.get("day_brands", []))
    if (canonical["day"] != day.day or canonical["agent_count"] != len(day.positions)
            or canonical["brand_ids"] != legacy_brands
            or canonical["brands"] != len(legacy_brands)
            or canonical["servings"] != int(legacy.get("servings", -1))
            or canonical["final_positions"] != legacy.get("positions")
            or canonical["final_fuel"] != legacy.get("fuels")):
        return None
    terminal = offline.terminal_health(board, day, legacy)
    return {
        "profile_id": profile_id, "lane": lane, "stock_reservation": stock_reservation,
        "plan": plan, "sim": legacy, "day_brands": set(legacy_brands),
        "total_match": len(existing | set(legacy_brands)), "day_types": len(legacy_brands),
        "servings": int(legacy["servings"]), "terminal": terminal,
        "rank": (len(existing | set(legacy_brands)), len(legacy_brands), int(legacy["servings"])),
    }


def _candidate_carried(candidate: dict[str, Any], existing: set[int]) -> tuple[Any, ...]:
    sim = candidate["sim"]
    return (list(sim["positions"]), list(sim["fuels"]),
            sorted((int(p), int(v)) for p, v in sim.get("road_stay", {}).items() if int(v)),
            frozenset(existing | candidate["day_brands"]))


def _coverage_filter(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    best = max(c["total_match"] for c in candidates)
    candidates = [c for c in candidates if c["total_match"] == best]
    best_day = max(c["day_types"] for c in candidates)
    return [c for c in candidates if c["day_types"] == best_day]


def _finish_filter(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    best_servings = max(c["servings"] for c in candidates)
    candidates = [c for c in candidates if c["servings"] == best_servings]
    least_stranded = min(int(c["terminal"].get("stranded", 0)) for c in candidates)
    candidates = [c for c in candidates if int(c["terminal"].get("stranded", 0)) == least_stranded]
    best_reserve = max(int(c["terminal"].get("reserve", 0)) for c in candidates)
    return [c for c in candidates if int(c["terminal"].get("reserve", 0)) == best_reserve]


def _select(candidates: list[dict[str, Any]], board: Any, day: Any, existing: set[int]) -> dict[str, Any] | None:
    if not candidates:
        return None
    all_brands = {int(s.brand) for s in board.spots}
    adaptive = True
    coverage_incomplete = len(existing) < len(all_brands)
    baseline = [c for c in candidates if not c["stock_reservation"]] or candidates[:]
    if coverage_incomplete:
        completing = [c for c in baseline if c["total_match"] >= len(all_brands)]
        if completing:
            incumbent_pool = _coverage_filter(completing)
        else:
            progress = [c for c in baseline if c["lane"] == "mobile_progress"]
            incumbent_pool = _coverage_filter(progress or baseline)
    else:
        incumbent_pool = _coverage_filter(baseline)
    incumbent = sorted(_finish_filter(incumbent_pool), key=lambda c: c["profile_id"])[0]

    proposed_pool = _coverage_filter(candidates[:])
    max_servings = max(c["servings"] for c in proposed_pool)
    proposed_pool = [c for c in proposed_pool if c["servings"] == max_servings]
    if coverage_incomplete:
        difficulty = offline.brand_difficulty(board, day)
        critical = lambda c: sum(difficulty.get(brand, 0) for brand in c["day_brands"] - existing)
        best_critical = max(critical(c) for c in proposed_pool)
        proposed_pool = [c for c in proposed_pool if critical(c) == best_critical]
    least_stranded = min(int(c["terminal"].get("stranded", 0)) for c in proposed_pool)
    proposed_pool = [c for c in proposed_pool if int(c["terminal"].get("stranded", 0)) == least_stranded]
    best_reserve = max(int(c["terminal"].get("reserve", 0)) for c in proposed_pool)
    proposed_pool = [c for c in proposed_pool if int(c["terminal"].get("reserve", 0)) == best_reserve]
    proposed = sorted(proposed_pool, key=lambda c: c["profile_id"])[0]
    if adaptive and day.day + 1 < len(board.day_steps):
        completes_match = proposed["total_match"] >= len(all_brands) > incumbent["total_match"]
        same_state = _candidate_carried(proposed, existing) == _candidate_carried(incumbent, existing)
        if not (completes_match or same_state):
            return incumbent
    return proposed


def _mobile_documents(board: Any, day: Any, existing: set[int], day_sum: int, total_parts: int) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    cells = [board.cells[r * board.width:(r + 1) * board.width] for r in range(board.height)]
    config = {
        "daySteps": list(board.day_steps), "map": {"height": board.height, "width": board.width, "cells": cells},
        "spots": [{"brand": s.brand, "pos": s.pos, "stocks": s.stocks} for s in board.spots],
        "agents": list(day.positions), "fuelLimits": board.fuel_limit, "players": int(board.players),
        "busyThreshold": int(board.busy_threshold or 1), "jammedThreshold": int(board.jammed_threshold or 2),
    }
    roads = {"smooth": 0, "congested": 1, "jammed": 2}
    day_doc = {"day": day.day, "steps": day.step_limit,
               "agents": [{"kind": int(day.types[i]), "pos": int(day.positions[i]), "fuel": int(day.fuels[i])}
                          for i in range(len(day.positions))],
               "road_condition": {str(k): roads[v] for k, v in day.road_state.items()}}
    # V5.5's external mobile adapter sends these counters as zero; preserve that
    # search behavior even when state documents happen to expose cumulative values.
    history = {"match_brands": sorted(existing), "daily_brands_sum": 0, "total_parts": 0}
    return config, day_doc, history


def _run_lane(lane: str, profile_id: str, stock_reservation: int, board: Any, day: Any,
              existing: set[int], snapshot: dict[str, Any], timeout: float,
              incumbent: list[list[int]] | None, day_sum: int, total_parts: int,
              setup_timeout: float, diagnostics: list[str] | None = None,
              *, game_id: str) -> tuple[dict[str, Any] | None, float]:
    if timeout <= 0.05:
        return None, 0.0
    budget_ms = PROFILE_BUDGET_MS[profile_id]
    # The profile caps native search work; process time retains the full shared
    # planning allowance for constructor and input/output overhead.
    search_timeout = timeout
    search_start = None
    try:
        native_lane = "route_service" if lane.startswith("route") else "beam_refuel" if lane == "beam_refuel" else lane
        # Cold compilation has its own finite setup allowance and does not consume
        # the portfolio's bounded native-search budget.
        binary = native.ensure_binary(native_lane, setup_timeout)
        search_start = time.monotonic()
        if search_timeout >= budget_ms / 1000.0 / 0.72:
            effective_budget_ms = budget_ms
        else:
            effective_budget_ms = max(1, int(search_timeout * 1000 * 0.72))
        if lane.startswith("route"):
            params = {"route_throughput": (7, 90), "route_deep": (12, 170), "route_stock": (12, 170)}[profile_id]
            text = native.route_input(board, day, existing, candidate_k=params[0], rounds=params[1],
                                      budget_ms=effective_budget_ms, stock_reservation=stock_reservation)
            result = native.run_route("route_service", text, search_timeout, budget_ms=effective_budget_ms,
                                      setup_timeout=0.01)
        elif lane == "beam_refuel":
            text = native.route_input(board, day, existing, candidate_k=7, rounds=55,
                                      budget_ms=effective_budget_ms)
            result = native.run_route("beam_refuel", text, search_timeout, budget_ms=effective_budget_ms,
                                      setup_timeout=0.01)
        else:
            config, day_doc, history = _mobile_documents(board, day, existing, day_sum, total_parts)
            result = native.run_mobile(lane, config, day_doc, history, search_timeout, incumbent,
                                       budget_ms=effective_budget_ms, setup_timeout=0.01)
        candidate = _score_candidate(result.get("actions"), lane, profile_id, stock_reservation,
                                     snapshot, board, day, existing, game_id)
        elapsed = time.monotonic() - search_start
        return candidate, elapsed
    except (OSError, RuntimeError, TimeoutError, subprocess.TimeoutExpired, ValueError, KeyError) as exc:
        if diagnostics is not None:
            detail = " ".join(str(exc).split())
            diagnostics.append(f"{profile_id}: {type(exc).__name__}: {detail[:220]}")
        return None, max(0.0, time.monotonic() - search_start) if search_start is not None else 0.0


def _lineup_fallback(day: Any, existing: set[int], game_id: str) -> dict[str, Any] | None:
    """Mirror V5.5's per-method special-lineup guard for this portfolio."""
    if not day.types or any(t not in (0, 1) for t in day.types):
        raise SolverError("Snapshot contains an unsupported vehicle lineup")
    patrols = [i for i, kind in enumerate(day.types) if kind == 0]
    refuels = [i for i, kind in enumerate(day.types) if kind == 1]
    if patrols and refuels:
        return None
    if patrols:
        # Both mobile solver descriptors explicitly support patrol-only teams.
        return None
    return {"game_id": game_id, "day": day.day,
            "actions": [[-day.step_limit] for _ in day.positions]}


def solve(snapshot: dict[str, Any], *, budget_seconds: float = 25.0,
          setup_timeout_seconds: float = 120.0,
          authenticated_team_id: str | int | None = None) -> dict[str, Any]:
    """Return a raw plan for one complete, submit-ready snapshot.

    ``budget_seconds`` bounds portfolio search/replay work. Native compilation
    has the separate finite ``setup_timeout_seconds`` allowance. A
    practice snapshot's historical ``endsAt`` is metadata and does not shorten
    this local budget; runner-level timeout remains the outer bound.
    """
    if not isinstance(snapshot, dict):
        raise SolverError("Snapshot must be an object")
    if isinstance(budget_seconds, bool) or not isinstance(budget_seconds, (int, float)) or not math.isfinite(budget_seconds) or budget_seconds <= 0:
        raise SolverError("budget_seconds must be a positive finite number")
    if isinstance(setup_timeout_seconds, bool) or not isinstance(setup_timeout_seconds, (int, float)) or not math.isfinite(setup_timeout_seconds) or setup_timeout_seconds <= 0:
        raise SolverError("setup_timeout_seconds must be a positive finite number")
    # The current runner protocol sends complete snapshots. This call validates
    # board, current day, exact fuel/types/road state, target game and agent count.
    normalized = canonical_replay.normalize(snapshot)
    state, result = _response(snapshot, "state"), _response(snapshot, "result")
    team_id, team = _resolve_team(snapshot, state, authenticated_team_id)
    existing = _distinct_type_ids(snapshot, team_id, team, state)
    snapshot = _adapt_selector_snapshot(snapshot, normalized)
    # Re-normalize the safe day view; the authoritative CLI replay API must
    # accept every snapshot used by the portfolio itself.
    normalized = canonical_replay.normalize(snapshot)
    board, day = _to_legacy_models(snapshot, normalized)
    game_id = normalized.get("game_id") or _response(snapshot, "config").get("game_id") or (snapshot.get("target") or {}).get("game_id")
    if not isinstance(game_id, str) or not game_id:
        raise SolverError("Snapshot must provide its target game_id")
    fallback = _lineup_fallback(day, existing, game_id)
    if fallback is not None:
        return fallback
    setup_deadline = time.monotonic() + float(setup_timeout_seconds)
    search_spent = 0.0
    diagnostics: list[str] = []
    # Carry-over score values may be absent in local practice. They only affect
    # native lookahead, not canonical candidate scoring.
    day_sum = 0
    total_parts = 0
    if team:
        for key in ("cumulative_daily_distinct_types", "daily_distinct_types_sum", "distinct_types_sum"):
            if type(team.get(key)) is int:
                day_sum = team[key]; break
        for key in ("total_parts", "total_servings", "servings"):
            if type(team.get(key)) is int:
                total_parts = team[key]; break

    candidates: list[dict[str, Any]] = []
    lane_sequence = PRIMARY_LANES
    rescue_sequence = RESCUE_LANES
    all_brands = {int(s.brand) for s in board.spots}
    for profile_id, lane, reservation in lane_sequence:
        remaining = float(budget_seconds) - search_spent
        if remaining <= 0:
            break
        if not any(kind == 1 for kind in day.types) and lane == "route":
            continue
        incumbent = None
        best = _best(candidates)
        if lane == "mobile_progress" and best and best["total_match"] >= len(all_brands) and best["day_types"] >= len(all_brands):
            incumbent = best["plan"]["actions"]
        candidate, elapsed = _run_lane(lane, profile_id, reservation, board, day, existing, snapshot,
                                       remaining, incumbent, day_sum, total_parts,
                                       max(0.0, setup_deadline - time.monotonic()), diagnostics,
                                       game_id=game_id)
        search_spent += elapsed
        if candidate:
            candidates.append(candidate)
    best = _best(candidates)
    rescue_needed = (not best or best["total_match"] < len(all_brands) or best["day_types"] < len(all_brands))
    if rescue_needed:
        for profile_id, lane, reservation in rescue_sequence:
            remaining = float(budget_seconds) - search_spent
            if remaining <= 0:
                break
            if not any(kind == 1 for kind in day.types) and lane == "beam_refuel":
                continue
            incumbent = _best(candidates)
            candidate, elapsed = _run_lane(lane, profile_id, reservation, board, day, existing, snapshot,
                                           remaining, incumbent["plan"]["actions"] if incumbent else None,
                                           day_sum, total_parts,
                                           max(0.0, setup_deadline - time.monotonic()), diagnostics,
                                           game_id=game_id)
            search_spent += elapsed
            if candidate:
                candidates.append(candidate)
    chosen = _select(candidates, board, day, existing)
    if chosen is not None:
        return chosen["plan"]
    message = "V5.5 portfolio produced no valid candidate within the configured build and search budgets"
    if diagnostics:
        message += ". Lane diagnostics: " + "; ".join(diagnostics[:6])
    raise SolverError(message)


def _best(candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    # V5.5 retains portfolio completion order when official score tuples tie.
    return max(candidates, key=lambda c: c["rank"]) if candidates else None
