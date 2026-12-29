"""Synthetic room selection and shared-history regressions; no network or real game data."""
from __future__ import annotations

import importlib.util
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import time

import pytest


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from room import gamelog, send, sol


def adapter():
    spec = importlib.util.spec_from_file_location("tiepsuc_selection_test", ROOT / "room/solver/tiepsuc.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def state_for(day=0):
    cells = [[0] * 8 for _ in range(8)]
    cells[7][7] = 1
    spots = [{"pos": p, "brand": b, "stocks": 3} for p, b in ((1, 10), (2, 20), (33, 30))]
    agents = [{"kind": 0, "type": 0, "pos": 0, "fuel": 20},
              {"kind": 0, "type": 0, "pos": 32, "fuel": 20},
              {"kind": 1, "type": 1, "pos": 63, "fuel": 0}]
    config = {"game_id": "synthetic-selector", "map": {"height": 8, "width": 8, "cells": cells},
              "spots": spots, "fuelLimits": 20, "daySteps": [8] * 6, "agents": [0, 32, 62],
              "busyThreshold": 4, "jammedThreshold": 8}
    data = {"config": config,
            "board": {"game_id": config["game_id"], "is_practice": True},
            "day": {"game_id": config["game_id"], "day": day, "steps": 8, "agents": agents,
                    "traffics": [{"pos": 63, "status": 0}]},
            "state": {"game_id": config["game_id"], "day": day, "status": "in_progress"}}
    return {"game_id": config["game_id"], "responses": {
        key: {"ok": True, "status": 200, "data": value} for key, value in data.items()}}


def candidate(state, east=0, south_east=0, split_wait=False):
    def row(moves):
        return [2] * moves + ([-4, -4] if split_wait and moves == 0 else [-8 + 2 * moves])
    return {"game_id": state["game_id"], "day": state["responses"]["day"]["data"]["day"],
            "actions": [row(east), row(south_east), row(0)]}


@pytest.fixture
def local_room(tmp_path, monkeypatch):
    root = tmp_path / "room"
    root.mkdir()
    monkeypatch.setenv("HEX_ROOM_DIR", str(root))
    monkeypatch.setenv("HEX_ROOM_MEMORY", str(tmp_path / "env-memory"))
    return root, tmp_path / "memory"


def fake_solver(root, name, bodies, prelude=""):
    path = root / (name + ".py")
    script = "import json, pathlib, sys, time\njson.load(sys.stdin)\n" + prelude
    for body in bodies:
        script += "print(" + repr(json.dumps(body)) + ", flush=True)\n"
    path.write_text(script, encoding="utf-8")
    return [sys.executable, str(path)]


def run_selection(local_room, state, *, main=None, cover=None, backup=None, prelude_main="", prelude_cover=""):
    root, memory = local_room
    commands = {}
    for name, body, prelude in (("main", main, prelude_main), ("cover", cover, prelude_cover), ("backup", backup, "")):
        commands["day_" + name] = fake_solver(root, name, [body], prelude) if body is not None else []
    cfg = {"game_id": state["game_id"], "solvers": commands}
    answer_dir = root / "answer"
    answer_dir.mkdir(exist_ok=True)
    sol.solve_phase(cfg, state, json.dumps(state).encode(), answer_dir,
                    time.monotonic() + 5, memory_dir=memory)
    return answer_dir, memory


def record(memory, state, day, brands, road_stay=None, source="main"):
    agents = state["responses"]["day"]["data"]["agents"]
    gamelog.record_day(memory, state["game_id"], day, source,
                       {"brand_ids": brands, "servings": len(brands), "road_stay": road_stay or {},
                        "final_positions": [a["pos"] for a in agents],
                        "final_fuel": [a["fuel"] for a in agents]}, agents)


def load_answer(answer_dir):
    return json.loads((answer_dir / "answer.json").read_text(encoding="utf-8"))


def test_cover_wins_more_replayed_brands(local_room, capsys):
    state = state_for()
    main, cover = candidate(state, east=1), candidate(state, east=2)
    answers, memory = run_selection(local_room, state, main=main, cover=cover)
    assert load_answer(answers) == cover
    assert json.loads((answers / "main.json").read_text()) == main
    assert json.loads((answers / "cover.json").read_text()) == cover
    assert gamelog.prior_days(memory, state["game_id"], 1)[0]["source"] == "cover"
    assert "chọn cuối: cover" in capsys.readouterr().out


def test_exact_score_tie_prefers_main(local_room):
    state = state_for()
    main, cover = candidate(state), candidate(state, split_wait=True)
    answers, memory = run_selection(local_room, state, main=main, cover=cover)
    assert load_answer(answers) == main
    assert gamelog.prior_days(memory, state["game_id"], 1)[0]["source"] == "main"


def test_invalid_main_leaves_valid_cover(local_room):
    state = state_for()
    main, cover = candidate(state, east=2), candidate(state, east=1)
    main["actions"][0] = [99]
    answers, memory = run_selection(local_room, state, main=main, cover=cover)
    assert load_answer(answers) == cover
    assert not (answers / "main.json").exists()
    assert gamelog.prior_days(memory, state["game_id"], 1)[0]["source"] == "cover"


def test_main_only_replay_details_and_gamelog(local_room):
    state = state_for()
    body = candidate(state, east=1)
    answers, memory = run_selection(local_room, state, main=body)
    ok, reason, summary = send.validate_body({"game_id": state["game_id"]}, state, body)
    assert ok, reason
    assert summary == {"brands": 1, "servings": 1, "brand_ids": [10], "road_stay": {63: 8},
                       "final_positions": [1, 32, 63], "final_fuel": [19, 20, 0]}
    assert load_answer(answers) == body
    entry = gamelog.prior_days(memory, state["game_id"], 1)[0]
    assert entry["brands"] == [10]
    assert entry["road_stay"] == {"63": 8}
    assert entry["end_agents"] == [[0, 1, 19], [0, 32, 20], [1, 63, 0]]


@pytest.mark.parametrize(("prior", "winner"), [([10, 20], "cover"), ([10, 20, 30], "main")])
def test_new_brands_precede_total_then_total_breaks_equal_new(local_room, prior, winner):
    state = state_for(day=1)
    record(local_room[1], state, 0, prior)
    main, cover = candidate(state, east=2), candidate(state, south_east=1)
    answers, memory = run_selection(local_room, state, main=main, cover=cover)
    assert load_answer(answers) == {"main": main, "cover": cover}[winner]
    assert gamelog.prior_days(memory, state["game_id"], 2)[1]["source"] == winner


def test_backup_only_becomes_answer_and_shared_log(local_room):
    state = state_for()
    body = candidate(state, east=1)
    answers, memory = run_selection(local_room, state, backup=body)
    assert json.loads((answers / "backup.json").read_text()) == body
    assert gamelog.prior_days(memory, state["game_id"], 1)[0]["source"] == "backup"


def test_main_cover_are_running_together(local_room):
    state = state_for()
    # Each process can print an answer only after observing the other process.
    def barrier(own, other):
        return (f"pathlib.Path({own!r}).write_text('ready')\n"
                "deadline=time.monotonic()+3\n"
                f"while not pathlib.Path({other!r}).exists():\n"
                " if time.monotonic()>deadline: sys.exit(7)\n"
                " time.sleep(.01)\n")
    main, cover = candidate(state, east=1), candidate(state, east=2)
    answers, _ = run_selection(local_room, state, main=main, cover=cover,
                               prelude_main=barrier("main.ready", "cover.ready"),
                               prelude_cover=barrier("cover.ready", "main.ready"))
    assert (answers / "main.json").exists()
    assert load_answer(answers) == cover


def test_callback_failure_preserves_solver_answer(local_room):
    root, _ = local_room
    state = state_for()
    body = candidate(state, east=1)
    target = root / "accepted.json"
    called = []
    def fail(*args):
        called.append(args)
        raise RuntimeError("synthetic callback failure")
    sol._run_one("day_main", fake_solver(root, "callback", [body]), target,
                 json.dumps(state).encode(), time.monotonic() + 5,
                 {"game_id": state["game_id"]}, state, on_accept=fail)
    assert called
    assert json.loads(target.read_text()) == body


def test_selector_streaming_latest_updates_and_switches(local_room, capsys):
    root, memory = local_room
    state = state_for()
    answers = root / "answer"
    answers.mkdir()
    selector = sol.Selector(answers, state, memory)
    def accept(source, body):
        ok, reason, summary = send.validate_body({"game_id": state["game_id"]}, state, body)
        assert ok, reason
        selector.accept(source, body, summary)
        assert load_answer(answers) == selector.winner_candidate
    one, two, three = candidate(state, east=1), candidate(state, east=2), candidate(state, east=2, south_east=1)
    accept("main", one)
    assert selector.winner == "main"
    accept("cover", two)
    assert selector.winner == "cover"
    accept("main", three)
    assert selector.winner == "main"
    # Each solver's latest answer counts even if it scores less than its prior answer.
    accept("main", one)
    assert selector.winner == "cover"
    accept("cover", candidate(state))
    assert selector.winner == "main"
    changed_same_score = candidate(state, east=1, split_wait=True)
    accept("main", changed_same_score)
    assert load_answer(answers) == changed_same_score
    assert gamelog.prior_days(memory, state["game_id"], 1)[0]["brands"] == [10]
    selector.finish()
    assert capsys.readouterr().out.count("chọn:") == 5


def test_selector_concurrent_callbacks_leave_consistent_winner(local_room):
    root, memory = local_room
    state = state_for()
    answers = root / "answer"
    answers.mkdir()
    selector = sol.Selector(answers, state, memory)
    main, cover = candidate(state, east=1), candidate(state, east=2)
    summaries = {name: send.validate_body({"game_id": state["game_id"]}, state, body)[2]
                 for name, body in (("main", main), ("cover", cover))}
    def update(source):
        for _ in range(12):
            selector.accept(source, {"main": main, "cover": cover}[source], summaries[source])
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(update, source) for source in ("main", "cover")]
        for future in futures:
            future.result(timeout=5)
    assert selector.winner == "cover"
    assert load_answer(answers) == cover
    assert gamelog.prior_days(memory, state["game_id"], 1)[0]["brands"] == [10, 20]


