"""HEXA / HEXA2 / HEXA3 / HEXA4 / HEXA4U / HEXA5 engine profiles: windows and day weights sent to the core; types."""
from __future__ import annotations

import difflib
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from fake_iuh_host import synthetic_config  # noqa: E402

from hexa import solver  # noqa: E402
from hexa.game import Game  # noqa: E402


def _header(engine: str, mode: int, day: int, days: int = 5):
    g = Game.from_config(synthetic_config(days=days))
    n = len(g.agents)
    text = solver.build_input(g, mode=mode, day=day, types=[0] * n, positions=list(g.agents),
                              fuels=[g.fuel_limit] * n, statuses={}, our_prev={}, others=[], history_brands=set(),
                              seconds=1, threads=1, seed=1, engine=engine)
    lines = text.splitlines()
    i = lines.index(" ".join(map(str, g.agents))) + 2   # positions, fuels, then the window length
    return int(lines[i]), lines[i + 1].split(), lines[i + 2].split()


def test_hexa_windows():
    assert _header("hexa", 0, 0)[0] == 3 and _header("hexa", 0, 0)[2] == ["4", "1", "1"]
    assert _header("hexa", 1, 0)[2] == ["2", "1", "1"]
    assert _header("hexa", 0, 3)[2] == ["4", "1"]
    assert _header("hexa", 0, 4)[2] == ["1"]


def test_hexa2_windows():
    w, steps, weights = _header("hexa2", 0, 0)
    assert (w, len(steps), weights) == (2, 2, ["5", "1"])
    w, steps, weights = _header("hexa2", 1, 0)
    assert (w, len(steps), weights) == (3, 3, ["1", "1", "1"])
    assert _header("hexa2", 0, 4)[:3:2] == (1, ["1"])
    assert solver.get_engine("hexa2").local.name == "hexa2"


def test_hexa3_windows():
    w, steps, weights = _header("hexa3", 0, 0)
    assert (w, len(steps), weights) == (2, 2, ["5", "1"])
    w, steps, weights = _header("hexa3", 1, 0)
    assert (w, len(steps), weights) == (3, 3, ["1", "1", "1"])
    assert _header("hexa3", 0, 4)[:3:2] == (1, ["1"])
    assert solver.get_engine("hexa3").local.name == "hexa3"


def test_hexa3_final_line():
    """HEXA3 is told whether the window ends the game and how long the day after the window is."""
    def last(engine: str, day: int) -> str:
        g = Game.from_config(synthetic_config(days=5))
        n = len(g.agents)
        text = solver.build_input(g, mode=0, day=day, types=[0] * n, positions=list(g.agents),
                                  fuels=[g.fuel_limit] * n, statuses={}, our_prev={}, others=[], history_brands=set(),
                                  seconds=1, threads=1, seed=1, engine=engine)
        return text.splitlines()[-1], g

    line, g = last("hexa3", 0)
    assert line == f"final 0 {g.day_steps[2]}"
    assert last("hexa3", 3)[0] == "final 1 0"
    assert last("hexa3", 4)[0] == "final 1 0"
    assert not last("hexa2", 0)[0].startswith("final")


def test_hexa3_stall_cache_is_exact():
    """HEXA3 caches refueler stall predictions; the cached and uncached simulations must score the same."""
    exe = solver.ensure_built("hexa3")
    g = Game.from_config(synthetic_config(days=3))
    n = len(g.agents)
    types = [1 if i == n - 1 else 0 for i in range(n)]
    text = solver.build_input(g, mode=0, day=0, types=types, positions=list(g.agents),
                              fuels=[max(1, g.fuel_limit // 4)] * n, statuses={}, our_prev={}, others=[],
                              history_brands=set(), seconds=1, threads=4, seed=3, engine="hexa3")
    p = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, HEXA3_SELFTEST="1"))
    assert p.returncode == 0, p.stderr[-2000:]
    found = re.findall(r"selftest pcache mismatches (\d+)/(\d+)", p.stderr)
    assert found and all(bad == "0" for bad, _ in found), p.stderr[-2000:]


def test_hexa4_windows_and_final_line():
    """HEXA4 solves days with HEXA3's windows and weights; its `final` line also gives the steps of all days after
    the window (HEXA4_FRONT)."""
    for mode, day in ((0, 0), (1, 0), (0, 4)):
        assert _header("hexa4", mode, day) == _header("hexa3", mode, day)
    g = Game.from_config(synthetic_config(days=5))
    n = len(g.agents)
    text = solver.build_input(g, mode=0, day=0, types=[0] * n, positions=list(g.agents), fuels=[g.fuel_limit] * n,
                              statuses={}, our_prev={}, others=[], history_brands=set(), seconds=1, threads=1, seed=1,
                              engine="hexa4")
    assert text.splitlines()[-1] == f"final 0 {g.day_steps[2]} {sum(g.day_steps[2:])}"
    assert solver.get_engine("hexa4").whole_game_types and not solver.get_engine("hexa3").whole_game_types
    assert solver.get_engine("hexa4").local.name == "hexa4"


def _low_fuel_input(engine: str, days: int = 3, seconds: float = 1.5):
    g = Game.from_config(synthetic_config(days=days))
    n = len(g.agents)
    types = [1 if i == n - 1 else 0 for i in range(n)]
    fuels = [max(1, g.fuel_limit // 4)] * n
    text = solver.build_input(g, mode=0, day=0, types=types, positions=list(g.agents), fuels=fuels, statuses={},
                              our_prev={}, others=[], history_brands=set(), seconds=seconds, threads=2, seed=3,
                              engine=engine)
    return g, types, fuels, text


def test_hexa4_appointments_and_path_modes_keep_the_stall_cache_exact():
    """Refuel appointments and path modes (random in the self-test) leave cached and uncached simulations equal, and
    every fuel-budget path reaches its spot within its budget in its stored time."""
    exe = solver.ensure_built("hexa4")
    _, _, _, text = _low_fuel_input("hexa4")
    p = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, HEXA4_SELFTEST="1", HEXA4_RDV="0.5", HEXA4_PATH="0.3"))
    assert p.returncode == 0, p.stderr[-2000:]
    found = re.findall(r"selftest pcache mismatches (\d+)/(\d+)", p.stderr)
    assert found and all(bad == "0" for bad, _ in found), p.stderr[-2000:]
    walks = re.findall(r"selftest fuel paths bad (\d+)/(\d+)", p.stderr)
    assert walks and all(bad == "0" and int(n) > 0 for bad, n in walks), p.stderr[-2000:]
    assert re.search(r"^tables \S+ fuel paths on", p.stderr, re.M)


