from __future__ import annotations

import pytest

from hexudon_cli import replay
from hexudon_solver import solver


def _mixed_practice_snapshot() -> dict:
    game_id = "native-integration-game"
    agents = [
        {"pos": 0, "fuel": 10, "kind": 0},
        {"pos": 1, "fuel": 10, "kind": 1},
        {"pos": 2, "fuel": 10, "kind": 0},
    ]
    spots = [
        {"brand": 4, "pos": 9, "stocks": 3},
        {"brand": 8, "pos": 18, "stocks": 3},
        {"brand": 12, "pos": 63, "stocks": 3},
    ]
    cells = [0] * 64
    return {
        "schema_version": "hexudon.snapshot/v1",
        "target": {"service": "http://127.0.0.1:9", "mode": "practice", "game_id": game_id},
        "complete_for_submit": True,
        "responses": {
            "config": {"ok": True, "status": 200, "data": {
                "game_id": game_id, "map": {"height": 8, "width": 8, "cells": cells},
                "spots": spots, "fuelLimit": 10, "daySteps": [4, 4], "players": 1,
            }},
            "board": {"ok": True, "status": 200, "data": {
                "game_id": game_id, "height": 8, "width": 8, "cells": cells, "spots": spots,
            }},
            "day": {"ok": True, "status": 200, "data": {
                "game_id": game_id, "day": 0, "steps": 4, "agents": agents,
            }},
            "state": {"ok": True, "status": 200, "data": {
                "game_id": game_id,
                "teams": [{"team_id": 17, "agents": agents, "distinct_types": []}],
            }},
            "result": {"ok": True, "status": 200, "data": {"game_id": game_id, "teams": []}},
        },
    }


def test_lean_solver_native_portfolio_replays_two_reachable_brands(tmp_path, monkeypatch):
    try:
        solver.native._compiler()
    except RuntimeError as exc:
        pytest.skip(str(exc))

    cache = tmp_path / "native-cache"
    cache.mkdir()
    monkeypatch.setattr(solver.native, "_cache_root", lambda: cache)
    for lane in ("route_service", "mobile_progress", "mobile_service", "beam_refuel"):
        solver.native.ensure_binary(lane, timeout=120.0)

    snapshot = _mixed_practice_snapshot()
    plan = solver.solve(snapshot, budget_seconds=25.0, setup_timeout_seconds=120.0)
    replayed = replay.validate(plan, snapshot)

    assert plan["game_id"] == "native-integration-game"
    assert {4, 8}.issubset(set(replayed["brand_ids"]))
    assert 12 not in set(replayed["brand_ids"])
