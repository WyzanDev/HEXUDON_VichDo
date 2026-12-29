"""Review regressions use synthetic snapshots and isolated temporary history only."""
import json

import pytest

from test_room_select import adapter, candidate, record, state_for
from test_room_tools import question, write_question
from room import gamelog, send
from tools import room_e2e


@pytest.mark.parametrize("filename,source", [("answer.json", "cover"), ("backup.json", "backup")])
@pytest.mark.parametrize("result,expected,code", [
    ({"status": 200}, "ok", 0),
    ({"status": None, "sent_unknown": True}, "unknown", 4),
    ({"status": 422, "data": {"detail": "synthetic rejection"}}, "rejected", 3),
])
def test_send_records_exact_posted_body_and_outcome(tmp_path, monkeypatch, filename, source,
                                                   result, expected, code):
    state = state_for()
    cfg = {"game_id": state["game_id"]}
    answers = tmp_path / "answer"
    answers.mkdir()
    memory = tmp_path / "memory"
    monkeypatch.setenv("HEX_ROOM_MEMORY", str(memory))
    monkeypatch.setattr(send, "room_dir", lambda: tmp_path)
    monkeypatch.setattr(send, "load_state", lambda: state)
    monkeypatch.setattr(send, "http_get", lambda *_: {"ok": True, "status": 200, "data": {"day": 0}})
    body = candidate(state, east=1)
    (answers / filename).write_text(json.dumps(body), encoding="utf-8")
    record(memory, state, 0, [10, 20], {"63": 99}, "cover")
    posts = []

    def post(_cfg, _resource, posted):
        posts.append(posted)
        # The selected file can change after the POST. History must describe the sent object.
        (answers / filename).write_text(json.dumps(candidate(state, east=2)), encoding="utf-8")
        return result

    monkeypatch.setattr(send, "http_post", post)
    assert send.run_send(cfg) == code
    assert posts == [body]
    entry = gamelog.load_game_log(memory, state["game_id"])["days"]["0"]
    assert entry["source"] == source
    assert entry["sent"] == expected
    assert entry["brands"] == [10]
    assert entry["road_stay"] == {"63": 8}
    assert entry["end_agents"][0] == [0, 1, 19]
    assert bool(gamelog.prior_days(memory, state["game_id"], 1)) == (expected != "rejected")


def test_send_posts_the_validated_object_after_file_changes(tmp_path, monkeypatch):
    state = state_for()
    cfg = {"game_id": state["game_id"]}
    answers = tmp_path / "answer"
    answers.mkdir()
    path = answers / "answer.json"
    body = candidate(state, east=1)
    path.write_text(json.dumps(body), encoding="utf-8")
    monkeypatch.setenv("HEX_ROOM_MEMORY", str(tmp_path / "memory"))
    monkeypatch.setattr(send, "room_dir", lambda: tmp_path)
    monkeypatch.setattr(send, "load_state", lambda: state)
    monkeypatch.setattr(send, "http_get", lambda *_: {"ok": True, "status": 200, "data": {"day": 0}})
    original = send.validate_body

    def validate(cfg, state, candidate_body):
        outcome = original(cfg, state, candidate_body)
        path.write_text(json.dumps({"invalid": True}), encoding="utf-8")
        return outcome

    monkeypatch.setattr(send, "validate_body", validate)
    posts = []
    monkeypatch.setattr(send, "http_post", lambda _cfg, _resource, posted: posts.append(posted) or {"status": 200})
    assert send.run_send(cfg) == 0
    assert posts == [body]


def test_send_logging_failure_preserves_output_and_exit(tmp_path, monkeypatch, capsys):
    state = state_for()
    cfg = {"game_id": state["game_id"]}
    (tmp_path / "answer").mkdir()
    (tmp_path / "answer/answer.json").write_text(json.dumps(candidate(state)), encoding="utf-8")
    monkeypatch.setenv("HEX_ROOM_MEMORY", str(tmp_path / "memory"))
    monkeypatch.setattr(send, "room_dir", lambda: tmp_path)
    monkeypatch.setattr(send, "load_state", lambda: state)
    monkeypatch.setattr(send, "http_get", lambda *_: {"ok": True, "status": 200, "data": {"day": 0}})
    monkeypatch.setattr(send, "http_post", lambda *_: {"status": 200})

    def fail(*_args, **_kwargs):
        raise OSError("synthetic log failure")

    monkeypatch.setattr(gamelog, "record_day", fail)
    assert send.run_send(cfg) == 0
    assert capsys.readouterr().out == (
        "answer.json: hợp lệ · brands 0 · servings 0\n"
        "Đã gửi answer.json (ngày 0) · OK\n")