def test_hexa4_path_modes_off_build_no_fuel_tables():
    exe = solver.ensure_built("hexa4")
    _, _, _, text = _low_fuel_input("hexa4", seconds=1.0)
    p = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, HEXA4_PATH="0"))
    assert p.returncode == 0, p.stderr[-2000:]
    assert re.search(r"^tables \S+ fuel paths off", p.stderr, re.M)
    modes = re.findall(r"pathmodes (\S+)", p.stderr)
    assert modes and set(modes) == {"0/0/0"}, p.stderr[-2000:]
    # a 1 s day keeps less than HEXA4_ROLLMIN for day-i+1 rollouts: none run (as in the type choice's short replays)
    assert not re.search(r"^rollout", p.stderr, re.M), p.stderr[-2000:]


def test_hexa4_appointment_plans_pass_the_shared_replay(monkeypatch):
    """With appointments and path modes in the search the submitted day replays as the core claims (shared simulator)."""
    from hexudon_cli.core.day import Board, DayState, Spot, simulate_day
    from hexa.game import STATUS_NAMES
    monkeypatch.setenv("HEXA4_RDV", "0.5")
    monkeypatch.setenv("HEXA4_PATH", "0.5")
    solver.ensure_built("hexa4")
    g, types, fuels, text = _low_fuel_input("hexa4")
    res = solver.run(text, len(g.agents), timeout=60, engine="hexa4")
    board = Board(g.height, g.width, tuple(g.cells), tuple(Spot(s["brand"], s["pos"], s["stocks"]) for s in g.spots),
                  g.fuel_limit, tuple(g.day_steps))
    state = DayState(0, g.day_steps[0], tuple(g.agents), tuple(fuels), tuple(types),
                     {c: STATUS_NAMES[0] for c in g.roads})
    out = simulate_day(board, state, res["actions"])
    assert (len(out["brands"]), out["servings"]) == (res["days"][0]["brands"], res["days"][0]["servings"])


def test_hexa4_day0_leg_search_matches_the_tables_and_replays(monkeypatch):
    """The day-0 leg search (HEXA4_OPOL) runs, its leg times are the path tables' (self-test), and with it in the
    search the submitted day replays as the core claims (shared simulator)."""
    from hexudon_cli.core.day import Board, DayState, Spot, simulate_day
    from hexa.game import STATUS_NAMES
    exe = solver.ensure_built("hexa4")
    g = Game.from_config(synthetic_config(days=3))
    n = len(g.agents)
    types = [1 if i == n - 1 else 0 for i in range(n)]
    fuels = [g.fuel_limit] * n   # full tanks: the leg model reaches the day-0 visits, so the search runs
    text = solver.build_input(g, mode=0, day=0, types=types, positions=list(g.agents), fuels=fuels, statuses={},
                              our_prev={}, others=[], history_brands=set(), seconds=1.5, threads=2, seed=3,
                              engine="hexa4")
    p = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, HEXA4_SELFTEST="1", HEXA4_OPOL="0.5"))
    assert p.returncode == 0, p.stderr[-2000:]
    legs = re.findall(r"selftest opol legs bad (\d+)/(\d+)", p.stderr)
    assert legs and all(bad == "0" and int(k) > 0 for bad, k in legs), p.stderr[-2000:]
    runs = re.findall(r"^opol searches (\d+)", p.stderr, re.M)
    assert runs and int(runs[-1]) > 0, p.stderr[-2000:]
    monkeypatch.setenv("HEXA4_OPOL", "0.5")
    res = solver.run(text, n, timeout=60, engine="hexa4")
    board = Board(g.height, g.width, tuple(g.cells), tuple(Spot(s["brand"], s["pos"], s["stocks"]) for s in g.spots),
                  g.fuel_limit, tuple(g.day_steps))
    state = DayState(0, g.day_steps[0], tuple(g.agents), tuple(fuels), tuple(types),
                     {c: STATUS_NAMES[0] for c in g.roads})
    out = simulate_day(board, state, res["actions"])
    assert (len(out["brands"]), out["servings"]) == (res["days"][0]["brands"], res["days"][0]["servings"])


def test_hexa4_rollouts_start_from_the_replayed_end_of_day():
    """Day-i+1 rollouts (here on every day: HEXA4_ROLLRISK=0) start from the state the submitted day leaves in the
    shared replay: positions, fuel, and our road stays as the BTC server counts them; the day replays as claimed."""
    from hexudon_cli.core.day import Board, DayState, Spot, simulate_day
    from hexa.game import STATUS_NAMES
    exe = solver.ensure_built("hexa4")
    g, types, fuels, text = _low_fuel_input("hexa4", seconds=3.0)
    p = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, HEXA4_ROLL="1", HEXA4_ROLLRISK="0", HEXA4_ROLLMIN="0.3",
                                HEXA4_ROLLDUMP="1"))
    assert p.returncode == 0, p.stderr[-2000:]
    assert re.search(r"^rollout on ", p.stderr, re.M), p.stderr[-2000:]
    assert re.search(r"^rollout variants \d+ plans [1-9]", p.stderr, re.M), p.stderr[-2000:]
    assert re.search(r"^rollout pick \d+", p.stderr, re.M), p.stderr[-2000:]
    res = solver.parse_output(p.stdout, len(g.agents))
    board = Board(g.height, g.width, tuple(g.cells), tuple(Spot(s["brand"], s["pos"], s["stocks"]) for s in g.spots),
                  g.fuel_limit, tuple(g.day_steps))
    state = DayState(0, g.day_steps[0], tuple(g.agents), tuple(fuels), tuple(types),
                     {c: STATUS_NAMES[0] for c in g.roads})
    out = simulate_day(board, state, res["actions"])
    assert (len(out["brands"]), out["servings"]) == (res["days"][0]["brands"], res["days"][0]["servings"])
    dump = dict(re.findall(r"^rolldump (\w+)(.*)$", p.stderr, re.M))
    assert [int(x) for x in dump["pos"].split()] == list(out["positions"])
    assert [int(x) for x in dump["fuel"].split()] == list(out["fuels"])
    stays = {int(c): int(v) for c, v in (t.split(":") for t in dump["stays"].split())}
    served = g.server_stays(list(g.agents), res["actions"], {}, g.day_steps[0])
    assert stays == {c: v for c, v in served.items() if v}


