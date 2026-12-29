"""JP rules: the referee against the official Q6 example, and the patched hexthi copy against the referee.

Run: .venv/bin/python -m pytest -q experiments/jp-rules-20261218/test_jp_rules.py
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
HEXTHI = ROOT / "versions/hexthi-jp-20261218/hexa_repo"
sys.path[:0] = [str(HERE), str(HEXTHI), str(HEXTHI / "src")]

import jp_rules as jp  # noqa: E402
from hexa.game import STATUS_NAMES, Game  # noqa: E402
from hexudon_cli.core.day import Board as DBoard, DayState, ReplayError, Spot, simulate_day  # noqa: E402

MAPS = sorted((ROOT / "chung_ket/maps/vn-2026").glob("*.json")) + sorted((ROOT / "benchmarks/takamatsu-2026/inputs").glob("*.json"))


def test_q6_official_example():
    q = jp.q6_example()
    r = jp.simulate_day(q["board"], q["positions"], q["fuels"], q["kinds"], q["status"], q["actions"], q["steps"],
                        count_all=True)
    e = q["expect"]
    assert r.positions == e["positions"]
    assert r.fuels[:7] == e["fuels"]
    assert [len(c) for c in r.collected[:7]] == e["servings_per_agent"]
    assert r.stays == e["stays"]


def test_q6_rejected_variants():
    q = jp.q6_example()
    acts = [list(a) for a in q["actions"]]
    acts[0] = [2, 2, 2]                       # A arrives early and leaves a step unfilled
    with pytest.raises(jp.InvalidPlan):
        jp.simulate_day(q["board"], q["positions"], q["fuels"], q["kinds"], q["status"], acts, q["steps"])
    acts = [list(a) for a in q["actions"]]
    acts[3] = [-3, 2, 2]                      # D runs out of fuel on the second road move
    with pytest.raises(jp.InvalidPlan):
        jp.simulate_day(q["board"], q["positions"], q["fuels"], q["kinds"], q["status"], acts, q["steps"])


def _random_day(board: jp.Board, rng, positions, kinds, status, steps):
    plans = []
    for p0 in positions:
        pos, t, row = p0, 0, []
        while t < steps:
            if rng.random() < 0.25:
                w = min(steps - t, rng.randint(1, 4))
                row.append(-w); t += w; continue
            dirs = [d for d in range(6) if board.neighbor(pos, d) >= 0 and board.cells[board.neighbor(pos, d)] != 3]
            dur = board.move_cost(pos, status)[0]
            if not dirs or t + dur > steps:
                row.append(-(steps - t)); t = steps; continue
            d = rng.choice(dirs)
            row.append(d); pos = board.neighbor(pos, d); t += dur
        plans.append(row)
    return plans


@pytest.mark.parametrize("path", MAPS, ids=lambda p: p.stem)
def test_hexthi_copy_matches_referee(path):
    cfg = json.loads(path.read_text())
    board = jp.Board.from_config(cfg)
    game = Game.from_config(cfg)
    dboard = DBoard(game.height, game.width, tuple(game.cells),
                    tuple(Spot(s["brand"], s["pos"], s["stocks"]) for s in game.spots), game.fuel_limit,
                    tuple(game.day_steps))
    rng = random.Random(path.stem)
    agents = [a if isinstance(a, int) else a["pos"] for a in cfg["agents"]]
    n = len(agents)
    agree = rejected = 0
    for trial in range(40):
        kinds = [1 if rng.random() < 0.3 else 0 for _ in range(n)]
        low = rng.random() < 0.6
        fuels = [rng.randint(0, 6) if low and k == 0 else board.fuel_limit for k in kinds]
        status = {c: rng.choice((0, 0, 1, 2)) for c in board.roads}
        steps = rng.choice(cfg["daySteps"])
        acts = _random_day(board, rng, agents, kinds, status, steps)
        try:
            ref = jp.simulate_day(board, agents, fuels, kinds, status, acts, steps)
        except jp.InvalidPlan:
            ref = None
        state = DayState(0, steps, tuple(agents), tuple(f if k == 0 else 0 for f, k in zip(fuels, kinds)),
                         tuple(kinds), {c: STATUS_NAMES[s] for c, s in status.items()})
        try:
            out = simulate_day(dboard, state, acts)
        except ReplayError:
            out = None
        assert (ref is None) == (out is None), (trial, ref, out)
        if ref is None:
            rejected += 1
            continue
        agree += 1
        assert list(out["positions"]) == ref.positions
        assert [f if k == 0 else 0 for f, k in zip(out["fuels"], kinds)] == ref.fuels
        assert set(out["brands"]) == ref.brands and out["servings"] == ref.servings
        assert out["road_stay"] == ref.stays
        assert game.server_stays(agents, acts, status, steps) == ref.stays
    assert agree >= 5 and rejected >= 1, (agree, rejected)


def test_collect_runs_leaves_stale_runs(tmp_path):
    """A killed game leaves runs/arena-*; the next game must collect only its own run folders."""
    import arena
    runs = tmp_path / "runs"
    (runs / "arena-old" / "run-001").mkdir(parents=True)
    before = arena.run_dirs(runs)
    (runs / "arena-new" / "run-001").mkdir(parents=True)
    dest = tmp_path / "out" / "client_runs"
    moved = arena.collect_runs(runs, before, dest)
    assert [g.name for g in moved] == ["arena-new"]
    assert (dest / "arena-new" / "run-001").is_dir()
    assert (runs / "arena-old").is_dir() and not (dest / "arena-old").exists()
    assert arena.collect_runs(tmp_path / "missing", set(), dest) == []
