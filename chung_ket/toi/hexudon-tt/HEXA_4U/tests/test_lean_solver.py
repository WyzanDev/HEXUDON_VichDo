from __future__ import annotations

from copy import deepcopy
from unittest.mock import patch

import pytest

from hexudon_cli import replay
from hexudon_solver import SolverError, solve
from hexudon_solver import solver


def snapshot(*, teams=None, past_ends_at=False):
    game_id = "lean-practice-game"
    cells = [0] * 64
    spots = [{"brand": 4, "pos": 9, "stocks": 2}, {"brand": 8, "pos": 18, "stocks": 2}]
    agents = [
        {"pos": 0, "fuel": 10, "kind": 0},
        {"pos": 1, "fuel": 10, "kind": 0},
        {"pos": 2, "fuel": 10, "kind": 0},
    ]
    day = {"game_id": game_id, "day": 0, "steps": 4, "agents": agents}
    if past_ends_at:
        day["endsAt"] = 1
    state = {"game_id": game_id}
    if teams is None:
        state["teams"] = [{"team_id": 17, "agents": agents, "distinct_types": []}]
    else:
        state["teams"] = teams
    return {
        "schema_version": "hexudon.snapshot/v1",
        "target": {"service": "http://127.0.0.1:8765", "mode": "practice", "game_id": game_id},
        "complete_for_submit": True,
        "responses": {
            "config": {"ok": True, "status": 200, "data": {
                "game_id": game_id, "map": {"height": 8, "width": 8, "cells": cells},
                "spots": spots, "fuelLimit": 10, "daySteps": [4, 4], "players": 1,
            }},
            "board": {"ok": True, "status": 200, "data": {
                "game_id": game_id, "height": 8, "width": 8, "cells": cells, "spots": spots,
            }},
            "day": {"ok": True, "status": 200, "data": day},
            "state": {"ok": True, "status": 200, "data": state},
            "result": {"ok": True, "status": 200, "data": {"game_id": game_id, "teams": []}},
        },
    }


def test_lean_solver_resolves_team_and_distinct_types_without_assuming_team_54():
    data = snapshot(teams=[
        {"team_id": 17, "distinct_types": [4, 8]},
        {"team_id": 54, "distinct_types": [99]},
    ])
    data["target"]["authenticated_team_id"] = "17"
    state_data = data["responses"]["state"]["data"]
    team_id, team = solver._resolve_team(data, state_data, None)

    assert team_id == "17"
    assert solver._distinct_type_ids(data, team_id, team, state_data) == {4, 8}


def test_lean_solver_rejects_ambiguous_multiteam_state():
    data = snapshot(teams=[
        {"team_id": 17, "distinct_types": [4]},
        {"team_id": 18, "distinct_types": [8]},
    ])

    with pytest.raises(SolverError, match="multiple teams"):
        solver._resolve_team(data, data["responses"]["state"]["data"], None)


def test_lean_solver_returns_raw_plan_and_ignores_historical_practice_ends_at():
    data = snapshot(past_ends_at=True)
    plan = {"game_id": "lean-practice-game", "day": 0, "actions": [[-4], [-4], [-4]]}
    candidate = {"plan": plan, "rank": (2, 2, 0), "total_match": 2, "day_types": 2,
                 "servings": 0, "profile_id": "route_throughput", "lane": "route",
                 "stock_reservation": 0, "terminal": {"stranded": 0, "reserve": 30},
                 "sim": {"positions": [0, 1, 2], "fuels": [10, 10, 10], "road_stay": {},
                         "day_brands": [4, 8], "servings": 0}, "day_brands": {4, 8}}
    # The native compiler/search is replaced so this contract test needs no
    # compiler or network. Historical endsAt does not shorten local execution.
    with patch.object(solver, "_run_lane", return_value=(candidate, 0.0)):
        plan = solve(data, budget_seconds=2)

    assert set(plan) == {"game_id", "day", "actions"}
    assert plan == {"game_id": "lean-practice-game", "day": 0, "actions": [[-4], [-4], [-4]]}


def test_lean_solver_preserves_special_lineup_wait_fallback():
    data = snapshot()
    agents = data["responses"]["day"]["data"]["agents"]
    for agent in agents:
        agent["kind"] = 1  # No patrol vehicle: V5.5 special-lineup fallback.
    data["responses"]["state"]["data"]["teams"][0]["agents"] = deepcopy(agents)

    with patch.object(solver, "_run_lane", side_effect=AssertionError("native lane must not run")):
        plan = solve(data)

    assert plan == {"game_id": "lean-practice-game", "day": 0, "actions": [[-4], [-4], [-4]]}