def _far_brand_day(front: str | None) -> tuple[int, str]:
    """Day 1 of a one-row board: brands 0 and 1 taken, the patrol on brand 1's shop; brand 2 lies 30 cells
    (60 steps) further, farther than the 2-day window (36 steps) reaches, with 54 steps left after the window.
    Returns the patrol's cell at the end of the day (shared replay) and the core's stderr; front None = the
    core's default weight."""
    from hexudon_cli.core.day import Board, DayState, Spot, simulate_day
    from hexa.game import STATUS_NAMES
    g = Game.from_config({"map": {"width": 40, "height": 1, "cells": [[0] * 40]}, "agents": [0],
                          "daySteps": [18] * 6, "spots": [{"pos": p, "brand": b, "stocks": 1}
                                                          for b, p in enumerate((1, 3, 33))],
                          "fuelLimits": 60, "busyThreshold": 4, "jammedThreshold": 8})
    text = solver.build_input(g, mode=0, day=1, types=[0], positions=[3], fuels=[51], statuses={}, our_prev={},
                              others=[], history_brands={0, 1}, seconds=1.0, threads=2, seed=1, engine="hexa4")
    assert text.splitlines()[-1] == "final 0 18 54"
    env = {k: v for k, v in os.environ.items() if k != "HEXA4_FRONT"}
    if front is not None:
        env["HEXA4_FRONT"] = front
    p = subprocess.run([str(solver.ensure_built("hexa4"))], input=text, capture_output=True, text=True,
                       timeout=60, env=env)
    assert p.returncode == 0, p.stderr[-2000:]
    res = solver.parse_output(p.stdout, 1)
    board = Board(g.height, g.width, tuple(g.cells), tuple(Spot(s["brand"], s["pos"], s["stocks"]) for s in g.spots),
                  g.fuel_limit, tuple(g.day_steps))
    state = DayState(1, g.day_steps[1], (3,), (51,), (0,), {c: STATUS_NAMES[0] for c in g.roads})
    return simulate_day(board, state, res["actions"])["positions"][0], p.stderr


def test_hexa4_frontier_sends_a_patrol_towards_a_brand_beyond_the_window():
    """HEXA4_FRONT values brand 2, which no plan of the window can take: the patrol leaves the brands it would take
    again today and heads for it (default weight 6). Without it the patrol stays on its brands."""
    off, err_off = _far_brand_day("0")
    assert not re.search(r"^frontier on", err_off, re.M)
    on, err_on = _far_brand_day(None)
    assert re.search(r"^frontier on weight 6\.0 steps left 54 brands not taken 1$", err_on, re.M), err_on[-2000:]
    assert off <= 4 and on >= off + 3, (off, on)


def test_parse_output_takes_the_last_complete_block():
    def block(c2: int, act: str) -> str:
        return (f"RESULT\nscore 1 c1 1 c2 {c2} c3 1 minfuel 0\ntypes 0\nday 0 brands {c2} servings 1\n"
                f"actions\n{act}\nroutes\n0\nEND\n")
    res = solver.parse_output("tables 0.01\n" + block(1, "-5") + block(2, "3 -2") + "RESULT\nscore 9 c1 9", 1)
    assert res["c2"] == 2 and res["actions"] == [[3, -2]]
    with pytest.raises(RuntimeError):
        solver.parse_output("tables 0.01\nRESULT\nscore 1 c1 1", 1)


def test_hexa4_last_plan_answers_when_the_core_is_cut_short(monkeypatch):
    """HEXA4 prints its plan whenever the search improves it (HEXA4_ANYTIME). A core that stops answering is ended
    by its own watchdog (HEXA4_WATCHDOG, exit 3) or killed by `solver.run`; either way the last complete plan is the
    answer and passes the shared replay. With no plan at all `run` raises (the drivers then wait all day)."""
    from hexudon_cli.core.day import Board, DayState, Spot, simulate_day
    from hexa.game import STATUS_NAMES
    exe = solver.ensure_built("hexa4")
    g, types, fuels, text = _low_fuel_input("hexa4", seconds=1.0)
    n = len(g.agents)

    def blocks(env: dict) -> int:
        p = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, **env))
        assert p.returncode == 0, p.stderr[-2000:]
        return sum(l.strip() == "END" for l in p.stdout.splitlines())

    assert blocks({}) >= 2 and blocks({"HEXA4_ANYTIME": "0"}) == 1
    board = Board(g.height, g.width, tuple(g.cells), tuple(Spot(s["brand"], s["pos"], s["stocks"]) for s in g.spots),
                  g.fuel_limit, tuple(g.day_steps))
    state = DayState(0, g.day_steps[0], tuple(g.agents), tuple(fuels), tuple(types),
                     {c: STATUS_NAMES[0] for c in g.roads})

    def replays(res: dict) -> bool:
        out = simulate_day(board, state, res["actions"])
        return (len(out["brands"]), out["servings"]) == (res["days"][0]["brands"], res["days"][0]["servings"])

    monkeypatch.setenv("HEXA4_TESTHANG", "1")   # the main thread hangs after its first plan
    res = solver.run(text, n, timeout=30, engine="hexa4")
    assert res["cut"] == "watchdog" and res["wall"] < 1.0 + 0.5 + 1.0 and replays(res)
    monkeypatch.setenv("HEXA4_WATCHDOG", "0")
    res = solver.run(text, n, timeout=2.0, engine="hexa4")
    assert res["cut"].startswith("killed") and res["wall"] < 2.0 + 1.0 and replays(res)
    monkeypatch.setenv("HEXA4_TESTHANG", "0")   # hangs before any plan
    monkeypatch.setenv("HEXA4_WATCHDOG", "0.5")
    with pytest.raises(RuntimeError, match="without a complete plan"):
        solver.run(text, n, timeout=30, engine="hexa4")
    # the type search prints its first round's leader before the second round
    monkeypatch.setenv("HEXA4_TESTHANG", "1")
    text = solver.build_input(g, mode=1, day=0, types=[0] * n, positions=list(g.agents), fuels=[g.fuel_limit] * n,
                              statuses={}, our_prev={}, others=[], history_brands=set(), seconds=1, threads=2, seed=1,
                              engine="hexa4")
    res = solver.run(text, n, timeout=30, engine="hexa4")
    assert res["cut"] == "watchdog" and len(res["types"]) == n and set(res["types"]) <= {0, 1}


