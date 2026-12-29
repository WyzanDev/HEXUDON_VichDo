from copy import deepcopy
from time import monotonic

import pytest

from experiments.tt_vn26b import fullbeam
from test_tt_vn26 import tt_modules  # noqa: F401


def board(tt, cells, positions, steps, spots, capacity=80):
    return tt.forecast.Game.from_config({
        "width": len(cells), "height": 1, "cells": cells, "agents": positions,
        "daySteps": steps, "players": 1, "fuelLimits": capacity,
        "busyThreshold": 2, "jammedThreshold": 4,
        "spots": [{"pos": position, "brand": brand, "stocks": stock}
                  for position, brand, stock in spots],
    })


def proposals_and_replay(tt, game, routes, *, positions=None, fuels=None, kinds=None, statuses=None):
    positions = game.agents if positions is None else positions
    fuels = [game.fuel_limit] * len(positions) if fuels is None else fuels
    kinds = [0] * len(positions) if kinds is None else kinds
    statuses = {} if statuses is None else statuses

    def replay(actions):
        try:
            return tt.replay.replay(game, tt.replay.board_of(game), 0, {
                "positions": positions, "fuels": fuels, "kinds": kinds,
                "statuses": statuses, "actions": actions,
            })
        except tt.replay.ReplayError:
            return None

    originals = {}
    for name, actions in routes.items():
        out = replay(actions)
        originals[name] = dict(acts=actions, out=out, b0=set(out["brands"]), s0=out["servings"])
    return originals, replay


def test_full_horizon_combines_two_patrol_tails_and_keeps_both_proposals(tt_modules):
    tt = tt_modules
    game = board(tt, [0] * 21 + [3] + [0] * 21, [0, 22], [2, 22], [(12, 10, 1), (34, 20, 1)])
    originals, replay = proposals_and_replay(tt, game, {
        "alns": [[-2], [-2]], "hexa": [[-1, -1], [-2]],
    })
    saved = deepcopy(originals)

    finalists, info = fullbeam.search(
        game, 0, game.agents, [80, 80], [0, 0], {}, set(), {}, {}, {},
        originals, replay, monotonic() + 0.75,
    )

    assert all(finalists[key] is proposal for key, proposal in originals.items())
    assert originals == saved
    assert set(finalists) - set(originals) == {"beam_alns"}
    winner = finalists["beam_alns"]
    assert winner["acts"] == [[2], [2]]
    assert winner["out"] == replay(winner["acts"])
    assert info["beam_depth"] == info["beam_edits"] == 2
    assert info["beam_horizon"] == 22
    assert info["beam_next_brands"] == 2
    for name in originals:
        assert info["beam_originals"][name][:2] == (0, 0)
    out = winner["out"]
    projected = tt.replay.replay(game, tt.replay.board_of(game), 1, {
        "positions": out["positions"], "fuels": out["fuels"], "kinds": [0, 0],
        "statuses": {}, "actions": [[2] * 11, [2] * 11],
    })
    assert projected["brands"] == [10, 20]


def test_fullbeam_uses_tails_longer_than_thirteen_when_waiting(tt_modules):
    tt = tt_modules
    game = board(tt, [0] * 22, [0], [22, 22], [(18, 10, 1)])
    originals, replay = proposals_and_replay(tt, game, {"hexa": [[-22]]})

    finalists, info = fullbeam.search(
        game, 0, game.agents, [80], [0], {}, set(), {}, {}, {},
        originals, replay, monotonic() + 0.75,
    )

    assert info["beam_winner_cut"] > 13
    assert info["beam_next_brands"] == 1
    assert finalists["beam_hexa"]["out"]["positions"][0] >= 7


