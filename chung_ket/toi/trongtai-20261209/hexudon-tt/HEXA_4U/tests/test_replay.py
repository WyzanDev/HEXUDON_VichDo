"""Acceptance tests for the standalone, package-only replay validator."""
from __future__ import annotations

from copy import deepcopy

import pytest

from hexudon_cli.contracts import digest
from hexudon_cli.errors import CliError
from hexudon_cli.replay import normalize, validate


GAME_ID = "demo-local-game"
SERVICE = "http://127.0.0.1:8765"


def make_snapshot(
    *,
    day: int = 0,
    agents: list[dict] | None = None,
    spot_pos: int = 27,
    stock: int = 1,
    road_pos: int | None = None,
) -> dict:
    cells = [0] * 64
    if road_pos is not None:
        cells[road_pos] = 1
    spots = [{"brand": 0, "pos": spot_pos, "stocks": stock}]
    team = agents if agents is not None else [
        {"pos": 0, "fuel": 10, "type": 0},
        {"pos": 9, "fuel": 10, "type": 0},
        {"pos": 18, "fuel": 10, "type": 0},
    ]
    return {
        "schema_version": "hexudon.snapshot/v1",
        "target": {
            "profile": "demo-local",
            "service": SERVICE,
            "mode": "practice",
            "game_id": GAME_ID,
        },
        "captured_at": 1794000000,
        "complete_for_submit": True,
        "consistency": "verified_local_checks",
        "responses": {
            "config": {
                "ok": True,
                "status": 200,
                "data": {
                    "game_id": GAME_ID,
                    "map": {"height": 8, "width": 8, "cells": cells},
                    "spots": spots,
                    "fuelLimit": 10,
                    "daySteps": [4, 4],
                },
            },
            "board": {
                "ok": True,
                "status": 200,
                "data": {
                    "game_id": GAME_ID,
                    "height": 8,
                    "width": 8,
                    "cells": cells,
                    "spots": spots,
                },
            },
            "day": {
                "ok": True,
                "status": 200,
                "data": {
                    "game_id": GAME_ID,
                    "day": day,
                    "steps": 4,
                    "agents": team,
                },
            },
            "state": {
                "ok": True,
                "status": 200,
                "data": {"game_id": GAME_ID, "countdown_seconds": 120},
            },
        },
    }


def wait_plan(*, game_id: str = GAME_ID, day: int = 0) -> dict:
    return {"game_id": game_id, "day": day, "actions": [[-4], [-4], [-4]]}


def btc_practice_board_suffix_snapshot(suffix: str = "54") -> dict:
    snapshot = make_snapshot()
    snapshot["target"]["adapter"] = "btc"
    snapshot["responses"]["board"]["data"]["is_practice"] = True
    snapshot["responses"]["board"]["data"]["game_id"] = f"{GAME_ID}:{suffix}"
    return snapshot


def test_replays_own_day_agents_when_state_contains_many_teams() -> None:
    snapshot = make_snapshot()
    snapshot["responses"]["state"]["data"]["teams"] = [
        {"team_id": "another-team", "agents": [{"pos": 63, "fuel": 0, "type": 0}]},
        {"team_id": "unselected-team", "agents": [{"pos": 62, "fuel": 0, "type": 1}]},
    ]

    result = validate(wait_plan(), snapshot)

    assert result["agent_count"] == 3
    assert result["final_positions"] == [0, 9, 18]


@pytest.mark.parametrize(
    ("plan", "field"),
    [
        (wait_plan(game_id="some-other-game"), "game_id"),
        (wait_plan(day=1), "day"),
    ],
)
def test_rejects_plan_for_another_game_or_day(plan: dict, field: str) -> None:
    with pytest.raises(CliError) as raised:
        validate(plan, make_snapshot())

    assert raised.value.code == "VALIDATION_FAILED"
    assert field in raised.value.message.lower()