def test_fleet_shortlist():
    from hexa.fleet import shortlist
    # first round led by 2-refueler fleets: the shortlist still takes fleets in turn from each refueler count
    ranked = [[1, 1, 0], [0, 1, 1], [1, 0, 1], [1, 0, 0], [0, 1, 0], [0, 0, 0]]
    assert shortlist([0, 1, 1], ranked, 5) == [(0, 1, 1), (1, 0, 0), (0, 0, 0), (1, 1, 0), (0, 1, 0)]
    assert shortlist([0, 1, 1], ranked, 9) == [(0, 1, 1), (1, 0, 0), (0, 0, 0), (1, 1, 0), (0, 1, 0), (1, 0, 1)]
    # exactly k refuelers (types mode 10 + k): other counts never enter
    assert shortlist([1, 1, 0], ranked, 4, exact=2) == [(1, 1, 0), (0, 1, 1), (1, 0, 1)]


def test_hexa4_core_lists_every_first_round_configuration():
    exe = solver.ensure_built("hexa4")
    g = Game.from_config(synthetic_config(days=4))
    n = len(g.agents)
    text = solver.build_input(g, mode=1, day=0, types=[0] * n, positions=list(g.agents), fuels=[g.fuel_limit] * n,
                              statuses={}, our_prev={}, others=[], history_brands=set(), seconds=1, threads=2, seed=1,
                              engine="hexa4")
    p = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-2000:]
    listed = re.findall(r"^r1 #\d+ score \S+ types ([01 ]+)$", p.stderr, re.M)
    # every configuration with at most n/2 refuelers, each once
    want = sum(1 for m in range(2 ** n) if bin(m).count("1") <= n // 2)
    assert len(listed) == len(set(listed)) == want


def test_hexa4_whole_game_type_choice(capsys):
    """With enough time HEXA4 plays the shortlisted fleets through the game and keeps the best by the match rule."""
    import io
    import time

    from hexa.fleet import choose_types
    solver.ensure_built("hexa4")
    g = Game.from_config(synthetic_config(days=3))
    log = io.StringIO()
    t0 = time.perf_counter()
    res = choose_types(g, 5.0, 2, 1, engine="hexa4", log=log)
    wall = time.perf_counter() - t0
    assert wall < 5.0 + 1.0, wall
    assert res["stage"] in ("fast", "final") and len(res["fleets"]) == 2, log.getvalue()[-2000:]
    scores = [tuple(sc) for _, sc in res["fleets"]]
    assert scores == sorted(scores, reverse=True)
    assert res["types"] in [t for t, _ in res["fleets"]]
    assert re.search(r"^fleet pick [01]+ by (fast|final)", log.getvalue(), re.M)
    # too little time for a whole-game round: the core's own pick, on time
    t0 = time.perf_counter()
    res = choose_types(g, 1.0, 2, 1, engine="hexa4", log=None)
    assert res["stage"] == "core" and time.perf_counter() - t0 < 2.5
    assert len(res["types"]) == len(g.agents)


ALL_OFF_OPTIONS_ON = {"HEXA4U_PATH": "0.15", "HEXA4U_REACT": "1", "HEXA4U_SEEK": "1", "HEXA4U_OPOLX": "0.05",
                      "HEXA4U_OPOLF": "0", "HEXA4U_POSV": "0.5"}


def test_hexa4u_is_hexa4_with_its_own_switches():
    """HEXA4U solves days with HEXA4's windows, weights, final line and type choice, under HEXA4U_* names."""
    for mode, day in ((0, 0), (1, 0), (0, 4)):
        assert _header("hexa4u", mode, day) == _header("hexa4", mode, day)
    e = solver.get_engine("hexa4u")
    assert e.whole_game_types and e.final_line and e.final_remain and e.bin_env == "HEXA4U_BIN"
    assert e.local.name == "hexa4u"
    src = e.src.read_text(encoding="utf-8")
    assert "HEXA4U_OPOL" in src and "HEXA4_" not in src


def test_hexa4u_all_off_options_together_selftest_and_replay(monkeypatch):
    """Every option HEXA4 keeps off, switched on at once in HEXA4U: the self-tests stay clean and the submitted day
    replays as the core claims (shared simulator)."""
    from hexudon_cli.core.day import Board, DayState, Spot, simulate_day
    from hexa.game import STATUS_NAMES
    exe = solver.ensure_built("hexa4u")
    g, types, fuels, text = _low_fuel_input("hexa4u")
    p = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, HEXA4U_SELFTEST="1", HEXA4U_RDV="0.5", **ALL_OFF_OPTIONS_ON))
    assert p.returncode == 0, p.stderr[-2000:]
    for pat in (r"selftest pcache mismatches (\d+)/(\d+)", r"selftest fuel paths bad (\d+)/(\d+)"):
        found = re.findall(pat, p.stderr)
        assert found and all(bad == "0" for bad, _ in found), p.stderr[-2000:]
    assert re.search(r"^posv ", p.stderr, re.M), p.stderr[-2000:]
    for k, v in ALL_OFF_OPTIONS_ON.items():
        monkeypatch.setenv(k, v)
    res = solver.run(text, len(g.agents), timeout=60, engine="hexa4u")
    board = Board(g.height, g.width, tuple(g.cells), tuple(Spot(s["brand"], s["pos"], s["stocks"]) for s in g.spots),
                  g.fuel_limit, tuple(g.day_steps))
    state = DayState(0, g.day_steps[0], tuple(g.agents), tuple(fuels), tuple(types),
                     {c: STATUS_NAMES[0] for c in g.roads})
    out = simulate_day(board, state, res["actions"])
    assert (len(out["brands"]), out["servings"]) == (res["days"][0]["brands"], res["days"][0]["servings"])


