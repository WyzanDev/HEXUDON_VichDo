"""Checks for H1 step 0 that need no solver CPU (the smoke test of a HEXA4U rollout runs only with H1_SMOKE=1).

    .venv/bin/python -m pytest -q experiments/khoang-cach-brainiac-20261218/test_oracle.py
"""
from __future__ import annotations

import json
import os
import random
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
JP = ROOT / "experiments/jp-rules-20261218"
VN = ROOT / "chung_ket/maps/vn-2026"
H1 = ROOT / "versions/hexthi-jp-20261218-h1"
sys.path.insert(0, str(HERE))

import oracle  # noqa: E402  (puts jp_rules and the H1 copy's hexa on the path)

sys.path.insert(0, str(JP))
import arena  # noqa: E402
import jp_rules as jp  # noqa: E402

CASES = [("jp-r1-2", JP / "maps/jp-r1-2.json", JP / "ghosts/jp-r1-2.json"),
         ("M20-G1", VN / "M20-G1.json", JP / "ghosts/check/M20-G1.json")]


def _random_day(board: jp.Board, rng, positions, kinds, status, steps):
    """Same walk as experiments/jp-rules-20261218/test_jp_rules.py."""
    plans = []
    for p0 in positions:
        pos, t, row = p0, 0, []
        while t < steps:
            if rng.random() < 0.25:
                w = min(steps - t, rng.randint(1, 4))
                row.append(-w)
                t += w
                continue
            dirs = [d for d in range(6) if board.neighbor(pos, d) >= 0 and board.cells[board.neighbor(pos, d)] != 3]
            dur = board.move_cost(pos, status)[0]
            if not dirs or t + dur > steps:
                row.append(-(steps - t))
                t = steps
                continue
            d = rng.choice(dirs)
            row.append(d)
            pos = board.neighbor(pos, d)
            t += dur
        plans.append(row)
    return plans


@pytest.mark.parametrize("name,mp,gp", CASES, ids=[c[0] for c in CASES])
def test_day_chain_matches_arena(name, mp, gp):
    """The oracle's rebuilt days equal what the arena itself resolves (dawn cells, fuel, statuses, our stays)."""
    cfg = {k: v for k, v in json.loads(mp.read_text()).items() if not k.startswith("_")}
    ghost = json.loads(gp.read_text())
    ar = arena.Arena(cfg, "ghost", ghost, 2.0, 5.0, float(cfg.get("agent_selection_time_limit") or 60.0))
    ar.add_team(arena.TEAM)
    t = ar.teams[arena.TEAM]
    t["types"] = [1] + [0] * (ar.n - 1)
    ar.status, ar.day, ar.day_end = "in_progress", 0, 0.0
    rng = random.Random(name)
    seen = []
    for d in range(len(ar.cfg["daySteps"])):
        steps = ar.game.day_steps[d]
        seen.append({"pos": list(t["pos"]), "fuel": list(t["fuel"]), "status": dict(ar.statuses)})
        ar.plans.setdefault(arena.TEAM, {})[d] = _random_day(ar.jboard, rng, t["pos"], t["types"], ar.statuses, steps)
        ar.resolve_day()
    assert any(x["valid_plan"] for x in ar.days_out) and any(ar.our_stays)
    chain = oracle.day_chain(list(ar.game.agents), ar.jboard, cfg, ghost, {"types": t["types"], "days": ar.days_out})
    assert len(chain) == len(seen)
    for d, (s, c) in enumerate(zip(seen, chain)):
        assert c["pos"] == s["pos"], d
        assert [f for f, k in zip(c["fuel"], t["types"]) if k == 0] == \
               [f for f, k in zip(s["fuel"], t["types"]) if k == 0], d
        assert all(int(c["status"].get(x, 0)) == int(s["status"].get(x, 0))
                   for x in set(c["status"]) | set(s["status"])), d
        assert c["stays"] == ar.our_stays[d], d
    assert sum(len(c["brands"]) for c in chain) == t["daily"]
    assert sum(c["servings"] for c in chain) == t["servings"]


def test_cross_fitting_and_ties():
    vals = {"A": [[10, 20, 30], [10, 21, 30]], "B": [[10, 22, 25], [10, 19, 40]], "C": [[9, 30, 50], [9, 30, 50]]}
    g = oracle.cross_gain(vals, vals, "A")
    assert (g["choice_seed0"], g["choice_seed1"]) == ("B", "A")
    assert g["gain_seed1"] == [0, -2, 10] and g["gain_seed0"] == [0, 0, 0]
    assert g["cross"] == [0, -1, 5] and not g["agree"]
    n = oracle.naive_gain(vals, "A")
    assert n["naive_best"] == "B" and n["naive"] == [0, 0, 2.5]
    same = {"A": [[1, 2, 3], [1, 2, 3]], "B": [[1, 2, 3], [1, 2, 3]]}
    assert oracle.cross_gain(same, same, "B")["agree"]          # a tie goes to the judge's pick


def test_check_dawn_flags_each_field():
    ch = {"pos": [1, 2], "kinds": [1, 0], "fuel": [0, 50], "status": {5: 1, 6: 0}, "history": {3}}
    ok = {"positions": [1, 2], "kinds": [1, 0], "fuels": [99, 50], "statuses": {"5": 1}, "history": [3]}
    assert oracle.check_dawn(ch, ok) == []
    bad = dict(ok, positions=[2, 1], fuels=[0, 49], statuses={"5": 2}, history=[])
    assert oracle.check_dawn(ch, bad) == ["positions", "fuels", "statuses", "history"]


def test_dump_is_json_safe(tmp_path):
    sys.path.insert(0, str(H1 / "solver"))
    import duo2_host
    assert duo2_host.h1_dump.__module__ == "duo2_host" and str(H1) in duo2_host.__file__
    payload = {"a": {1, 3, 2}, 5: {"x": (1, 2)}, "s": frozenset({(2, 1), (1, 2)}), "n": None, "f": 1.5,
               "o": object()}
    f = tmp_path / "h1_cands" / "day-01.json"
    duo2_host.h1_dump(f, payload)
    back = json.loads(f.read_text())
    assert back["a"] == [1, 2, 3] and back["5"] == {"x": [1, 2]} and back["s"] == [[1, 2], [2, 1]]
    assert back["n"] is None and back["f"] == 1.5 and isinstance(back["o"], str)
    assert not f.with_suffix(".tmp").exists()


@pytest.mark.skipif(os.environ.get("H1_SMOKE") != "1", reason="runs HEXA4U; set H1_SMOKE=1")
def test_rollout_smoke(tmp_path):
    """One short HEXA4U plan through the judge's own call, replayed by jp_rules."""
    from hexa.game import Game
    mp = VN / "M20-G1.json"
    cfg = {k: v for k, v in json.loads(mp.read_text()).items() if not k.startswith("_")}
    game, board = Game.from_config(cfg), jp.Board.from_config(cfg)
    game.players = int(cfg["players"])
    kinds = [1] + [0] * (len(game.agents) - 1)
    st = {c: 0 for c in board.roads}
    with open(tmp_path / "core.log", "w") as lf:
        r, err, secs = oracle.rollout(game, board, 1, kinds, list(game.agents), [board.fuel_limit] * len(kinds), st,
                                      {}, {}, set(), 1.0, 1, 11, lf)
    assert err == "" and len(r.brands) > 0, (err, secs)