def test_pending_old_unknown_and_rejected_history(tmp_path):
    state = state_for()
    for day in range(4):
        record(tmp_path, state, day, [day])
    path = gamelog.game_log_path(tmp_path, state["game_id"])
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["days"]["0"]["sent"] == "pending"
    del data["days"]["0"]["sent"]
    data["days"]["1"]["sent"] = "unknown"
    data["days"]["2"]["sent"] = "rejected"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert set(gamelog.prior_days(tmp_path, state["game_id"], 4)) == {0, 1, 3}
    assert adapter().memory_inputs({}, 4, [], memory_dir=tmp_path, game_id=state["game_id"])[0] == {0, 1, 3}


@pytest.mark.parametrize("source", ["cover", "backup"])
def test_matching_memory_uses_non_main_observations_and_keeps_continuation(tmp_path, source):
    state = state_for()
    record(tmp_path, state, 0, [7], {"63": 1})
    record(tmp_path, state, 1, [8], {"63": 5}, source)
    agents = [[0, 1, 10], [1, 63, 0]]
    continuation = {"day": 2, "actions": []}
    mem = {"days": {"1": {"base": {"brands": [99], "history": [{"1": 8}]}, "candidates": [
        {"end_agents": agents, "brands": [100], "traffic": {"2": 7}, "continuation": continuation}]}}}
    assert adapter().memory_inputs(mem, 2, agents, memory_dir=tmp_path, game_id=state["game_id"]) == (
        {7, 8}, [{"63": 1}, {"63": 5}], continuation, "matched+gamelog")


@pytest.mark.parametrize("day,records,expected", [
    (1, {0: {"63": 1}}, [{"63": 1}]),
    (3, {1: {"63": 1}}, [{"63": 1}, {}]),
    (3, {2: {"63": 2}}, [{}, {"63": 2}]),
    (3, {0: {"63": 9}}, None),
])
def test_gamelog_history_keeps_day_slots(tmp_path, day, records, expected):
    state = state_for()
    for past, traffic in records.items():
        record(tmp_path, state, past, [past], traffic)
    assert adapter().memory_inputs({}, day, [], memory_dir=tmp_path, game_id=state["game_id"])[1] == expected


@pytest.mark.parametrize("script", ["tiepsuc.py", "cover.py"])
def test_e2e_replaces_all_explicit_memory_options(tmp_path, script):
    command = ["python", f"solver/{script}", "day", "--memory", "private-a",
               "--seconds", "1", "--memory=private-b"]
    assert room_e2e.isolated_command(command, tmp_path) == [
        "python", f"solver/{script}", "day", "--seconds", "1", "--memory", str(tmp_path)]


def test_e2e_overwrites_stale_selection_with_executed_backup(tmp_path, monkeypatch):
    path = write_question(tmp_path, question(days=(4,), road=False))
    observed = []
    original = gamelog.record_day

    def remember(memory, game_id, day, source, summary, agents, **kwargs):
        original(memory, game_id, day, source, summary, agents, **kwargs)
        observed.append(gamelog.load_game_log(memory, game_id)["days"][str(day)])

    monkeypatch.setattr(gamelog, "record_day", remember)

    def fake_phase(cfg, state, directory, memory, _seconds):
        directory.mkdir()
        game_id = cfg["game_id"]
        losing = {"game_id": game_id, "day": 0, "actions": [[2, -2], [-4], [-4]]}
        ok, _, summary = send.validate_body(cfg, state, losing)
        assert ok
        agents = state["responses"]["day"]["data"]["agents"]
        gamelog.record_day(memory, game_id, 0, "cover", summary, agents)
        (directory / "answer.json").write_text('{"invalid":true}', encoding="utf-8")
        actual = {"game_id": game_id, "day": 0, "actions": [[-4], [-4], [-4]]}
        (directory / "backup.json").write_text(json.dumps(actual), encoding="utf-8")
        return ""

    monkeypatch.setattr(room_e2e, "run_phase", fake_phase)
    result = room_e2e.run_game(path, 1, [], [], [], "[0,0,0]", 0)
    assert result["chosen"] == {"main": 0, "cover": 0, "backup": 1}
    assert observed[-1]["sent"] == "ok"
    assert observed[-1]["source"] == "backup"
    assert observed[-1]["brands"] == []
