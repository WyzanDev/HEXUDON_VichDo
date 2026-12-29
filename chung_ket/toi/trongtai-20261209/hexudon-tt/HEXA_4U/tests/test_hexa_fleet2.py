"""FLEET2 (HEXA4_FLEET=2): candidates, round selections, the pick rule and one short whole run."""
from __future__ import annotations

import io
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from fake_iuh_host import synthetic_config  # noqa: E402

from hexa import fleet, solver  # noqa: E402
from hexa.game import Game  # noqa: E402


def test_candidates_every_fleet_up_to_half_refuelers():
    assert len(fleet.candidates(7)) == 1 + 7 + 21 + 35
    assert len(fleet.candidates(8)) == 1 + 8 + 28 + 56 + 70
    assert fleet.candidates(3) == [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)]
    assert fleet.candidates(1) == [(0,)]
    exact = fleet.candidates(5, exact=2)
    assert len(exact) == 10 and all(sum(t) == 2 for t in exact)


def test_round2_pick_keeps_fleets_around_the_leading_count():
    ranked = [(1, 1, 0, 0), (1, 0, 1, 0), (0, 1, 1, 0), (1, 1, 1, 0), (1, 0, 0, 0), (0, 0, 1, 1), (0, 1, 0, 0),
              (0, 0, 1, 0), (0, 0, 0, 1), (0, 0, 0, 0)]
    got = fleet.round2_pick(ranked, k=12)
    # 3 of the leader's count (2), 3 with one fewer (1), 2 with one more (3: only one), then the rest by rank
    assert got[:3] == [(1, 1, 0, 0), (1, 0, 1, 0), (0, 1, 1, 0)]
    assert got[3:6] == [(1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0)]
    assert got[6] == (1, 1, 1, 0)
    assert sorted(got) == sorted(ranked)
    assert fleet.round2_pick(ranked, k=4) == [(1, 1, 0, 0), (1, 0, 1, 0), (0, 1, 1, 0), (1, 0, 0, 0)]


def test_finalists_hold_the_best_fleet_with_fewer_refuelers():
    ranked = [(1, 1, 0), (1, 0, 1), (0, 1, 1), (1, 1, 1), (0, 1, 0), (0, 0, 0)]
    assert fleet.finalists(ranked, k=4) == [(1, 1, 0), (1, 0, 1), (0, 1, 1), (0, 1, 0)]
    # the fewer-refueler fleet is already among the leaders: the next best fills the last place
    ranked = [(1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 0), (1, 0, 1)]
    assert fleet.finalists(ranked, k=4) == [(1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 0)]


def test_decide_prefers_fewer_refuelers_within_delta():
    means = {(1, 1, 0): (10.0, 100.0, 200.0), (1, 0, 0): (10.0, 99.0, 210.0), (0, 0, 0): (10.0, 90.0, 300.0)}
    assert fleet.decide(means, 0.0) == (1, 1, 0)
    assert fleet.decide(means, 0.01) == (1, 0, 0)       # 99 >= 0.99 * 100; then 90 < 0.99 * 99
    assert fleet.decide(means, 0.15) == (0, 0, 0)       # step by step down to no refueler
    # every fleet takes all brands: fewer refuelers that serve far less (they run dry) are not preferred
    tied = {(1, 0, 0): (8.0, 72.0, 882.0), (0, 0, 0): (8.0, 72.0, 333.0)}
    assert fleet.decide(tied, 0.0) == (1, 0, 0) and fleet.decide(tied, 0.05) == (1, 0, 0)
    assert fleet.decide({(1, 0, 0): (8.0, 72.0, 300.0), (0, 0, 0): (8.0, 72.0, 300.0)}, 0.0) == (0, 0, 0)
    # a lower mean TC1 is never traded
    assert fleet.decide({(1, 1, 0): (10.0, 100.0, 200.0), (1, 0, 0): (9.5, 100.0, 210.0)}, 0.15) == (1, 1, 0)


def test_fleet2_whole_run_on_time(monkeypatch):
    monkeypatch.setenv("HEXA4_FLEET", "2")
    solver.ensure_built("hexa4u")
    g = Game.from_config(synthetic_config(days=3))
    g.players = 2
    log = io.StringIO()
    t0 = time.perf_counter()
    res = fleet.choose_types(g, 8.0, 4, 1, engine="hexa4u", log=log)
    wall = time.perf_counter() - t0
    text = log.getvalue()
    assert wall < 8.0 + 1.0, wall
    assert res["stage"] in ("sieve", "r2", "r3"), text[-2000:]
    assert len(res["types"]) == len(g.agents) and sum(res["types"]) <= len(g.agents) // 2
    assert res["rounds"] and all(r["scores"] for r in res["rounds"])
    assert re.search(r"^fleet pick [01]+ by (sieve|r2|r3) \(FLEET2", text, re.M)
    # too little time for FLEET2: the first method answers
    res = fleet.choose_types(g, 1.0, 2, 1, engine="hexa4u", log=None)
    assert res["stage"] == "core" and len(res["types"]) == len(g.agents)
