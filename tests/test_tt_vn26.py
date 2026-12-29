from hashlib import sha256
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[1]
HEXA = ROOT / "chung_ket" / "toi" / "trongtai-20261209" / "hexudon-tt" / "HEXA_4U"


def load_experiment(name):
    spec = spec_from_file_location(name, ROOT / "experiments" / "tt_vn26" / f"{name}.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def tt_modules(monkeypatch):
    prefixes = ("hexa", "hexudon_cli")

    def belongs(name):
        return any(name == prefix or name.startswith(prefix + ".") for prefix in prefixes)

    saved = {name: module for name, module in sys.modules.copy().items() if belongs(name)}
    for name in saved:
        del sys.modules[name]
    try:
        with monkeypatch.context() as imports:
            imports.syspath_prepend(str(HEXA / "src"))
            imports.syspath_prepend(str(HEXA))
            beam = load_experiment("beam")
            forecast = load_experiment("forecast")
            replay = import_module("hexa.host_solver")
        yield SimpleNamespace(beam=beam, forecast=forecast, replay=replay)
    finally:
        for name in list(sys.modules):
            if belongs(name):
                del sys.modules[name]
        sys.modules.update(saved)


def line_game(tt, cells, *, positions=(), shops=None, players=1):
    return tt.forecast.Game.from_config({
        "width": len(cells), "height": 1, "cells": cells,
        "agents": list(positions), "daySteps": [2, 2, 2], "players": players,
        "fuelLimits": 2, "busyThreshold": 2, "jammedThreshold": 4,
        "spots": [{"pos": pos, "brand": brand, "stocks": 1}
                  for pos, brand in (shops or {}).items()],
    })


def exact_replay(tt, game, day, positions, fuels, actions):
    return tt.replay.replay(game, tt.replay.board_of(game), day, {
        "positions": positions, "fuels": fuels, "kinds": [0] * len(positions),
        "statuses": {}, "actions": actions,
    })


def original(tt, game, actions, day=0):
    out = exact_replay(tt, game, day, game.agents, [2] * len(game.agents), actions)
    return {"acts": actions, "out": out, "b0": set(out["brands"]), "s0": out["servings"]}


def test_beam_combines_two_patrol_tails_that_open_tomorrow_shops(tt_modules, monkeypatch):
    tt = tt_modules
    monkeypatch.setattr(tt.beam, "monotonic", lambda: 10.0)
    game = line_game(tt, [0, 0, 0, 3, 0, 0, 0], positions=[0, 4], shops={2: 10, 6: 20})
    baseline = original(tt, game, [[-2], [-2]])

    def replay(actions):
        return exact_replay(tt, game, 0, game.agents, [2, 2], actions)

    finalists, diagnostics = tt.beam.search(
        game, 0, game.agents, [2, 2], [0, 0], {}, set(), {}, {}, {},
        {"alns": baseline}, replay, 11.0,
    )

    assert finalists["alns"] is baseline
    assert diagnostics["beam_depth"] == 2
    winner = finalists["beam_alns"]
    assert winner["acts"] == [[2], [2]]
    assert winner["out"] == replay(winner["acts"])
    assert (winner["b0"], winner["s0"]) == (baseline["b0"], baseline["s0"])
    for todays_actions, expected in (([[-2], [-2]], set()),
                                     ([[2], [-2]], {10}),
                                     ([[-2], [2]], {20}),
                                     (winner["acts"], {10, 20})):
        today = replay(todays_actions)
        tomorrow = exact_replay(tt, game, 1, today["positions"], today["fuels"], [[2], [2]])
        assert set(tomorrow["brands"]) == expected


def test_beam_rejects_replay_valid_tails_that_drop_a_brand_today(tt_modules, monkeypatch):
    tt = tt_modules
    monkeypatch.setattr(tt.beam, "monotonic", lambda: 10.0)
    game = line_game(tt, [0] * 5, positions=[2], shops={1: 10, 4: 20})
    baseline = original(tt, game, [[5]])
    tried = []

    def replay(actions):
        tried.append(actions)
        return exact_replay(tt, game, 0, game.agents, [2], actions)

    finalists, diagnostics = tt.beam.search(
        game, 0, game.agents, [2], [0], {}, {10}, {}, {}, {}, {"alns": baseline}, replay, 11.0,
    )

    assert baseline["b0"] == {10}
    assert [[2]] in tried
    east = exact_replay(tt, game, 0, game.agents, [2], [[2]])
    tomorrow = exact_replay(tt, game, 1, east["positions"], east["fuels"], [[2]])
    assert set(tomorrow["brands"]) == {20}
    assert diagnostics["beam_valid"] == 0
    assert finalists == {"alns": baseline}


@pytest.mark.parametrize(("day", "deadline"), [(0, 10.0), (2, 11.0)], ids=["expired", "final-day"])
def test_beam_skips_edits_at_deadline_or_on_the_final_day(tt_modules, monkeypatch, day, deadline):
    tt = tt_modules
    monkeypatch.setattr(tt.beam, "monotonic", lambda: 10.0)
    game = line_game(tt, [0, 0, 0], positions=[0], shops={2: 10})
    baseline = original(tt, game, [[-2]], day=day)

    finalists, diagnostics = tt.beam.search(
        game, day, game.agents, [2], [0], {}, set(), {}, {}, {}, {"alns": baseline},
        lambda _: pytest.fail("beam attempted an edit"), deadline,
    )

    assert finalists == {"alns": baseline}
    assert diagnostics["beam_replays"] == 0


def test_forecast_scales_successful_projections_and_saves_raw_counts(tt_modules, monkeypatch, tmp_path):
    tt = tt_modules
    game = line_game(tt, [1] * 10, positions=[0, 1], players=6)
    teams = [[{"pos": 2 * i, "kind": 0}, {"pos": 2 * i + 1, "kind": 1}] for i in range(5)]
    day_data = {"others": [agent for team in teams for agent in team]}
    fake_binary = tmp_path / "engine"
    fake_binary.touch()
    monkeypatch.setattr(tt.forecast, "ENGINE", SimpleNamespace(bin=fake_binary))
    monkeypatch.setattr(tt.forecast, "time", SimpleNamespace(monotonic=lambda: 10.0))
    statuses = {0: 1}
    calls = []

    def project(observed_game, day, traffic, index, agents, deadline):
        assert observed_game is game
        assert (day, traffic, agents, deadline) == (0, statuses, teams[index], 11.0)
        calls.append(index)
        if len(calls) == 1:
            return None, False
        return {0: 3, 1: 6}, len(calls) == 2

    monkeypatch.setattr(tt.forecast, "_project", project)
    game_id = "isolated/match"
    previous, today, diagnostics = tt.forecast.forecast(
        game, 0, day_data, statuses, {}, {}, tmp_path, game_id, 12.0,
    )

    assert len(calls) == len(set(calls)) == 4
    assert previous == {}
    assert today == pytest.approx({0: 14.25, 1: 28.5})
    assert diagnostics["source"] == "hexa"
    assert (diagnostics["sampled"], diagnostics["projected"], diagnostics["failed"],
            diagnostics["cut"], diagnostics["saved"]) == (4, 3, 1, 1, True)
    saved = tmp_path / "forecast-v1" / sha256(game_id.encode()).hexdigest() / "day-0.json"
    assert json.loads(saved.read_text(encoding="utf-8")) == {"0": 15.0, "1": 30.0}


def test_forecast_fits_two_day_load_to_observed_status_and_keeps_recent_share(tt_modules):
    tt = tt_modules
    game = line_game(tt, [1, 1, 1, 1], players=2)

    recent = tt.forecast._fit_previous(
        game, 2, {0: 0, 1: 1, 2: 2, 3: 2}, {0: 1, 1: 1, 2: 2, 3: 8}, {1: 1, 2: 1},
        {0: 6, 1: 1}, {0: 2},
    )

    assert recent == pytest.approx({0: 2.24999925, 1: 2.0, 2: 2.5})
    assert 1 + recent[0] / 0.75 < game.players * game.busy


@pytest.mark.parametrize("invalid_agent", [None, {"pos": 1, "kind": True}, {"pos": 2, "kind": 0}])
def test_forecast_invalid_opponent_observations_use_original_scenario(
    tt_modules, monkeypatch, tmp_path, invalid_agent,
):
    tt = tt_modules
    game = line_game(tt, [1, 1, 3], positions=[0], players=2)
    monkeypatch.setattr(tt.forecast, "time", SimpleNamespace(monotonic=lambda: 10.0))
    monkeypatch.setattr(tt.forecast, "_project", lambda *_: pytest.fail("invalid opponent was projected"))
    day_data = {"others": [invalid_agent] if invalid_agent is not None else []}
    statuses, prev1, prev2 = {0: 1}, {0: 1}, {}

    previous, today, diagnostics = tt.forecast.forecast(
        game, 1, day_data, statuses, prev1, prev2, tmp_path, "bad-observations", 12.0,
    )

    assert [previous, today] == tt.forecast.others_scenario(game, 1, statuses, prev1, prev2, 2, 1001)
    assert (diagnostics["source"], diagnostics["reason"]) == ("original", "opponent_observations")
    assert not list(tmp_path.iterdir())


def test_m13_g1_strips_only_solver_display_names(monkeypatch):
    def require(test, reason):
        assert test, reason

    monkeypatch.setitem(sys.modules, "bench", SimpleNamespace(require=require))
    adapter = load_experiment("compatible")
    paths = sorted((ROOT / "chung_ket/maps/vn-2026").glob("*.json"))
    assert len(paths) == 15
    for path in paths:
        cfg = json.loads(path.read_bytes())
        converted = adapter.normalize(path.stem, cfg)
        if path.stem != "M13-G1":
            assert converted is cfg
            continue
        assert len(cfg["spots"]) == len(converted["spots"]) == 32
        restored = [{**s, "name": original["name"]}
                    for original, s in zip(cfg["spots"], converted["spots"], strict=True)]
        assert all(set(s) == {"pos", "brand", "stocks"} for s in converted["spots"])
        assert {**converted, "spots": restored} == cfg == json.loads(path.read_bytes())


@pytest.fixture
def bounds(monkeypatch):
    def bundled(key):
        return key.split(".")[0] in {"bench", "roles", "core", "hexa", "hexudon_cli"}

    saved = {k: v for k, v in sys.modules.copy().items() if bundled(k)}
    for key in saved:
        del sys.modules[key]
    try:
        monkeypatch.syspath_prepend(str(ROOT / "experiments" / "tt_vn26"))
        yield load_experiment("bounds")
    finally:
        for key in list(sys.modules):
            if bundled(key):
                del sys.modules[key]
        sys.modules.update(saved)


def test_coverage_bound_matches_brute_force_on_small_directed_maps(bounds):
    from itertools import permutations
    from random import Random

    rng = Random(20261214)
    for _ in range(100):
        # Some brands have a choice of shop. Two patrols can start together.
        locations = range(7)
        shops = ((2, 3), (4,), (5,), (6,))
        starts = tuple(rng.randrange(2) for _ in range(rng.randint(1, 3)))
        steps = rng.randint(1, 12)
        dist = {i: {j: rng.randint(1, 11) if i != j else 0 for j in locations} for i in locations}
        for mid in locations:
            for i in locations:
                for j in locations:
                    dist[i][j] = min(dist[i][j], dist[i][mid] + dist[mid][j])
        reachable = {frozenset()}
        for start in starts:
            options = set()
            for order in permutations(range(2, 7)):
                at, used = start, 0
                visited = set()
                for shop in order:
                    used += dist[at][shop]
                    if used > steps:
                        break
                    visited.add(next(i for i, group in enumerate(shops) if shop in group))
                    at = shop
                options.add(frozenset(visited))
            reachable = {a | b for a in reachable for b in options}
        optimum = max(map(len, reachable))
        routes, _ = bounds.cover(starts, shops, dist, steps, 1, 1_000, max_skips=4)
        mask = 0
        for _, subset in routes:
            mask |= subset
        assert mask.bit_count() == optimum
        bounds.witness(shops, dist, routes, steps, len(shops) - optimum)