def test_hexa4u_defaults_are_opolx_opolf_posv_and_switch_back_to_hexa4():
    """HEXA4U runs OPOLX, OPOLF and POSV by default; HEXA4U_OPOLX=0 HEXA4U_OPOLF=-1 HEXA4U_POSV=0 turns them off."""
    exe = solver.ensure_built("hexa4u")
    _, _, _, text = _low_fuel_input("hexa4u", seconds=1.0)
    base = {k: v for k, v in os.environ.items() if not k.startswith("HEXA4U_")}
    on = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60, env=base)
    assert on.returncode == 0, on.stderr[-2000:]
    assert re.search(r"^posv \S+ weight 0\.50 ", on.stderr, re.M), on.stderr[-2000:]
    assert re.search(r"^opolx searches ", on.stderr, re.M), on.stderr[-2000:]
    assert re.search(r"^opol searches .* refill \d+", on.stderr, re.M), on.stderr[-2000:]
    off = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60,
                         env=dict(base, HEXA4U_OPOLX="0", HEXA4U_OPOLF="-1", HEXA4U_POSV="0"))
    assert off.returncode == 0, off.stderr[-2000:]
    assert not re.search(r"^posv |^opolx searches |^opol searches .* refill ", off.stderr, re.M), off.stderr[-2000:]
    assert re.search(r"^opol searches ", off.stderr, re.M), off.stderr[-2000:]


def _easy_input(engine: str, seconds: float):
    """A board every team maxes out: plain 6x6, two patrols, two spots next to them, fuel to spare."""
    cfg = {"map": {"width": 6, "height": 6, "cells": [[0] * 6 for _ in range(6)]},
           "spots": [{"pos": 1, "brand": 0, "stocks": 2}, {"pos": 34, "brand": 1, "stocks": 2}], "agents": [0, 35],
           "daySteps": [40, 40, 40], "daySeconds": [30.0] * 3, "fuelLimits": 100, "players": 2,
           "busyThreshold": 2, "jammedThreshold": 4, "agent_selection_time_limit": 30.0}
    g = Game.from_config(cfg)
    return solver.build_input(g, mode=0, day=0, types=[0, 0], positions=list(g.agents), fuels=[100, 100], statuses={},
                              our_prev={}, others=[], history_brands=set(), seconds=seconds, threads=2, seed=3,
                              engine=engine)


def test_hexa4u_posv_stops_at_the_ceiling():
    """With POSV on, a window at its upper bound (every brand every day, every serving the stocks allow) ends the
    search (HEXA4U_POSVSTOP=1, default); HEXA4U_POSVSTOP=0 keeps searching for better end cells."""
    exe = solver.ensure_built("hexa4u")
    text = _easy_input("hexa4u", seconds=3.0)
    base = {k: v for k, v in os.environ.items() if not k.startswith("HEXA4U_")}
    on = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60, env=base)
    assert on.returncode == 0, on.stderr[-2000:]
    assert re.search(r"^posv ", on.stderr, re.M) and "early stop at the upper bound" in on.stderr, on.stderr[-2000:]
    off = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60,
                         env=dict(base, HEXA4U_POSVSTOP="0"))
    assert off.returncode == 0, off.stderr[-2000:]
    assert re.search(r"^posv ", off.stderr, re.M) and "early stop at the upper bound" not in off.stderr, off.stderr[-2000:]


def _getenv_names(src: Path) -> set[str]:
    return set(re.findall(r'getenv\("([A-Z0-9_]+)"\)', src.read_text(encoding="utf-8")))


def test_hexa5_is_hexa4u_under_its_own_switches():
    """HEXA5 solves days with HEXA4U's windows, weights and final line; its core is HEXA4U's once the HEXA5_* names
    are read back as HEXA4U_* (after HEXA5's own header), plus the added blocks of FBUD, STRAND (HEXA5f), RORD
    (refuel order search), WAYP (route points that are not spots), ENDV (end-of-window value), HEXA5_DE (refueler
    stops) and KLAZY (the refuelers' k% rule) and nothing else. The type choice default differs too."""
    for mode, day in ((0, 0), (1, 0), (0, 4)):
        assert _header("hexa5", mode, day) == _header("hexa4u", mode, day)
    e, h4u = solver.get_engine("hexa5"), solver.get_engine("hexa4u")
    assert e.whole_game_types and e.final_line and e.final_remain and e.bin_env == "HEXA5_BIN"
    assert e.local.name == "hexa5" and e.src.parent.parent.name == "hexa5"
    assert (e.fleet, h4u.fleet, solver.get_engine("hexa4").fleet) == ("3", "1", "1")
    src, ref = e.src.read_bytes(), h4u.src.read_bytes()
    assert b"HEXA4U_" not in src
    body = src[src.index(b"// HEXA4U: the stable HEXA4 core"):].decode("utf-8").splitlines()
    old = ref.replace(b"HEXA4U_", b"HEXA5_").decode("utf-8").splitlines()
    ops = [op for op in difflib.SequenceMatcher(None, old, body, autojunk=False).get_opcodes() if op[0] != "equal"]
    assert ops and all(tag == "insert" for tag, *_ in ops), ops   # only lines added, none changed or removed
    assert all(any(k in line for k in ("FBUD", "STRAND", "RORD", "WAYP", "ENDV", "HEXA5_DE", "KLAZY") for line in body[j1:j2])
               for _, _, _, j1, j2 in ops)
    names, ref_names = _getenv_names(e.src), _getenv_names(h4u.src)
    assert names == ({n.replace("HEXA4U_", "HEXA5_") for n in ref_names}
                     | {"HEXA5_FBUD", "HEXA5_STRAND", "HEXA5_STRANDFULL", "HEXA5_RORD", "HEXA5_RORDM", "HEXA5_RORDN",
                        "HEXA5_RORDCHECK", "HEXA5_RORDALG", "HEXA5_RORDN1", "HEXA5_RORDB", "HEXA5_WAYP", "HEXA5_WAYPK",
                        "HEXA5_ENDV", "HEXA5_DE", "HEXA5_DEK", "HEXA5_DEP", "HEXA5_DETOP", "HEXA5_KLAZY",
                        "HEXA5_KLAZYK", "HEXA5_KLAZYCHECK"})