def test_zero_fuel_is_preserved_for_wait_and_cannot_start_a_move() -> None:
    agents = [
        {"pos": 0, "fuel": 0, "type": 0},
        {"pos": 9, "fuel": 10, "type": 0},
        {"pos": 18, "fuel": 10, "type": 0},
    ]
    snapshot = make_snapshot(agents=agents)

    waited = validate(wait_plan(), snapshot)
    assert waited["final_fuel"][0] == 0

    plan = {"game_id": GAME_ID, "day": 0, "actions": [[2, -2], [-4], [-4]]}
    with pytest.raises(CliError, match="Insufficient fuel"):
        validate(plan, snapshot)


def test_coincident_arrivals_consume_one_shared_stock() -> None:
    agents = [
        {"pos": 18, "fuel": 10, "type": 0},
        {"pos": 27, "fuel": 10, "type": 0},
        {"pos": 10, "fuel": 10, "type": 0},
    ]
    plan = {
        "game_id": GAME_ID,
        "day": 0,
        "actions": [[2, -2], [1, -2], [-4]],
    }

    result = validate(plan, make_snapshot(agents=agents, spot_pos=19, stock=1))

    assert result["final_positions"][:2] == [19, 19]
    assert result["servings"] == 1
    assert result["brands"] == 1


def test_colocated_refueler_restores_zero_fuel_patrol_before_it_moves() -> None:
    agents = [
        {"pos": 10, "fuel": 0, "type": 0},
        {"pos": 10, "fuel": 10, "type": 1},
        {"pos": 20, "fuel": 10, "type": 0},
    ]
    plan = {
        "game_id": GAME_ID,
        "day": 0,
        "actions": [[-1, 2, -1], [-4], [-4]],
    }

    result = validate(plan, make_snapshot(agents=agents))

    assert result["final_positions"][0] == 11
    # The patrol is refilled at the arrival boundary, then pays for the move
    # when it completes.
    assert result["final_fuel"][0] == 9


def test_day_after_zero_requires_road_traffic_for_every_road_cell() -> None:
    snapshot = make_snapshot(day=1, road_pos=18)

    with pytest.raises(CliError, match="road conditions are incomplete"):
        validate(wait_plan(day=1), snapshot)


def test_countdown_changes_do_not_change_replay_fingerprint() -> None:
    first = make_snapshot()
    second = deepcopy(first)
    second["responses"]["state"]["data"]["countdown_seconds"] = 1

    assert normalize(first)["replay_state_sha256"] == normalize(second)["replay_state_sha256"]


def test_prepared_plan_rejects_service_mismatch() -> None:
    payload = wait_plan()
    prepared = {
        "kind": "plan",
        "schema_version": "hexudon.plan/v1",
        "target": {
            "service": "http://127.0.0.1:8766",
            "game_id": GAME_ID,
            "mode": "practice",
        },
        "payload": payload,
        "payload_sha256": digest(payload),
        "snapshot_sha256": "0" * 64,
        "prepared_at": "2026-11-07T00:00:00+00:00",
        "validation": {},
    }

    with pytest.raises(CliError, match="Plan target does not match snapshot target"):
        validate(prepared, make_snapshot())


def test_btc_practice_board_team_suffix_matches_explicit_target() -> None:
    snapshot = btc_practice_board_suffix_snapshot("54")

    result = validate(wait_plan(), snapshot)

    assert result["day"] == 0
    assert normalize(snapshot)["game_id"] == GAME_ID


def test_btc_practice_board_suffix_allows_same_suffix_on_other_responses() -> None:
    snapshot = btc_practice_board_suffix_snapshot("54")
    snapshot["responses"]["day"]["data"]["game_id"] = f"{GAME_ID}:54"
    snapshot["responses"]["state"]["data"]["game_id"] = f"{GAME_ID}:54"

    result = validate(wait_plan(), snapshot)

    assert result["agent_count"] == 3