def test_lean_solver_team_suffix_mismatch_does_not_fall_back_to_only_state_team():
    data = snapshot(teams=[{"team_id": 55, "distinct_types": []}])
    data["target"].update({"adapter": "btc", "mode": "practice"})
    data["responses"]["board"]["data"].update({"is_practice": True,
                                                    "game_id": "lean-practice-game:54"})
    with pytest.raises(SolverError, match="does not identify a state team"):
        solver._resolve_team(data, data["responses"]["state"]["data"], None)


def test_lean_solver_selection_keeps_incumbent_when_carried_state_changes():
    board = solver.core.Board(
        height=8, width=8, cells=[0] * 64,
        spots=[solver.core.Spot(4, 9, 1), solver.core.Spot(8, 18, 1)],
        fuel_limit=10, day_steps=[4, 4],
    )
    day = solver.core.DayState(0, 4, [0, 1, 2], [10, 10, 10], [0, 0, 0], {})

    def candidate(profile, lane, servings, positions):
        sim = {"positions": positions, "fuels": [10, 10, 10], "road_stay": {},
               "day_brands": [4], "servings": servings}
        return {
            "profile_id": profile, "lane": lane, "stock_reservation": 0,
            "sim": sim, "day_brands": {4}, "total_match": 1, "day_types": 1,
            "servings": servings, "terminal": {"stranded": 0, "reserve": 30},
            "rank": (1, 1, servings),
        }

    incumbent = candidate("mobile_progress", "mobile_progress", 2, [0, 1, 2])
    higher_servings_changed_state = candidate("route_deep", "route", 9, [1, 0, 2])
    chosen = solver._select([incumbent, higher_servings_changed_state], board, day, set())

    assert chosen is incumbent


def test_lean_solver_always_guards_incumbent_after_coverage_is_complete():
    board = solver.core.Board(height=8, width=8, cells=[0] * 64,
                              spots=[solver.core.Spot(4, 9, 1), solver.core.Spot(8, 18, 1)],
                              fuel_limit=10, day_steps=[4, 4])
    day = solver.core.DayState(0, 4, [0, 1], [10, 10], [0, 1], {})

    def candidate(profile, positions, servings, reservation=0, lane="mobile_progress"):
        return {"profile_id": profile, "lane": lane, "stock_reservation": reservation,
                "sim": {"positions": positions, "fuels": [10, 10], "road_stay": {},
                        "day_brands": [4], "servings": servings},
                "day_brands": {4}, "total_match": 2, "day_types": 1,
                "servings": servings, "terminal": {"stranded": 0, "reserve": 20},
                "rank": (2, 1, servings)}

    incumbent = candidate("mobile_progress", [0, 1], 1)
    proposed = candidate("route_stock", [1, 0], 8, reservation=1, lane="route")
    chosen = solver._select([incumbent, proposed], board, day, {4, 8})

    assert chosen is incumbent


def test_lean_solver_best_tie_preserves_original_completion_order():
    first = {"rank": (2, 2, 6), "profile_id": "route_throughput", "terminal": {"reserve": 1}}
    second = {"rank": (2, 2, 6), "profile_id": "route_deep", "terminal": {"reserve": 99}}
    assert solver._best([first, second]) is first


def test_lean_solver_primary_order_and_rescue_order_are_v55_ordered():
    data = snapshot()
    data["responses"]["day"]["data"]["agents"][0]["kind"] = 1
    data["responses"]["state"]["data"]["teams"][0]["agents"] = deepcopy(
        data["responses"]["day"]["data"]["agents"])
    calls = []

    def fake_lane(lane, profile, reservation, *args, **kwargs):
        calls.append((profile, lane, reservation))
        return None, 0.0

    with patch.object(solver, "_run_lane", side_effect=fake_lane):
        with pytest.raises(SolverError, match="no valid candidate"):
            solve(data, budget_seconds=25)

    assert calls == [*solver.PRIMARY_LANES, *solver.RESCUE_LANES]


def test_lean_solver_uses_original_per_profile_native_budgets():
    assert solver.PROFILE_BUDGET_MS == {
        "route_throughput": 3500, "route_deep": 4000, "route_stock": 4000,
        "mobile_progress": 1400, "mobile_service": 1400, "beam_rescue": 2500,
    }
    data = snapshot()
    normalized = replay.normalize(data)
    board, day = solver._to_legacy_models(data, normalized)
    data["responses"]["config"]["data"]["game_id"] = "lean-practice-game:54"
    seen = {}
    scored = {}

    def run_route(lane, text, timeout, *, budget_ms, setup_timeout):
        seen.update(lane=lane, timeout=timeout, budget_ms=budget_ms, setup_timeout=setup_timeout)
        return {"actions": [[-4], [-4], [-4]]}

    def score(*args):
        scored["game_id"] = args[-1]
        return {"candidate": True}

    with patch.object(solver.native, "ensure_binary", return_value=object()) as ensure, \
         patch.object(solver.native, "route_input", return_value="input") as route_input, \
         patch.object(solver.native, "run_route", side_effect=run_route), \
         patch.object(solver, "_score_candidate", side_effect=score):
        candidate, elapsed = solver._run_lane(
            "route", "route_throughput", 0, board, day, set(), data, 10.0, None, 0, 0, 45.0,
            game_id="lean-practice-game")

    assert candidate == {"candidate": True}
    assert seen["budget_ms"] == 3500
    assert seen["timeout"] == pytest.approx(10.0)
    assert seen["setup_timeout"] == 0.01
    ensure.assert_called_once_with("route_service", 45.0)
    assert route_input.call_args.kwargs["budget_ms"] == 3500
    assert elapsed >= 0
    assert scored["game_id"] == "lean-practice-game"