def test_hexa5_defaults_are_hexa4us():
    """With no HEXA5_* switch set HEXA5 runs HEXA4U's defaults (OPOLX, OPOLF, POSV on); HEXA4U_* switches are
    ignored by HEXA5."""
    exe = solver.ensure_built("hexa5")
    _, _, _, text = _low_fuel_input("hexa5", seconds=1.0)
    base = {k: v for k, v in os.environ.items() if not k.startswith(("HEXA5_", "HEXA4U_"))}
    on = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60,
                        env=dict(base, HEXA4U_OPOLX="0", HEXA4U_OPOLF="-1", HEXA4U_POSV="0"))
    assert on.returncode == 0, on.stderr[-2000:]
    assert re.search(r"^posv \S+ weight 0\.50 ", on.stderr, re.M), on.stderr[-2000:]
    assert re.search(r"^opolx searches ", on.stderr, re.M), on.stderr[-2000:]
    assert re.search(r"^opol searches .* refill \d+", on.stderr, re.M), on.stderr[-2000:]
    off = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60,
                         env=dict(base, HEXA5_OPOLX="0", HEXA5_OPOLF="-1", HEXA5_POSV="0"))
    assert off.returncode == 0, off.stderr[-2000:]
    assert not re.search(r"^posv |^opolx searches |^opol searches .* refill ", off.stderr, re.M), off.stderr[-2000:]


HEXA5_ALL_OFF_OPTIONS_ON = {k.replace("HEXA4U_", "HEXA5_"): v for k, v in ALL_OFF_OPTIONS_ON.items()}


def test_hexa5_all_off_options_together_selftest_and_replay(monkeypatch):
    """HEXA4U's off-by-default options, switched on at once in HEXA5: the self-tests stay clean and the submitted
    day replays as the core claims (shared simulator)."""
    from hexudon_cli.core.day import Board, DayState, Spot, simulate_day
    from hexa.game import STATUS_NAMES
    exe = solver.ensure_built("hexa5")
    g, types, fuels, text = _low_fuel_input("hexa5")
    p = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, HEXA5_SELFTEST="1", HEXA5_RDV="0.5", **HEXA5_ALL_OFF_OPTIONS_ON))
    assert p.returncode == 0, p.stderr[-2000:]
    for pat in (r"selftest pcache mismatches (\d+)/(\d+)", r"selftest fuel paths bad (\d+)/(\d+)"):
        found = re.findall(pat, p.stderr)
        assert found and all(bad == "0" for bad, _ in found), p.stderr[-2000:]
    for k, v in HEXA5_ALL_OFF_OPTIONS_ON.items():
        monkeypatch.setenv(k, v)
    res = solver.run(text, len(g.agents), timeout=60, engine="hexa5")
    board = Board(g.height, g.width, tuple(g.cells), tuple(Spot(s["brand"], s["pos"], s["stocks"]) for s in g.spots),
                  g.fuel_limit, tuple(g.day_steps))
    state = DayState(0, g.day_steps[0], tuple(g.agents), tuple(fuels), tuple(types),
                     {c: STATUS_NAMES[0] for c in g.roads})
    out = simulate_day(board, state, res["actions"])
    assert (len(out["brands"]), out["servings"]) == (res["days"][0]["brands"], res["days"][0]["servings"])


def test_hexa5_fbud_is_on_by_default():
    """FBUD (FIBO3 #7, fuel for the whole match without a refueler) is on in HEXA5 (weight 1) and HEXA5_FBUD sets it."""
    src = solver.get_engine("hexa5").src.read_text(encoding="utf-8")
    assert 'getenv("HEXA5_FBUD")' in src and "static double g_fbud = 1.0;" in src


def test_hexa5_fbud_without_refueler_selftest_and_replay(monkeypatch):
    """HEXA5's default (FBUD on) with no refueler in the team, short tanks, a window that does not end the game: the
    self-tests stay clean and the submitted day replays as the core claims (shared simulator)."""
    from hexudon_cli.core.day import Board, DayState, Spot, simulate_day
    from hexa.game import STATUS_NAMES
    monkeypatch.delenv("HEXA5_FBUD", raising=False)
    exe = solver.ensure_built("hexa5")
    g = Game.from_config(synthetic_config(days=3))
    n = len(g.agents)
    types, fuels = [0] * n, [max(1, g.fuel_limit // 4)] * n
    text = solver.build_input(g, mode=0, day=0, types=types, positions=list(g.agents), fuels=fuels, statuses={},
                              our_prev={}, others=[], history_brands=set(), seconds=1.5, threads=2, seed=3,
                              engine="hexa5")
    p = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, HEXA5_SELFTEST="1"))
    assert p.returncode == 0, p.stderr[-2000:]
    found = re.findall(r"selftest pcache mismatches (\d+)/(\d+)", p.stderr)
    assert found and all(bad == "0" for bad, _ in found), p.stderr[-2000:]
    res = solver.run(text, n, timeout=60, engine="hexa5")
    board = Board(g.height, g.width, tuple(g.cells), tuple(Spot(s["brand"], s["pos"], s["stocks"]) for s in g.spots),
                  g.fuel_limit, tuple(g.day_steps))
    state = DayState(0, g.day_steps[0], tuple(g.agents), tuple(fuels), tuple(types),
                     {c: STATUS_NAMES[0] for c in g.roads})
    out = simulate_day(board, state, res["actions"])
    assert (len(out["brands"]), out["servings"]) == (res["days"][0]["brands"], res["days"][0]["servings"])