@pytest.mark.parametrize("suffix", ["", "0", "054", "٥٤", "+54", "54x", "54:7"])
def test_btc_practice_board_suffix_must_be_positive_canonical_ascii_decimal(suffix: str) -> None:
    snapshot = btc_practice_board_suffix_snapshot(suffix)

    with pytest.raises(CliError, match="game_id does not match target"):
        validate(wait_plan(), snapshot)


@pytest.mark.parametrize(
    ("adapter", "mode", "practice_flag"),
    [
        ("fixture-v1", "practice", True),
        (None, "practice", True),
        ("btc", "competitive", True),
        ("btc", "live", True),
        ("btc", "practice", False),
        ("btc", "practice", None),
        ("btc", "practice", 1),
    ],
)
def test_board_team_suffix_requires_btc_practice_target_and_true_marker(
    adapter: str | None, mode: str, practice_flag
) -> None:
    snapshot = btc_practice_board_suffix_snapshot()
    snapshot["target"]["mode"] = mode
    if adapter is None:
        snapshot["target"].pop("adapter")
    else:
        snapshot["target"]["adapter"] = adapter
    if practice_flag is None:
        snapshot["responses"]["board"]["data"].pop("is_practice")
    else:
        snapshot["responses"]["board"]["data"]["is_practice"] = practice_flag

    with pytest.raises(CliError, match="game_id does not match target"):
        validate(wait_plan(), snapshot)


def test_board_team_suffix_requires_an_explicit_target_game_id() -> None:
    snapshot = btc_practice_board_suffix_snapshot()
    snapshot["game_id"] = GAME_ID
    snapshot.pop("target")

    with pytest.raises(CliError, match="explicit target game_id"):
        validate(wait_plan(), snapshot)

    all_scoped_ids = btc_practice_board_suffix_snapshot()
    all_scoped_ids.pop("target")
    all_scoped_ids["responses"]["config"]["data"]["game_id"] = f"{GAME_ID}:54"
    all_scoped_ids["responses"]["day"]["data"]["game_id"] = f"{GAME_ID}:54"
    all_scoped_ids["responses"]["state"]["data"]["game_id"] = f"{GAME_ID}:54"

    with pytest.raises(CliError, match="explicit target game_id"):
        validate(wait_plan(game_id=f"{GAME_ID}:54"), all_scoped_ids)


def test_board_team_suffix_rejects_conflicting_suffixes_or_foreign_response_ids() -> None:
    different_board_alias = btc_practice_board_suffix_snapshot()
    different_board_alias["responses"]["board"]["data"]["gameId"] = f"{GAME_ID}:55"

    with pytest.raises(CliError, match="suffix"):
        validate(wait_plan(), different_board_alias)

    foreign_response = btc_practice_board_suffix_snapshot()
    foreign_response["responses"]["day"]["data"]["game_id"] = "another-game"

    with pytest.raises(CliError, match="game_id does not match target"):
        validate(wait_plan(), foreign_response)


def test_response_suffixes_must_match_the_board_team_suffix() -> None:
    snapshot = btc_practice_board_suffix_snapshot("54")
    snapshot["responses"]["day"]["data"]["game_id"] = f"{GAME_ID}:55"

    with pytest.raises(CliError, match="game_id does not match target"):
        validate(wait_plan(), snapshot)


def test_stock_can_exceed_this_teams_agent_count() -> None:
    normalized = normalize(make_snapshot(stock=99))

    assert normalized["board"].spots[0].stocks == 99


def test_complete_config_and_day_are_enough_when_board_and_state_failed() -> None:
    snapshot = make_snapshot()
    snapshot["responses"]["board"] = {"ok": False, "error": "unavailable"}
    snapshot["responses"]["state"] = {"ok": False, "error": "unavailable"}

    normalized = normalize(snapshot)
    result = validate(wait_plan(), snapshot)

    assert normalized["normalized_state"]["agents"] == [
        {"position": 0, "fuel": 10, "type": 0},
        {"position": 9, "fuel": 10, "type": 0},
        {"position": 18, "fuel": 10, "type": 0},
    ]
    assert result["agent_count"] == 3