def test_lean_solver_mobile_constructor_keeps_remaining_process_timeout():
    data = snapshot()
    normalized = replay.normalize(data)
    board, day = solver._to_legacy_models(data, normalized)
    seen = {}

    def run_mobile(lane, config, day_doc, history, timeout, incumbent, *, budget_ms, setup_timeout):
        seen.update(timeout=timeout, budget_ms=budget_ms)
        return {"actions": [[-4], [-4], [-4]]}

    with patch.object(solver.native, "ensure_binary", return_value=object()), \
         patch.object(solver.native, "run_mobile", side_effect=run_mobile), \
         patch.object(solver, "_score_candidate", return_value={"candidate": True}):
        candidate, _ = solver._run_lane("mobile_progress", "mobile_progress", 0, board, day,
                                         set(), data, 8.0, None, 0, 0, 45.0,
                                         game_id="lean-practice-game")

    assert candidate == {"candidate": True}
    assert seen == {"timeout": 8.0, "budget_ms": 1400}


def test_lean_solver_mobile_history_keeps_v55_zero_counters():
    data = snapshot()
    normalized = replay.normalize(data)
    board, day = solver._to_legacy_models(data, normalized)
    _, _, history = solver._mobile_documents(board, day, {4, 8}, 123, 456)
    assert history == {"match_brands": [4, 8], "daily_brands_sum": 0, "total_parts": 0}


def test_lean_solver_cold_build_allowance_is_separate_from_search_budget():
    data = snapshot()
    normalized = replay.normalize(data)
    board, day = solver._to_legacy_models(data, normalized)
    seen = {}

    def run_route(lane, text, timeout, *, budget_ms, setup_timeout):
        seen.update(timeout=timeout, budget_ms=budget_ms)
        return {"actions": [[-4], [-4], [-4]]}

    with patch.object(solver.native, "ensure_binary", return_value=object()) as ensure, \
         patch.object(solver.native, "route_input", return_value="input"), \
         patch.object(solver.native, "run_route", side_effect=run_route), \
         patch.object(solver, "_score_candidate", return_value={"candidate": True}):
        candidate, _ = solver._run_lane("route", "route_throughput", 0, board, day, set(),
                                         data, 0.2, None, 0, 0, 90.0,
                                         game_id="lean-practice-game")

    assert candidate == {"candidate": True}
    ensure.assert_called_once_with("route_service", 90.0)
    assert seen["timeout"] == pytest.approx(0.2)
    assert seen["budget_ms"] == 144


def test_lean_solver_all_patrol_runs_patrol_only_capable_mobile_lanes():
    data = snapshot()
    agents = data["responses"]["day"]["data"]["agents"]
    for agent in agents:
        agent["kind"] = 0
    data["responses"]["state"]["data"]["teams"][0]["agents"] = deepcopy(agents)
    calls = []

    def fake_lane(lane, profile, reservation, *args, **kwargs):
        calls.append((profile, lane))
        return None, 0.0

    with patch.object(solver, "_run_lane", side_effect=fake_lane):
        with pytest.raises(SolverError, match="no valid candidate"):
            solve(data, budget_seconds=5)

    assert calls == [("mobile_progress", "mobile_progress"), ("mobile_service", "mobile_service")]


def test_lean_solver_fails_instead_of_returning_wait_when_every_lane_fails():
    with patch.object(solver.native, "ensure_binary", side_effect=RuntimeError("C++20 compiler missing")):
        with pytest.raises(SolverError, match=r"C\+\+20 compiler missing"):
            solve(snapshot(), budget_seconds=2)


def test_lean_solver_rejects_candidate_when_canonical_replay_disagrees():
    data = snapshot()
    normalized = replay.normalize(data)
    board, day = solver._to_legacy_models(data, normalized)
    bad_canonical = {
        "day": 0, "agent_count": 3, "brand_ids": [99], "brands": 1,
        "servings": 0, "final_positions": [0, 1, 2], "final_fuel": [10, 10, 10],
    }
    with patch.object(solver.canonical_replay, "validate", return_value=bad_canonical):
        result = solver._score_candidate([[-4], [-4], [-4]], "mobile_progress", "mobile_progress", 0,
                                         data, board, day, set(), "lean-practice-game")

    assert result is None