def test_hexa5_strand_is_on_by_default():
    """HEXA5f (HEXA5_STRAND, stranded patrols first) is on by default since 03/12 at 0.25 (the owner's choice);
    HEXA5_STRAND=0 switches it off."""
    src = solver.get_engine("hexa5").src.read_text(encoding="utf-8")
    assert 'getenv("HEXA5_STRAND")' in src and "static double g_strand = 0.25, g_strandFull = 0.85;" in src


def test_hexa5_strand_selftest_and_replay(monkeypatch):
    """HEXA5_STRAND on, with appointments, short tanks and one refueler: the self-tests stay clean and the submitted
    day replays as the core claims (shared simulator)."""
    from hexudon_cli.core.day import Board, DayState, Spot, simulate_day
    from hexa.game import STATUS_NAMES
    exe = solver.ensure_built("hexa5")
    g, types, fuels, text = _low_fuel_input("hexa5")
    knobs = {"HEXA5_STRAND": "0.5", "HEXA5_STRANDFULL": "0.2", "HEXA5_RDV": "0.5"}
    p = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, HEXA5_SELFTEST="1", **knobs))
    assert p.returncode == 0, p.stderr[-2000:]
    for pat in (r"selftest pcache mismatches (\d+)/(\d+)", r"selftest fuel paths bad (\d+)/(\d+)"):
        found = re.findall(pat, p.stderr)
        assert found and all(bad == "0" for bad, _ in found), p.stderr[-2000:]
    for k, v in knobs.items():
        monkeypatch.setenv(k, v)
    res = solver.run(text, len(g.agents), timeout=60, engine="hexa5")
    board = Board(g.height, g.width, tuple(g.cells), tuple(Spot(s["brand"], s["pos"], s["stocks"]) for s in g.spots),
                  g.fuel_limit, tuple(g.day_steps))
    state = DayState(0, g.day_steps[0], tuple(g.agents), tuple(fuels), tuple(types),
                     {c: STATUS_NAMES[0] for c in g.roads})
    out = simulate_day(board, state, res["actions"])
    assert (len(out["brands"]), out["servings"]) == (res["days"][0]["brands"], res["days"][0]["servings"])


def test_hexa5_klazy_is_off_by_default():
    """Lazy (HEXA5_KLAZY, the refuelers' k% rule, 04/12) is on trial: off unless HEXA5_KLAZY is set."""
    src = solver.get_engine("hexa5").src.read_text(encoding="utf-8")
    assert "static int g_klazy = 0, g_klazyChk = 0; static vector<int> g_klazyK = {25, 50, 75};" in src


@pytest.mark.parametrize("days", [3, 1])
def test_hexa5_klazy_meetings_exact_selftest_and_replay(monkeypatch, days):
    """HEXA5_KLAZY on, short tanks and one refueler: every planned meeting happens at its planned time and cell
    (or another refueler filled the patrol first), the other self-tests stay clean, and the submitted day replays as
    the core claims (shared simulator)."""
    from hexudon_cli.core.day import Board, DayState, Spot, simulate_day
    from hexa.game import STATUS_NAMES
    exe = solver.ensure_built("hexa5")
    g, types, fuels, text = _low_fuel_input("hexa5", days=days)
    knobs = {"HEXA5_KLAZY": "1"}
    p = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, HEXA5_SELFTEST="1", HEXA5_KLAZYCHECK="1", **knobs))
    assert p.returncode == 0, p.stderr[-2000:]
    for pat in (r"selftest pcache mismatches (\d+)/(\d+)", r"selftest fuel paths bad (\d+)/(\d+)"):
        found = re.findall(pat, p.stderr)
        assert found and all(bad == "0" for bad, _ in found), p.stderr[-2000:]
    lz = re.findall(r"^klazy k (\d+) meetings (\d+) at the planned time and cell (\d+) off (\d+) filled by another (\d+)",
                    p.stderr, re.M)
    assert lz, p.stderr[-2000:]
    k, plans, ok, off, other = map(int, lz[-1])
    assert k in (25, 50, 75) and plans > 0 and ok > 0 and off == 0, p.stderr[-2000:]
    assert "klazy meeting" not in p.stderr, p.stderr[-2000:]
    for kk, v in knobs.items():
        monkeypatch.setenv(kk, v)
    res = solver.run(text, len(g.agents), timeout=60, engine="hexa5")
    board = Board(g.height, g.width, tuple(g.cells), tuple(Spot(s["brand"], s["pos"], s["stocks"]) for s in g.spots),
                  g.fuel_limit, tuple(g.day_steps))
    state = DayState(0, g.day_steps[0], tuple(g.agents), tuple(fuels), tuple(types),
                     {c: STATUS_NAMES[0] for c in g.roads})
    out = simulate_day(board, state, res["actions"])
    assert (len(out["brands"]), out["servings"]) == (res["days"][0]["brands"], res["days"][0]["servings"])


def test_hexa5_rord_is_off_by_default():
    """The refuel order search (HEXA5_RORD, second search level) is on trial: off unless HEXA5_RORD is set."""
    src = solver.get_engine("hexa5").src.read_text(encoding="utf-8")
    assert 'getenv("HEXA5_RORD")' in src and "static double g_rord = 0.0, g_rordM = 1.0;" in src


