"""Driver selection uses synthetic replayed plans and isolated history only."""
import json
import time

import pytest

from test_room_select import candidate, fake_solver, load_answer, local_room, record, state_for
from test_room_tools import question, write_question
from room import gamelog, send, sol
from room.common import atomic_write_json
from tools import room_e2e


def run_day(local_room, monkeypatch, state, *, config=None, full=False):
    root, memory = local_room
    day = state["responses"]["day"]["data"]["day"]
    answers = root / f"day-{day}"
    bodies = {
        "main": candidate(state, east=2 if full else 0, south_east=1 if full else 0),
        "cover": candidate(state, east=2 if full else 0, south_east=1 if full else 0,
                           split_wait=True),
    }
    started = []

    def fake_run(key, cmd, target, raw, deadline, cfg, snapshot, on_accept=None, **kwargs):
        if not cmd:
            return
        started.append(key)
        body = bodies[key.removeprefix("day_")]
        ok, reason, summary = send.validate_body(cfg, snapshot, body)
        assert ok, reason
        atomic_write_json(target, body)
        on_accept(body, summary)

    monkeypatch.setattr(sol, "_run_one", fake_run)
    cfg = {"game_id": state["game_id"], "solvers": {
        "day_main": ["synthetic-main"], "day_cover": ["synthetic-cover"]}, **(config or {})}
    sol.solve_phase(cfg, state, json.dumps(state).encode(), answers,
                    time.monotonic() + 5, memory)
    entry = gamelog.load_game_log(memory, state["game_id"])["days"][str(day)]
    assert load_answer(answers) == bodies[entry["source"]]
    assert set(started) == ({"day_cover"} if entry.get("driver") == "cover" else
                            {"day_main", "day_cover"} if cfg["solvers"].get("day_cover") else
                            {"day_main"})
    return entry


def accept(selector, source, body):
    ok, reason, summary = send.validate_body({"game_id": selector.state["game_id"]},
                                            selector.state, body)
    assert ok, reason
    selector.accept(source, body, summary)


def test_auto_main_with_full_legacy_prior_days(local_room, monkeypatch, capsys):
    state = state_for(day=2)
    # A cover winner alone does not switch the driver; legacy records remain usable.
    for day in range(2):
        record(local_room[1], state, day, [10, 20, 30], source="cover")
    entry = run_day(local_room, monkeypatch, state)
    assert entry["driver"] == entry["source"] == "main"
    output = capsys.readouterr().out
    assert output.splitlines()[0] == "người lái: main"
    assert output.count("người lái:") == 2  # startup and final summary
    assert "người lái: main" in output.split("chọn cuối:")[1]


def test_auto_switches_at_first_short_day_and_persists_recorded_driver(local_room, monkeypatch, capsys):
    state = state_for(day=3)
    monkeypatch.setattr(sol.os, "cpu_count", lambda: 32)
    # Deliberately insert out of order so the reason must use the earliest day.
    for day, brands in ((2, [10]), (0, [10, 20, 30]), (1, [10, 20])):
        record(local_room[1], state, day, brands)
    entry = run_day(local_room, monkeypatch, state, full=True)
    assert entry["driver"] == entry["source"] == "cover"
    assert entry["brands"] == [10, 20, 30]
    assert capsys.readouterr().out.splitlines()[0] == "người lái: cover (ngày 2 thiếu brand) · chỉ chạy cover, 12 luồng"

    # Isolate persistence via driver rather than relying on the original short days.
    for day in (1, 2):
        record(local_room[1], state, day, [10, 20, 30])
    entry = run_day(local_room, monkeypatch, state_for(day=4), full=True)
    assert entry["driver"] == entry["source"] == "cover"
    assert capsys.readouterr().out.splitlines()[0] == "người lái: cover (ngày 4 lái cover) · chỉ chạy cover, 12 luồng"


@pytest.mark.parametrize("brands,expected", [([10, 20, 30, 70, 80], "main"),
                                             ([10, 20, 30, 70], "cover")])