def test_types_phase_never_starts_day_cover(local_room):
    root, memory = local_room
    state = state_for()
    state["responses"].pop("day")
    state["responses"]["state"]["data"]["status"] = "selecting_agents"
    types = {"game_id": state["game_id"], "types": [0, 0, 1]}
    forbidden = root / "cover-started"
    cover = fake_solver(root, "forbidden", [], f"pathlib.Path({str(forbidden)!r}).touch()\n")
    cfg = {"game_id": state["game_id"], "solvers": {
        "types_main": fake_solver(root, "choose_types", [types]), "day_cover": cover}}
    answers = root / "answer"
    sol.solve_phase(cfg, state, json.dumps(state).encode(), answers, time.monotonic() + 5, memory)
    assert load_answer(answers) == types
    assert not forbidden.exists()
    assert not gamelog.game_log_path(memory, state["game_id"]).exists()


def test_all_solvers_receive_one_absolute_deadline(local_room, monkeypatch):
    root, memory = local_room
    state = state_for()
    calls = []
    def fake_run(key, cmd, target, raw_state, t_end, cfg, snapshot, on_accept=None, **kwargs):
        calls.append((key, t_end))
    monkeypatch.setattr(sol, "_run_one", fake_run)
    cfg = {"game_id": state["game_id"], "solvers": {
        "day_backup": ["backup"], "day_main": ["main"], "day_cover": ["cover"]}}
    deadline = time.monotonic() + 2
    sol.solve_phase(cfg, state, json.dumps(state).encode(), root / "answer", deadline, memory)
    assert calls[0] == ("day_backup", deadline)
    assert set(calls[1:]) == {("day_main", deadline), ("day_cover", deadline)}


