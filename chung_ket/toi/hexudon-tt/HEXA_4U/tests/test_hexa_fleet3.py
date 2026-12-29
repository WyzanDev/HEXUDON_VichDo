"""FLEET3 (HEXA4_FLEET=3): growing fleets, fitting rounds in the budget, and one short run of every arm."""
from __future__ import annotations

import io
import re
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from fake_iuh_host import synthetic_config  # noqa: E402

from hexa import fleet, solver  # noqa: E402
from hexa.game import Game  # noqa: E402


def test_grow_adds_one_refueler_every_way():
    assert fleet.grow((0, 1, 0)) == [(1, 1, 0), (0, 1, 1)]
    assert fleet.grow((1, 1)) == []
    assert len(fleet.grow((0,) * 7)) == 7


def test_fit_adds_seeds_only_above_the_least_effort():
    until = time.perf_counter() + 10.0
    k, per_day, tpf = fleet._fit(4, until, 5, 8, 4.0, 6, 0.3)
    # 8 threads x ~9.3 s = ~75 CPU s; 4 fleets x 5 days x 4 CPU s/day = 80 per seed: one seed, 2 threads each
    assert k == 1 and tpf == 2 and per_day > 1.5
    k, per_day, tpf = fleet._fit(2, until, 2, 8, 1.0, 6, 0.3)
    assert k == 6 and tpf == 1 and per_day * 1 >= 1.0   # at most 6 seeds: 12 replays in 2 waves of 8
    k, per_day, tpf = fleet._fit(3, until, 4, 4, 0.0, 6, 0.3)   # no least effort: as many seeds as allowed
    assert k == 6 and tpf == 1 and per_day * 4 * 5 <= 10.0      # 18 replays in 5 waves of 4
    assert fleet._fit(50, time.perf_counter() + 0.5, 7, 2, 0.0, 1, 0.3) is None


@pytest.mark.parametrize("arm", fleet.FLEET3_ARMS)
def test_fleet3_arm_runs_on_time(monkeypatch, arm):
    monkeypatch.setenv("HEXA4_FLEET", "3")
    monkeypatch.setenv("HEXA4_FLEET3", arm)
    solver.ensure_built("hexa4u")
    g = Game.from_config(synthetic_config(days=4))
    g.players = 2
    log = io.StringIO()
    t0 = time.perf_counter()
    res = fleet.choose_types(g, 9.0, 4, 1, engine="hexa4u", log=log)
    wall = time.perf_counter() - t0
    text = log.getvalue()
    assert wall < 9.0 + 1.0, wall
    assert res.get("arm") == arm, text[-2000:]
    assert len(res["types"]) == len(g.agents) and sum(res["types"]) <= len(g.agents) // 2
    assert res["rounds"] and all(r["scores"] for r in res["rounds"])
    assert re.search(rf"^fleet pick [01]+ by \w+ \(FLEET3 {arm}", text, re.M), text[-2000:]


def test_engine_default_method_and_override(monkeypatch):
    """HEXA5 chooses types with FLEET3 by default, HEXA4 and HEXA4U with the first method; HEXA4_FLEET overrides
    the default for every engine."""
    monkeypatch.delenv("HEXA4_FLEET", raising=False)
    assert [fleet._method(solver.get_engine(e)) for e in ("hexa4", "hexa4u", "hexa5")] == ["1", "1", "3"]
    monkeypatch.setenv("HEXA4_FLEET", "1")
    assert fleet._method(solver.get_engine("hexa5")) == "1"
    monkeypatch.setenv("HEXA4_FLEET", "3")
    assert fleet._method(solver.get_engine("hexa4u")) == "3"


def test_hexa5_runs_h3_by_default(monkeypatch):
    """With no HEXA4_FLEET / HEXA4_FLEET3, engine hexa5 picks its types by FLEET3 h3, on time."""
    monkeypatch.delenv("HEXA4_FLEET", raising=False)
    monkeypatch.delenv("HEXA4_FLEET3", raising=False)
    solver.ensure_built("hexa5")
    g = Game.from_config(synthetic_config(days=4))
    g.players = 2
    log = io.StringIO()
    t0 = time.perf_counter()
    res = fleet.choose_types(g, 9.0, 4, 1, engine="hexa5", log=log)
    wall = time.perf_counter() - t0
    text = log.getvalue()
    assert wall < 9.0 + 1.0, wall
    assert res.get("arm") == "h3", text[-2000:]
    assert len(res["types"]) == len(g.agents) and sum(res["types"]) <= len(g.agents) // 2
    assert re.search(r"^fleet pick [01]+ by \w+ \(FLEET3 h3", text, re.M), text[-2000:]
