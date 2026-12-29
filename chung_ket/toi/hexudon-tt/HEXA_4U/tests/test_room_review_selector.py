"""Synthetic regressions for final selection, bounded drains, and shared memory."""
from __future__ import annotations

import io
import json
from types import SimpleNamespace
import threading
import time

import pytest

from test_room_select import candidate, fake_solver, local_room, state_for
from room import gamelog, send, sol


def replay_summary(state, body):
    ok, reason, summary = send.validate_body({"game_id": state["game_id"]}, state, body)
    assert ok, reason
    return summary


def test_finish_recovers_failed_callback_and_retries_publish(local_room, monkeypatch, capsys):
    root, memory = local_room
    answers = root / "answer"
    answers.mkdir()
    state = state_for()
    selector = sol.Selector(answers, state, memory)
    main, cover = candidate(state, east=1), candidate(state, east=2)
    selector.accept("main", main, replay_summary(state, main))
    original_write = sol.atomic_write_json
    attempts = []

    def flaky_write(path, body):
        attempts.append(body)
        if len(attempts) <= 3:
            raise OSError("synthetic sharing violation")
        original_write(path, body)

    monkeypatch.setattr(sol, "atomic_write_json", flaky_write)
    sleeps = []
    monkeypatch.setattr(sol.time, "sleep", sleeps.append)
    with pytest.raises(OSError):
        selector.accept("cover", cover, replay_summary(state, cover))
    selector.finish()
    assert len(attempts) == 4  # callback failure, then three reconciliation attempts
    assert sleeps == [0.1, 0.1]
    assert json.loads((answers / "answer.json").read_text()) == cover
    assert selector.winner == "cover"
    assert gamelog.prior_days(memory, state["game_id"], 1)[0]["source"] == "cover"
    assert "reconciliation ok" in capsys.readouterr().out


@pytest.mark.parametrize("damage", ["missing", "invalid", "different"])
def test_finish_repairs_answer_even_when_winner_did_not_change(local_room, damage, capsys):
    root, memory = local_room
    answers = root / "answer"
    answers.mkdir()
    state = state_for()
    body = candidate(state, east=1)
    selector = sol.Selector(answers, state, memory)
    selector.accept("main", body, replay_summary(state, body))
    path = answers / "answer.json"
    if damage == "missing":
        path.unlink()
    else:
        path.write_text("{broken" if damage == "invalid" else json.dumps(candidate(state)))
    selector.finish()
    assert json.loads(path.read_text()) == body
    assert "reconciliation ok" in capsys.readouterr().out


def test_finish_reports_exhausted_five_attempts(local_room, monkeypatch, capsys):
    root, memory = local_room
    state = state_for()
    selector = sol.Selector(root, state, memory)
    body = candidate(state)
    selector.latest["main"] = body, replay_summary(state, body)
    attempts, sleeps = [], []

    def fail(*args):
        attempts.append(args)
        raise OSError("synthetic unavailable answer")

    monkeypatch.setattr(sol, "atomic_write_json", fail)
    monkeypatch.setattr(sol.time, "sleep", sleeps.append)
    selector.finish()
    assert len(attempts) == 5
    assert sleeps == [0.1] * 4
    assert "reconciliation failed" in capsys.readouterr().out


def test_exited_solver_with_open_descendant_pipe_has_bounded_drain(local_room, monkeypatch):
    root, memory = local_room
    state = state_for()
    body = candidate(state, east=1)
    killed = threading.Event()
    calls = []

    class HeldPipe:
        def __init__(self):
            self.first = True

        def readline(self, limit):
            if self.first:
                self.first = False
                return json.dumps(body).encode() + b"\n"
            killed.wait(3)
            return b""

    proc = SimpleNamespace(stdin=io.BytesIO(), stdout=HeldPipe(), poll=lambda: 0, returncode=0)
    monkeypatch.setattr(sol.subprocess, "Popen", lambda *args, **kwargs: proc)

    def kill_tree(received):
        assert received is proc
        calls.append(received)
        killed.set()

    monkeypatch.setattr(sol, "_kill_tree", kill_tree)
    target = root / "latest.json"
    started = time.monotonic()
    sol._run_one("day_main", ["synthetic-solver"], target, b"{}", started + 0.05,
                 {"game_id": state["game_id"]}, state, memory_dir=memory)
    assert time.monotonic() - started < 1.5
    assert len(calls) == 1
    assert json.loads(target.read_text()) == body


@pytest.mark.parametrize("platform", ["nt", "posix"])
def test_kill_tree_attempts_descendants_after_parent_exit(monkeypatch, platform):
    calls = []
    proc = SimpleNamespace(pid=43210, poll=lambda: 0, kill=lambda: calls.append("kill"),
                           wait=lambda **kwargs: calls.append("wait"))
    monkeypatch.setattr(sol, "os", SimpleNamespace(
        name=platform, killpg=lambda pid, sig: calls.append((pid, sig))))
    monkeypatch.setattr(sol.subprocess, "run", lambda command, **kwargs: calls.append(command))
    monkeypatch.setattr(sol, "signal", SimpleNamespace(SIGKILL=9))
    sol._kill_tree(proc)
    expected = ["taskkill", "/F", "/T", "/PID", "43210"] if platform == "nt" else (43210, 9)
    assert expected in calls
    assert "wait" in calls


def test_relative_env_memory_resolves_against_room(local_room, monkeypatch, tmp_path):
    root, _ = local_room
    monkeypatch.setenv("HEX_ROOM_MEMORY", "shared-history")
    monkeypatch.chdir(tmp_path)
    assert gamelog.memory_directory() == (root / "shared-history").resolve()
    assert gamelog.memory_directory("explicit-history") == (tmp_path / "explicit-history").resolve()


def test_run_one_passes_absolute_selected_memory_to_subprocess(local_room):
    root, memory = local_room
    state = state_for()
    marker = root / "child-memory.json"
    command = fake_solver(root, "memory_env", [candidate(state)],
                          f"import os\npathlib.Path({str(marker)!r}).write_text(json.dumps(os.environ['HEX_ROOM_MEMORY']))\n")
    sol._run_one("day_main", command, root / "result.json", json.dumps(state).encode(),
                 time.monotonic() + 3, {"game_id": state["game_id"]}, state, memory_dir=memory)
    assert json.loads(marker.read_text()) == str(memory.resolve())


def test_solve_phase_passes_one_absolute_memory_to_all_solvers(local_room, monkeypatch):
    root, memory = local_room
    state = state_for()
    calls = []

    def fake_run(key, *args, **kwargs):
        calls.append((key, kwargs["memory_dir"]))

    monkeypatch.setattr(sol, "_run_one", fake_run)
    cfg = {"game_id": state["game_id"], "solvers": {
        "day_backup": ["backup"], "day_main": ["main"], "day_cover": ["cover"]}}
    sol.solve_phase(cfg, state, b"{}", root / "answer", time.monotonic() + 1, memory)
    assert set(calls) == {(name, memory.resolve()) for name in ("day_backup", "day_main", "day_cover")}