def test_adapter_memory_directory_uses_shared_precedence(local_room, monkeypatch):
    root, memory = local_room
    module = adapter()
    assert module.shared_memory_directory(memory) == memory
    assert module.shared_memory_directory() == root.parent / "env-memory"
    monkeypatch.delenv("HEX_ROOM_MEMORY")
    assert module.shared_memory_directory() == root / "memory"


@pytest.mark.parametrize("bad", ["json", "version", "game_id", "record"])
def test_invalid_shared_log_is_ignored(local_room, bad):
    _, memory = local_room
    state = state_for()
    record(memory, state, 0, [10])
    path = gamelog.game_log_path(memory, state["game_id"])
    data = json.loads(path.read_text())
    if bad == "json":
        path.write_text("{broken", encoding="utf-8")
    else:
        if bad == "version":
            data["version"] = 99
        elif bad == "game_id":
            data["game_id"] = "another-synthetic-game"
        else:
            data["days"]["0"]["road_stay"] = {"63": "eight"}
        path.write_text(json.dumps(data), encoding="utf-8")
    assert gamelog.prior_days(memory, state["game_id"], 3) == {}
    assert adapter().memory_inputs({}, 3, [], memory_dir=memory, game_id=state["game_id"]) == (
        set(), None, None, "nomatch")