def test_full_brands_counts_distinct_positive_stock_with_fallback(local_room, brands, expected):
    root, memory = local_room
    state = state_for(day=1)
    state["responses"]["config"]["data"]["spots"].extend([
        {"pos": 4, "brand": 10, "stocks": 2},
        {"pos": 5, "brand": 40, "stocks": 0},
        {"pos": 6, "brand": 50, "stock": 0},
        {"pos": 7, "brand": 60, "stocks": 0, "stock": 9},
        {"pos": 8, "brand": 70, "stock": 1},
        {"pos": 9, "brand": 80},
        {"pos": 10, "brand": 90, "stocks": -1},
    ])
    record(memory, state, 0, brands)
    assert sol.Selector(root, state, memory).driver == expected


@pytest.mark.parametrize("order", [("main", "cover"), ("cover", "main")])
def test_main_driver_wins_ties_in_either_arrival_order(local_room, order):
    root, memory = local_room
    state = state_for()
    selector = sol.Selector(root, state, memory, select_mode="main")
    bodies = {"main": candidate(state), "cover": candidate(state, split_wait=True)}
    for source in order:
        accept(selector, source, bodies[source])
    selector.finish()
    assert selector.winner == "main"
    assert load_answer(root) == bodies["main"]


@pytest.mark.parametrize("main_moves,cover_moves,prior,winner", [
    ((2, 0), (1, 0), [10, 20, 30], "main"),  # more brands with equal new brands
    ((0, 1), (2, 0), [10, 20], "main"),      # one new brand beats two old brands
    ((2, 0), (0, 1), [10, 20], "cover"),     # more total cannot beat more new
    ((1, 0), (2, 0), [10, 20, 30], "cover"),
])
def test_main_driver_only_loses_to_strictly_greater_key(local_room, main_moves, cover_moves,
                                                       prior, winner):
    root, memory = local_room
    state = state_for(day=1)
    record(memory, state, 0, prior)
    selector = sol.Selector(root, state, memory, select_mode="main")
    for source, moves in (("cover", cover_moves), ("main", main_moves)):
        accept(selector, source, candidate(state, east=moves[0], south_east=moves[1]))
    assert selector.winner == winner
    entry = gamelog.load_game_log(memory, state["game_id"])["days"]["1"]
    assert entry["driver"] == "main"
    assert entry["source"] == winner


def test_cover_wins_when_main_driver_has_no_candidate(local_room):
    root, memory = local_room
    state = state_for()
    selector = sol.Selector(root, state, memory, select_mode="main")
    accept(selector, "cover", candidate(state))
    selector.finish()
    assert selector.winner == "cover"


@pytest.mark.parametrize("mode", ["main", "cover"])
def test_forced_modes_override_history(local_room, monkeypatch, capsys, mode):
    state = state_for(day=1)
    monkeypatch.setattr(sol.os, "cpu_count", lambda: 32)
    if mode == "main":
        record(local_room[1], state, 0, [10])
        path = gamelog.game_log_path(local_room[1], state["game_id"])
        data = json.loads(path.read_text(encoding="utf-8"))
        data["days"]["0"]["driver"] = "cover"
        atomic_write_json(path, data)
    entry = run_day(local_room, monkeypatch, state, config={"select_mode": mode})
    assert entry["driver"] == entry["source"] == mode
    suffix = " · chỉ chạy cover, 12 luồng" if mode == "cover" else ""
    assert capsys.readouterr().out.splitlines()[0] == f"người lái: {mode} (cấu hình){suffix}"


def test_rejected_current_and_future_records_do_not_switch(local_room, monkeypatch, capsys):
    state = state_for(day=1)
    for day in range(3):
        record(local_room[1], state, day, [])
    path = gamelog.game_log_path(local_room[1], state["game_id"])
    data = json.loads(path.read_text(encoding="utf-8"))
    for entry in data["days"].values():
        entry["driver"] = "cover"
    data["days"]["0"]["sent"] = "rejected"
    atomic_write_json(path, data)
    entry = run_day(local_room, monkeypatch, state)
    assert entry["driver"] == entry["source"] == "main"
    assert capsys.readouterr().out.splitlines()[0] == "người lái: main"