@pytest.mark.parametrize("alg", ["0", "1"])
def test_hexa5_rord_selftest_and_replay(monkeypatch, alg):
    """HEXA5_RORD on with short tanks and one refueler, random moves (0) or beam + ALNS (1): the search runs, the
    self-tests stay clean (random orders past RDV_K included), the order check runs and the submitted day replays as
    the core claims (shared simulator)."""
    from hexudon_cli.core.day import Board, DayState, Spot, simulate_day
    from hexa.game import STATUS_NAMES
    exe = solver.ensure_built("hexa5")
    g, types, fuels, text = _low_fuel_input("hexa5")
    knobs = {"HEXA5_RORD": "0.5", "HEXA5_RORDN": "10", "HEXA5_RORDM": "3", "HEXA5_RORDALG": alg,
             "HEXA5_RORDN1": "80", "HEXA5_RORDCHECK": "80"}
    p = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, HEXA5_SELFTEST="1", **knobs))
    assert p.returncode == 0, p.stderr[-2000:]
    for pat in (r"selftest pcache mismatches (\d+)/(\d+)", r"selftest fuel paths bad (\d+)/(\d+)"):
        found = re.findall(pat, p.stderr)
        assert found and all(bad == "0" for bad, _ in found), p.stderr[-2000:]
    assert re.search(r"^rord searches \d+ ", p.stderr, re.M) and re.search(r"^rord plan day0 ", p.stderr, re.M)
    check = re.search(r"^rordcheck sims 80 plan (\S+) .* random (\S+) .* beam\+alns (\S+) ", p.stderr, re.M)
    assert check and min(float(check.group(2)), float(check.group(3))) >= float(check.group(1)) - 1e-6, p.stderr[-2000:]
    for k, v in knobs.items():
        monkeypatch.setenv(k, v)
    res = solver.run(text, len(g.agents), timeout=60, engine="hexa5")
    board = Board(g.height, g.width, tuple(g.cells), tuple(Spot(s["brand"], s["pos"], s["stocks"]) for s in g.spots),
                  g.fuel_limit, tuple(g.day_steps))
    state = DayState(0, g.day_steps[0], tuple(g.agents), tuple(fuels), tuple(types),
                     {c: STATUS_NAMES[0] for c in g.roads})
    out = simulate_day(board, state, res["actions"])
    assert (len(out["brands"]), out["servings"]) == (res["days"][0]["brands"], res["days"][0]["servings"])


def test_hexa5_wayp_is_off_and_endv_on_by_default():
    """Waypoints (HEXA5_WAYP) are on trial: off unless set. The end-of-window value F1 + F2 (HEXA5_ENDV) is on by
    default since 02/12 (the owner's choice); HEXA5_ENDV=0 switches it off."""
    src = solver.get_engine("hexa5").src.read_text(encoding="utf-8")
    assert 'getenv("HEXA5_WAYP")' in src and 'getenv("HEXA5_ENDV")' in src
    assert "static double g_wayp = 0.0; static int g_waypK = 2, g_endv = 1;" in src


def test_hexa5_wayp_endv_selftest_and_replay(monkeypatch):
    """HEXA5_WAYP and HEXA5_ENDV on, with appointments, short tanks and one refueler: waypoints are placed, the
    self-tests stay clean and the submitted day replays as the core claims (shared simulator)."""
    from hexudon_cli.core.day import Board, DayState, Spot, simulate_day
    from hexa.game import STATUS_NAMES
    exe = solver.ensure_built("hexa5")
    g, types, fuels, text = _low_fuel_input("hexa5")
    knobs = {"HEXA5_WAYP": "0.3", "HEXA5_ENDV": "1", "HEXA5_RDV": "0.5"}
    p = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, HEXA5_SELFTEST="1", **knobs))
    assert p.returncode == 0, p.stderr[-2000:]
    for pat in (r"selftest pcache mismatches (\d+)/(\d+)", r"selftest fuel paths bad (\d+)/(\d+)"):
        found = re.findall(pat, p.stderr)
        assert found and all(bad == "0" for bad, _ in found), p.stderr[-2000:]
    assert re.search(r"^wayp points [1-9]\d* ", p.stderr, re.M), p.stderr[-2000:]
    assert re.search(r"^wayp plan day0 ", p.stderr, re.M), p.stderr[-2000:]
    for k, v in knobs.items():
        monkeypatch.setenv(k, v)
    res = solver.run(text, len(g.agents), timeout=60, engine="hexa5")
    board = Board(g.height, g.width, tuple(g.cells), tuple(Spot(s["brand"], s["pos"], s["stocks"]) for s in g.spots),
                  g.fuel_limit, tuple(g.day_steps))
    state = DayState(0, g.day_steps[0], tuple(g.agents), tuple(fuels), tuple(types),
                     {c: STATUS_NAMES[0] for c in g.roads})
    out = simulate_day(board, state, res["actions"])
    assert (len(out["brands"]), out["servings"]) == (res["days"][0]["brands"], res["days"][0]["servings"])


def test_hexa5_de_is_off_by_default():
    """HEXA5de (HEXA5_DE, refuelers on planned stops, patrols walk to them) is on trial: off unless HEXA5_DE is set."""
    src = solver.get_engine("hexa5").src.read_text(encoding="utf-8")
    assert 'getenv("HEXA5_DE")' in src and "static int g_de = 0;" in src


@pytest.mark.parametrize("endv", ["1", "0"])
def test_hexa5_de_selftest_and_replay(monkeypatch, endv):
    """HEXA5_DE on with short tanks and one refueler, with Fde (HEXA5_ENDV=1) or the old end value: the refueler
    follows its stops, the self-tests stay clean and the submitted day replays as the core claims (shared
    simulator)."""
    from hexudon_cli.core.day import Board, DayState, Spot, simulate_day
    from hexa.game import STATUS_NAMES
    exe = solver.ensure_built("hexa5")
    g, types, fuels, text = _low_fuel_input("hexa5")
    knobs = {"HEXA5_DE": "1", "HEXA5_ENDV": endv}
    p = subprocess.run([str(exe)], input=text, capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, HEXA5_SELFTEST="1", **knobs))
    assert p.returncode == 0, p.stderr[-2000:]
    for pat in (r"selftest pcache mismatches (\d+)/(\d+)", r"selftest fuel paths bad (\d+)/(\d+)"):
        found = re.findall(pat, p.stderr)
        assert found and all(bad == "0" for bad, _ in found), p.stderr[-2000:]
    assert re.search(r"^de day0 stops r\d+: \d+@\d+", p.stderr, re.M), p.stderr[-2000:]
    for k, v in knobs.items():
        monkeypatch.setenv(k, v)
    res = solver.run(text, len(g.agents), timeout=60, engine="hexa5")
    board = Board(g.height, g.width, tuple(g.cells), tuple(Spot(s["brand"], s["pos"], s["stocks"]) for s in g.spots),
                  g.fuel_limit, tuple(g.day_steps))
    state = DayState(0, g.day_steps[0], tuple(g.agents), tuple(fuels), tuple(types),
                     {c: STATUS_NAMES[0] for c in g.roads})
    out = simulate_day(board, state, res["actions"])
    assert (len(out["brands"]), out["servings"]) == (res["days"][0]["brands"], res["days"][0]["servings"])