def test_adapter_nomatch_unions_prior_brands_and_exact_recent_history(local_room):
    _, memory = local_room
    state = state_for()
    for day, brands, traffic in ((0, [1], {63: 2}), (1, [2], {63: 3}), (2, [3], {63: 4}),
                                 (3, [99], {63: 99}), (4, [100], {63: 100})):
        record(memory, state, day, brands, traffic)
    module = adapter()
    expected = ({1, 2, 3}, [{"63": 3}, {"63": 4}], None, "nomatch→gamelog")
    assert module.memory_inputs({}, 3, [], memory_dir=memory, game_id=state["game_id"]) == expected
    mismatch = {"days": {"2": {"candidates": [{"end_agents": [[0, 1, 2]]}]}}}
    assert module.memory_inputs(mismatch, 3, [[0, 9, 2]], memory_dir=memory,
                                game_id=state["game_id"]) == expected
    assert set(gamelog.prior_days(memory, state["game_id"], 3)) == {0, 1, 2}


def test_adapter_older_brands_do_not_become_recent_history(local_room):
    _, memory = local_room
    state = state_for()
    record(memory, state, 0, [7], {63: 2})
    module = adapter()
    assert module.memory_inputs({}, 4, [], memory_dir=memory, game_id=state["game_id"]) == (
        {7}, None, None, "nomatch→gamelog")
    record(memory, state, 2, [8], {})
    assert module.memory_inputs({}, 4, [], memory_dir=memory, game_id=state["game_id"]) == (
        {7, 8}, [{}, {}], None, "nomatch→gamelog")


def test_matching_adapter_memory_and_day_zero_ignore_shared_log(local_room):
    _, memory = local_room
    state = state_for()
    record(memory, state, 0, [999], {63: 99})
    agents = [[0, 0, 20], [0, 32, 20], [1, 63, 0]]
    mem = {"days": {"0": {"base": {"brands": [1], "history": []}, "candidates": [
        {"end_agents": agents, "brands": [2], "traffic": {"63": 3},
         "continuation": {"day": 1}, "tier": 0}]}}}
    module = adapter()
    assert module.memory_inputs(mem, 1, agents, memory_dir=memory, game_id=state["game_id"]) == (
        {1, 2}, [{"63": 3}], {"day": 1}, "matched")
    assert module.memory_inputs(mem, 0, agents, memory_dir=memory, game_id=state["game_id"]) == (
        set(), [], None, "day0")


@pytest.mark.parametrize(("status", "duration"), [(0, 1), (1, 2), (2, 4)])
def test_package_traffic_matches_core_per_step_road_stay(status, duration):
    # Run in isolation: importing the bundled package must not pollute other tests.
    script = r'''
import json, sys
from collections import Counter
from hexudon_cli.core.day import Board as CoreBoard, DayState, simulate_day as core_simulate
sys.path.insert(0, sys.argv[1])
from hexudon.models import Agent, Board, Kind
from hexudon.simulator import simulate_day, next_roads
status, duration = int(sys.argv[2]), int(sys.argv[3])
cells = [0] * 64
cells[0] = cells[9] = 1
board = Board(8, 8, cells, {}, [], 20, [8], 4, 8, 2)
agents = [Agent(Kind.PATROL, 0, 20), Agent(Kind.REFUEL, 0, 0), Agent(Kind.PATROL, 9, 20)]
actions = [[-2, 2, -(6-duration)], [-8], [2, -(8-duration)]]
result = simulate_day(board, agents, {0: status, 9: status}, actions, 8)
core = core_simulate(CoreBoard(8, 8, tuple(cells), (), 20, (8,)),
    DayState(1, 8, (0,0,9), (20,0,20), (0,1,0), {0: ('smooth','congested','jammed')[status], 9: ('smooth','congested','jammed')[status]}), actions)
assert dict(result.traffic) == core['road_stay'] == {0: 10+duration, 9: duration}
history = [Counter({0: 2}), Counter(core['road_stay'])]
expected = {p: 2 if (history[0][p]+history[1][p])/2 >= 8 else 1 if (history[0][p]+history[1][p])/2 >= 4 else 0 for p in (0,9)}
assert next_roads(board, history) == expected
'''
    result = subprocess.run([sys.executable, "-c", script, str(ROOT / "room/solver/tiepsuc"),
                             str(status), str(duration)], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