@pytest.mark.parametrize("bad_mode", ["invalid", "COVER", None, [], {}])
@pytest.mark.parametrize("short_prior", [False, True])
def test_invalid_mode_warns_once_and_uses_auto(local_room, monkeypatch, capsys, bad_mode, short_prior):
    state = state_for(day=1)
    record(local_room[1], state, 0, [10] if short_prior else [10, 20, 30])
    entry = run_day(local_room, monkeypatch, state, config={"select_mode": bad_mode})
    assert entry["driver"] == entry["source"] == ("cover" if short_prior else "main")
    lines = capsys.readouterr().out.splitlines()
    warnings = [line for line in lines if "select_mode" in line]
    assert len(warnings) == 1
    assert "auto" in warnings[0]


def test_without_cover_select_mode_has_no_effect(local_room, monkeypatch, capsys):
    state = state_for()
    entry = run_day(local_room, monkeypatch, state,
                    config={"select_mode": "invalid", "solvers": {"day_main": ["synthetic-main"]}})
    assert entry["source"] == "main"
    assert "driver" not in entry
    output = capsys.readouterr().out
    assert "người lái" not in output
    assert "select_mode" not in output


@pytest.mark.parametrize("mode,day,short_prior,main_runs", [
    ("auto", 0, False, True),
    ("auto", 1, False, True),
    ("auto", 1, True, False),
    ("main", 1, True, True),
    ("cover", 0, False, False),
    ("cover", 1, False, False),
])
def test_driver_controls_subprocesses_and_cover_environment(
        local_room, monkeypatch, mode, day, short_prior, main_runs):
    root, memory = local_room
    state = state_for(day=day)
    if day:
        record(memory, state, 0, [10] if short_prior else [10, 20, 30])
    monkeypatch.setenv("HEX_COVER_THREADS", "5")
    monkeypatch.setenv("ROOM_SYNTHETIC_INHERITED", "inherited")

    def script(source, body):
        # The main marker proves no main process starts, even if its plan scores higher.
        return fake_solver(root, source, [body],
            "import os\n"
            f"pathlib.Path({source + '.env'!r}).write_text(json.dumps({{"
            "'threads': os.environ.get('HEX_COVER_THREADS'), "
            "'memory': os.environ.get('HEX_ROOM_MEMORY'), "
            "'inherited': os.environ.get('ROOM_SYNTHETIC_INHERITED')}))\n")

    main = candidate(state, east=2, south_east=1)
    cover = candidate(state, east=1)
    cfg = {"game_id": state["game_id"], "select_mode": mode, "cover_threads_alone": 12,
           "solvers": {"day_backup": script("backup", candidate(state)),
                       "day_main": script("main", main), "day_cover": script("cover", cover)}}
    answers = root / "answers"
    sol.solve_phase(cfg, state, json.dumps(state).encode(), answers,
                    time.monotonic() + 5, memory)
    assert (root / "main.env").exists() == main_runs
    assert (answers / "main.json").exists() == main_runs
    assert load_answer(answers) == (main if main_runs else cover)
    assert json.loads((answers / "cover.json").read_text()) == cover
    for source in (("main", "cover", "backup") if main_runs else ("cover", "backup")):
        environment = json.loads((root / f"{source}.env").read_text())
        assert environment == {"threads": "12" if source == "cover" and not main_runs else "5",
                               "memory": str(memory.resolve()), "inherited": "inherited"}
    assert sol.os.environ["HEX_COVER_THREADS"] == "5"
    entry = gamelog.load_game_log(memory, state["game_id"])["days"][str(day)]
    assert entry["source"] == entry["driver"] == ("main" if main_runs else "cover")