def test_fullbeam_protects_current_coverage_even_with_new_brand_tomorrow(tt_modules):
    tt = tt_modules
    game = board(tt, [0] * 5, [2], [2, 2], [(1, 10, 1), (4, 20, 1)])
    originals, replay = proposals_and_replay(tt, game, {"alns": [[5]], "hexa": [[-2]]})
    tried = []

    def check(actions):
        tried.append(actions)
        return replay(actions)

    finalists, info = fullbeam.search(
        game, 0, game.agents, [80], [0], {}, {10}, {}, {}, {},
        originals, check, monotonic() + 0.75,
    )

    assert [[2]] in tried
    assert info["beam_today_guard"] == (1, 1)
    assert finalists == originals
    assert info["beam_valid"] == 0


def test_fullbeam_guards_the_independent_maxima_of_current_tc1_and_tc2(tt_modules):
    tt = tt_modules
    game = board(tt, [0] * 7, [3], [4, 8], [(2, 10, 1), (4, 20, 1), (5, 30, 1)])
    originals, replay = proposals_and_replay(tt, game, {"alns": [[5, -2]], "hexa": [[2, 2]]})

    finalists, info = fullbeam.search(
        game, 0, game.agents, [80], [0], {}, {20, 30}, {}, {}, {},
        originals, replay, monotonic() + 0.75,
    )

    assert info["beam_today_guard"] == (3, 2)
    assert info["beam_valid"] == 0
    assert info["beam_coverage_rejected"] > 0
    assert finalists == originals


def test_fullbeam_recomputes_traffic_for_identical_dawn_positions(tt_modules):
    tt = tt_modules
    game = board(tt, [0, 1, 0], [0], [6, 3], [(0, 10, 1)])
    originals, replay = proposals_and_replay(tt, game, {
        "alns": [[2, -2, 2, -1]], "hexa": [[2, 2, -3]],
    })

    _, info = fullbeam.search(
        game, 0, game.agents, [80], [0], {}, set(), {}, {}, {},
        originals, replay, monotonic() + 0.75,
    )

    assert originals["alns"]["out"]["positions"] == originals["hexa"]["out"]["positions"] == [2]
    assert originals["alns"]["out"]["fuels"] == originals["hexa"]["out"]["fuels"]
    assert info["beam_originals"]["alns"][:2] == (1, 1)
    assert info["beam_originals"]["hexa"][:2] == (1, 2)


@pytest.mark.parametrize("tankers,load,expected", [
    ((), {}, (0, 0)),
    ((2,), {}, (1, 3)),
    ((2,), {1: 3}, (1, 1)),
])
def test_rollout_respects_fuel_replenishment_traffic_and_shared_stock(tt_modules, tankers, load, expected):
    tt = tt_modules
    game = board(tt, [0, 1, 0, 0], [0, 0, 1], [10, 6], [(2, 10, 1), (3, 10, 2)], capacity=3)
    _, reverse = fullbeam._graph(game)
    ticks = fullbeam._ticks(game.cells, {})
    road_bits = [0, 2, 0, 0]
    shops = [(2, 1, 1), (3, 1, 2)]
    states = [1, 1, 3]
    changed = {1 << cell: extra for cell, extra in load.items()}
    result = fullbeam._rollout(
        game.agents, states, (0, 1), tankers, shops, {2: 0, 3: 1},
        lambda target: fullbeam._paths(target, reverse, ticks, [1, 2, 1, 1], road_bits, 17),
        changed, sum(changed), game.fuel_limit, 6, 17, 0, False,
    )

    assert (result[0].bit_count(), result[1]) == expected


@pytest.mark.parametrize("day,expired", [(0, True), (1, False)])
def test_fullbeam_skips_when_time_has_expired_or_the_match_ends(tt_modules, day, expired):
    tt = tt_modules
    game = board(tt, [0, 0], [0], [2, 2], [(1, 10, 1)])
    originals, _ = proposals_and_replay(tt, game, {"alns": [[-2]], "hexa": [[2]]})
    finalists, info = fullbeam.search(
        game, day, game.agents, [80], [0], {}, set(), {}, {}, {}, originals,
        lambda _: pytest.fail("unexpected replay"), monotonic() + (0 if expired else 0.75),
    )

    assert finalists == originals
    assert info["beam_replays"] == 0