@pytest.mark.parametrize("configured,cpu,expected", [
    (12, 8, 12), (1, 32, 1), (None, 32, 12), (0, 16, 6), (-2, 8, 3),
    ("12", 8, 3), (2.5, 8, 3), (True, 32, 12), (False, 32, 12),
    ([], 8, 3), ({}, 8, 3), (None, None, 1), (None, 1, 1), (None, 0, 1),
])
def test_cover_threads_alone_override_and_default(local_room, monkeypatch, capsys,
                                                configured, cpu, expected):
    root, memory = local_room
    state = state_for()
    calls = {}

    def fake_run(key, *args, **kwargs):
        calls[key] = kwargs.get("extra_env")

    monkeypatch.setattr(sol, "_run_one", fake_run)
    monkeypatch.setattr(sol.os, "cpu_count", lambda: cpu)
    cfg = {"select_mode": "cover", "cover_threads_alone": configured,
           "solvers": {"day_main": ["main"], "day_cover": ["cover"]}}
    sol.solve_phase(cfg, state, b"{}", root / "answers", time.monotonic() + 5, memory)
    assert calls == {"day_backup": None, "day_cover": {"HEX_COVER_THREADS": str(expected)}}
    assert capsys.readouterr().out.splitlines()[0] == (
        f"người lái: cover (cấu hình) · chỉ chạy cover, {expected} luồng")


def test_cover_alone_without_valid_candidate_keeps_backup(local_room):
    root, memory = local_room
    state = state_for()
    invalid = candidate(state)
    invalid["actions"][0] = [99]
    body = candidate(state, east=1)
    cfg = {"game_id": state["game_id"], "select_mode": "cover", "solvers": {
        "day_backup": fake_solver(root, "backup", [body]),
        "day_main": fake_solver(root, "main", [candidate(state, east=2)],
                                "pathlib.Path('main-started').touch()\n"),
        "day_cover": fake_solver(root, "cover", [invalid])}}
    answers = root / "answers"
    sol.solve_phase(cfg, state, json.dumps(state).encode(), answers,
                    time.monotonic() + 5, memory)
    assert not (root / "main-started").exists()
    assert not (answers / "answer.json").exists()
    assert not (answers / "cover.json").exists()
    assert json.loads((answers / "backup.json").read_text()) == body
    assert gamelog.prior_days(memory, state["game_id"], 1)[0]["source"] == "backup"


@pytest.mark.parametrize("filename", ["answer.json", "backup.json"])
@pytest.mark.parametrize("sent", ["ok", "unknown", "rejected"])
def test_send_overwrite_preserves_driver(local_room, filename, sent):
    root, memory = local_room
    state = state_for()
    selector = sol.Selector(root, state, memory, select_mode="cover")
    accept(selector, "cover", candidate(state, east=2))
    body = candidate(state, east=1)
    send.record_sent_day({"game_id": state["game_id"]}, state, body, filename, sent, memory)
    entry = gamelog.load_game_log(memory, state["game_id"])["days"]["0"]
    assert entry["driver"] == "cover"
    assert entry["source"] == ("backup" if filename == "backup.json" else "cover")
    assert entry["sent"] == sent
    assert entry["brands"] == [10]


def test_e2e_overwrite_preserves_driver(tmp_path, monkeypatch):
    path = write_question(tmp_path, question(days=(4,), road=False))
    original = send.record_sent_day
    observed = []

    def fake_phase(cfg, state, directory, memory, seconds):
        directory.mkdir()
        body = {"game_id": cfg["game_id"], "day": 0, "actions": [[-4], [-4], [-4]]}
        selector = sol.Selector(directory, state, memory, select_mode="cover")
        accept(selector, "cover", body)
        return ""

    def capture_sent(*args, **kwargs):
        original(*args, **kwargs)
        cfg, state, body, filename, sent, memory = args
        observed.append(gamelog.load_game_log(memory, cfg["game_id"])["days"][str(body["day"])])

    monkeypatch.setattr(room_e2e, "run_phase", fake_phase)
    monkeypatch.setattr(send, "record_sent_day", capture_sent)
    room_e2e.run_game(path, 1, [], [], [], "[0,0,0]", 0)
    assert observed[-1]["driver"] == "cover"
    assert observed[-1]["source"] == "cover"
    assert observed[-1]["sent"] == "ok"
