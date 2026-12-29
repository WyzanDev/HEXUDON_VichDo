from __future__ import annotations

import json
import builtins
import os
import sys
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from hexudon_cli import cli as backend
from hexudon_cli.errors import CliError
from hexudon_cli.ledger import Ledger
from hexudon_cli.profiles import Profiles
from hexudon_cli.runner import practice
from hexudon_cli.runner.process import ProcessFailure
from hexudon_cli import lean_cli


def _token(path, value="synthetic-test-token"):
    path.write_text(value, encoding="utf-8")
    return path


def _args(config, target, game="practice-1", token_file=None, **extra):
    values = {"config": config, "target": target, "game": game,
              "token_file": token_file, "timeout": 1.0, "yes": True,
              "solver": None, "types": "0,0,0", "run_timeout": 10.0,
              "max_days": 4}
    values.update(extra)
    return SimpleNamespace(**values)


def _snapshot(*, mode=True, phase="open", day=0, composite="practice-1:71", total_days=2):
    day_response = {"ok": True, "status": 200, "data": {"day": day}}
    if day is None:
        day_response = {"ok": False, "status": 409, "data": {"detail": "not open"}}
    return {
        "responses": {
            "config": {"ok": True, "status": 200,
                       "data": {"phase": phase, "daySteps": [16] * total_days}},
            "board": {"ok": True, "status": 200,
                      "data": {"is_practice": mode, "game_id": composite}},
            "day": day_response,
            "state": {"ok": True, "status": 200, "data": {"status": phase}},
        },
        "complete_for_submit": day is not None,
    }


def _create_profile(config, token_file, *, url="https://practice.example", game="saved-game"):
    profiles = Profiles(config)
    profiles.add("practice", {"base_url": url, "mode": "practice", "game_id": game})
    profiles.auth("practice", token_file=token_file)
    return profiles


class _SyntheticBtcService:
    """BTC-shaped loopback endpoint for transport/replay/ledger integration tests."""
    def __init__(self, *, drop_first=False):
        self.lock = threading.Lock()
        self.state = {"day": 0, "posts": [], "drop_first": drop_first, "dropped": False}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args): pass

            def _json(self, status, value):
                body = json.dumps(value, separators=(",", ":")).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path = urlsplit(self.path).path
                if self.headers.get("Authorization") != "Bearer btc-test-token":
                    return self._json(401, {"error": "unauthorized"})
                with outer.lock:
                    day = outer.state["day"]
                if path == "/api/game/config":
                    return self._json(200, {"agentCount": 3,
                                            "phase": "finished" if day >= 2 else "running",
                                            "daySteps": [1, 1]})
                if path == "/api/game/board":
                    return self._json(200, {"height": 8, "width": 8, "cells": [0] * 64,
                                            "spots": [{"brand": 1, "pos": 63, "stocks": 10}],
                                            "fuelLimit": 6, "daySteps": [1, 1],
                                            "is_practice": True, "game_id": "btc-run-uuid:54",
                                            "team_id": 54})
                if path == "/api/game/day":
                    if day >= 2:
                        return self._json(409, {"error": "finished"})
                    return self._json(200, {"day": day, "step_limit": 1,
                                            "agents": [{"position": i, "fuel": 6, "type": 0}
                                                       for i in range(3)]})
                if path == "/api/game/state":
                    return self._json(200, {"status": "finished" if day >= 2 else "running",
                                            "agents": [{"position": i, "fuel": 6, "type": 0}
                                                       for i in range(3)]})
                if path == "/api/game/practice/score":
                    if parse_qs(urlsplit(self.path).query).get("game_id") != ["btc-run-uuid:54"]:
                        return self._json(400, {"error": "wrong_score_id"})
                    return self._json(200, {"detail": {"54": {"distinct_types": 2,
                                                                  "cumulative_daily_types": 3,
                                                                  "total_servings": 11}}})
                return self._json(404, {"error": "not_found"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
                if self.headers.get("Authorization") != "Bearer btc-test-token":
                    return self._json(401, {"error": "unauthorized"})
                with outer.lock:
                    outer.state["posts"].append(body)
                    should_drop = outer.state["drop_first"] and not outer.state["dropped"]
                    if should_drop:
                        outer.state["dropped"] = True
                    else:
                        outer.state["day"] += 1
                if should_drop:
                    self.close_connection = True
                    try:
                        self.connection.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    return
                return self._json(200, {"ok": True, "applied": True})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


def _real_btc_case(tmp_path, service, monkeypatch):
    config = tmp_path / "config.json"
    token_file = _token(tmp_path / "btc-token.txt", "btc-test-token")
    profiles = Profiles(config)
    profiles.add("btc", {"base_url": service.url, "mode": "practice",
                          "game_id": "btc-run-uuid", "adapter": "btc", "allow_http": True})
    profiles.auth("btc", token_file=token_file)
    journal = Ledger(tmp_path / "journal")
    monkeypatch.setattr(practice, "Ledger", lambda: journal)
    solver_script = tmp_path / "external_solver.py"
    solver_script.write_text(
        "import json,sys\n"
        "s=json.load(sys.stdin)['snapshot']\n"
        "d=s['responses']['day']['data']['day']\n"
        "print(json.dumps({'game_id':'btc-run-uuid','day':d,'actions':[[-1] for _ in range(3)]}))\n",
        encoding="utf-8")
    manifest = tmp_path / "solver.json"
    manifest.write_text(json.dumps({"schema_version": "hexudon.solver/v1",
                                    "command": [sys.executable, str(solver_script)],
                                    "cwd": str(tmp_path), "timeout_seconds": 15}), encoding="utf-8")
    args = _args(config, "btc", game="btc-run-uuid", solver=manifest,
                 timeout=15.0, run_timeout=120.0, max_days=4)
    return args, service


def test_game_override_is_frozen_without_changing_saved_profile(tmp_path):
    config = tmp_path / "config.json"
    token_file = _token(tmp_path / "token.txt")
    profiles = _create_profile(config, token_file)
    before = profiles.load()["profiles"]["practice"].copy()

    context, token = practice._resolve_target(_args(config, "practice", game="override-game"))

    after = Profiles(config).load()["profiles"]["practice"]
    assert token == "synthetic-test-token"
    assert context["game_id"] == "override-game"
    assert context["auth_ref"] == before["auth_ref"]
    assert after == before


def test_direct_url_credential_lineage_is_bound_to_service_and_source(tmp_path):
    config = tmp_path / "config.json"
    token_file = _token(tmp_path / "token.txt")
    first, _ = practice._resolve_target(_args(config, "https://one.example", token_file=token_file),
                                        temporary_root=tmp_path / "tmp1")
    second, _ = practice._resolve_target(_args(config, "https://two.example", token_file=token_file),
                                         temporary_root=tmp_path / "tmp2")
    assert first["auth_ref"] != second["auth_ref"]
    assert first["service_key"] != second["service_key"]
    assert first["auth_ref"] == practice._resolve_target(
        _args(config, "https://one.example", token_file=token_file),
        temporary_root=tmp_path / "tmp3")[0]["auth_ref"]


@pytest.mark.skipif(os.name != "nt", reason="Windows path case normalization")
def test_windows_direct_url_mixed_case_token_paths_share_lineage(tmp_path):
    config = tmp_path / "config.json"
    token_file = _token(tmp_path / "MixedCaseToken.txt")
    upper = str(token_file).upper()
    first, _ = practice._resolve_target(
        _args(config, "https://case.example", token_file=str(token_file)),
        temporary_root=tmp_path / "tmp1")
    second, _ = practice._resolve_target(
        _args(config, "https://case.example", token_file=upper),
        temporary_root=tmp_path / "tmp2")
    assert first["auth_ref"] == second["auth_ref"]


def test_json_interactive_prompts_are_written_only_to_stderr(monkeypatch, capsys):
    monkeypatch.setattr(practice.sys.stdin, "isatty", lambda: True)
    answers = iter(["0,0,0", "yes"])
    monkeypatch.setattr(builtins, "input", lambda: next(answers))
    types = practice._ask_types(None)
    practice._confirm(SimpleNamespace(yes=False, json=True),
                      {"game_id": "practice-id", "base_url": "https://practice.example"})
    captured = capsys.readouterr()
    assert types == [0, 0, 0]
    assert captured.out == ""
    assert "Loại đội" in captured.err
    assert "practice-id" in captured.err


def test_unknown_receipt_blocks_same_credential_across_profile_and_url_forms(tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    token_file = _token(tmp_path / "token.txt")
    url_args = _args(config, "https://practice.example", token_file=token_file)
    context1, token1 = practice._resolve_target(url_args, temporary_root=tmp_path / "a")

    class LostAck:
        def __init__(self, *_args):
            pass

        def request(self, *_args, **_kwargs):
            raise CliError("REQUEST_TIMEOUT", "synthetic lost acknowledgement", 5,
                           operation_status="unknown")

    monkeypatch.setattr(backend, "_client", lambda *_args: LostAck())
    payload = {"game_id": "practice-1", "day": 0, "actions": [[-1] * 16] * 3}
    ledger = Ledger(tmp_path / "state")
    with pytest.raises(CliError) as first:
        backend._post_once(context1, token1, backend.Budget(1), ledger, "submit", payload,
                           "/api/game/practice/actions", SimpleNamespace())
    assert first.value.operation_status == "unknown"

    # A profile can be added after the direct target has already left an
    # unknown receipt. Its older profile auth_ref must still see that receipt.
    _create_profile(config, token_file, url="https://practice.example", game="practice-1")
    profile_args = _args(config, "practice", token_file=token_file)
    context2, token2 = practice._resolve_target(profile_args, temporary_root=tmp_path / "b")
    assert token1 == token2
    assert context1["auth_ref"] in context2["receipt_aliases"]
    with pytest.raises(CliError) as second:
        backend._post_once(context2, token2, backend.Budget(1), ledger, "submit", payload,
                           "/api/game/practice/actions", SimpleNamespace())
    assert second.value.code == "UNKNOWN_OUTCOME_HOLD"


def test_practice_gate_precedes_selection_or_submit(tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    token_file = _token(tmp_path / "token.txt")
    _create_profile(config, token_file)
    monkeypatch.setattr(practice, "_snapshot", lambda *_args, **_kwargs: (_snapshot(mode=False, phase="selection", day=None), None))
    monkeypatch.setattr(practice, "_confirm", lambda *_args: pytest.fail("confirmed before practice gate"))
    monkeypatch.setattr(backend, "_post_once", lambda *_args, **_kwargs: pytest.fail("mutation before board gate"))

    with pytest.raises(CliError, match="not a practice game"):
        practice.run_practice(_args(config, "practice", game="saved-game"))


def test_selection_requires_explicit_types_in_noninteractive_mode(tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    token_file = _token(tmp_path / "token.txt")
    _create_profile(config, token_file)
    monkeypatch.setattr(practice, "_snapshot", lambda *_args, **_kwargs: (_snapshot(phase="selection", day=None), None))
    monkeypatch.setattr(practice.sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(backend, "_post_once", lambda *_args, **_kwargs: pytest.fail("types guessed"))

    with pytest.raises(CliError) as error:
        practice.run_practice(_args(config, "practice", game="saved-game", types=None))
    assert error.value.code == "TYPES_REQUIRED"


def test_open_day_uses_frozen_game_override_and_validates_advance(tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    token_file = _token(tmp_path / "token.txt")
    _create_profile(config, token_file, game="saved-game")
    open_snapshot = _snapshot(phase="open", day=0, total_days=1)
    finished_snapshot = _snapshot(phase="finished", day=None, total_days=1)
    snapshots = iter([open_snapshot, open_snapshot, open_snapshot, finished_snapshot, finished_snapshot])
    snapshot_budgets = []
    def read_snapshot(_context, _token, budget, **_kwargs):
        snapshot_budgets.append(budget)
        return next(snapshots), {"replay_state_sha256": "state"}
    monkeypatch.setattr(practice, "_snapshot", read_snapshot)
    monkeypatch.setattr(practice, "_confirm", lambda *_args: None)
    plan = {"game_id": "override-game", "day": 0, "actions": [[-1] * 16] * 3}
    solver_calls = []
    monkeypatch.setattr(practice, "_solver", lambda _solver, _snap, game, day, **_kwargs:
                        solver_calls.append((game, day)) or plan)
    monkeypatch.setattr(backend, "_replay_values", lambda *_args: {"replay_state_sha256": "state"})
    post_calls = []

    def post_once(context, _token, _budget, _ledger, kind, payload, path, _args, *, preflight=None, **_kwargs):
        post_calls.append((context["game_id"], kind, payload["game_id"], path))
        preflight()
        if kind == "submit":
            assert snapshot_budgets[-1] is _budget
            assert _budget.seconds <= 1.0
        return backend.CommandResult(operation_status="accepted", operation_id="receipt-1", data={})

    monkeypatch.setattr(backend, "_post_once", post_once)
    monkeypatch.setattr(practice, "_read_score_with", lambda *_args, **_kwargs:
                        {"distinct_types": 2, "cumulative_daily_types": 3, "total_servings": 9})

    result = practice.run_practice(_args(config, "practice", game="override-game"))

    assert solver_calls == [("override-game", 0)]
    assert post_calls == [("override-game", "submit", "override-game", "/api/game/practice/actions")]
    assert result["days_completed"] == 1
    assert result["score"]["total_servings"] == 9


def test_finished_run_reads_score_without_writing_or_prompting(tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    token_file = _token(tmp_path / "token.txt")
    _create_profile(config, token_file)
    monkeypatch.setattr(practice, "_snapshot", lambda *_args, **_kwargs: (_snapshot(phase="finished", day=None), None))
    monkeypatch.setattr(practice, "_confirm", lambda *_args: pytest.fail("read-only finish asked to confirm"))
    expected = {"brands": 4, "total_brands": 6, "servings": 20}
    monkeypatch.setattr(practice, "_read_score_with", lambda *_args, **_kwargs: expected)

    result = practice.run_practice(_args(config, "practice", game="saved-game"))

    assert result["status"] == "finished"
    assert result["score"] == expected


def test_score_uses_authenticated_composite_board_game_id(tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    token_file = _token(tmp_path / "token.txt")
    _create_profile(config, token_file)
    snapshot = _snapshot(phase="finished", day=None, composite="saved-game:71")
    calls = []

    class ScoreClient:
        def request(self, method, path, *, params=None):
            calls.append((method, path, params))
            return {"status": 200, "body_valid_json": True,
                    "data": {"detail": {"71": {"distinct_types": 2,
                                                  "cumulative_daily_types": 5,
                                                  "total_servings": 19}}}}

    monkeypatch.setattr(practice, "_snapshot", lambda *_args, **_kwargs: (snapshot, None))
    monkeypatch.setattr(backend, "_client", lambda *_args: ScoreClient())

    score = practice.read_score(_args(config, "practice", game="saved-game"))

    assert calls == [("GET", "/api/game/practice/score", {"game_id": "saved-game:71"})]
    assert score["distinct_types"] == 2
    assert score["cumulative_daily_types"] == 5
    assert score["total_servings"] == 19


def test_solver_default_and_external_manifest_use_same_adapter(tmp_path, monkeypatch):
    plan = {"game_id": "practice-1", "day": 0, "actions": [[-1] * 16] * 3}
    seen = []

    def run_process(argv, **kwargs):
        seen.append((argv, kwargs["env"], kwargs["input_bytes"]))
        return 0, json.dumps(plan).encode(), b""

    monkeypatch.setattr(practice, "run_process", run_process)
    default = practice._solver(None, {"responses": {}}, "practice-1", 0)
    assert default == plan
    assert seen[0][0][1:] == ["-m", "hexudon_solver"]

    manifest = tmp_path / "solver.json"
    manifest.write_text(json.dumps({"schema_version": "hexudon.solver/v1",
                                    "command": ["fake-solver"], "cwd": str(tmp_path),
                                    "timeout_seconds": 4}), encoding="utf-8")
    monkeypatch.setattr(practice, "load_solver", lambda _path: {
        "argv": ["fake-solver"], "cwd": tmp_path, "timeout": 4.0,
    })
    practice._solver(manifest, {"responses": {}}, "practice-1", 0)
    assert seen[1][0] == ["fake-solver"]
    assert not any("TOKEN" in name.upper() for name in seen[1][1])


def test_solver_timeout_stops_before_any_post(tmp_path, monkeypatch):
    monkeypatch.setattr(practice, "run_process", lambda *_args, **_kwargs: (_ for _ in ()).throw(ProcessFailure("timeout")))
    with pytest.raises(CliError) as error:
        practice._solver(None, {"responses": {}}, "practice-1", 0, timeout_limit=0.5)
    assert error.value.code == "SOLVER_TIMEOUT"


@pytest.mark.parametrize("missing_name", ["hexudon_cli.host", "hexudon_cli.host.commands"])
def test_backend_parser_still_builds_when_host_package_is_absent(monkeypatch, missing_name):
    real_import = builtins.__import__

    def without_host(name, globals=None, locals=None, fromlist=(), level=0):
        if name in {".host.commands", "host.commands", "hexudon_cli.host.commands"}:
            raise ModuleNotFoundError("host package omitted", name=missing_name)
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", without_host)
    parser = backend._build_parser()
    parsed = parser.parse_args(["profile", "list"])
    assert parsed.command == "profile"


def test_lean_root_help_uses_expected_cli_name(capsys):
    assert lean_cli.main([]) == 0
    assert "HEXUDON CLI" in capsys.readouterr().out


def test_loopback_host_requires_a_real_loopback_address():
    assert practice._is_loopback("http://127.0.0.1:9000")
    assert practice._is_loopback("http://localhost:9000")
    assert not practice._is_loopback("http://127.evil.example:9000")
    assert not practice._is_loopback("http://127.0.0.1.example:9000")


def test_run_target_equals_spelling_uses_lean_parser(monkeypatch, capsys):
    seen = {}
    monkeypatch.setattr(practice, "run_practice", lambda args: seen.update(target=args.target) or {"status": "finished"})
    code = lean_cli.main(["run", "--game", "g1", "--target=practice", "--yes"])
    assert code == 0
    assert seen["target"] == "practice"
    assert "Trạng thái luyện tập" in capsys.readouterr().out


def test_json_usage_error_is_single_envelope(capsys):
    code = lean_cli.main(["--json", "run", "--target=profile"])
    out = capsys.readouterr()
    assert code == 2
    assert out.err == ""
    parsed = json.loads(out.out)
    assert parsed["ok"] is False
    assert parsed["error"]["code"] == "USAGE_ERROR"


def test_same_source_second_profile_alias_blocks_unknown_post(tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    token_file = _token(tmp_path / "token.txt")
    profiles = _create_profile(config, token_file, url="https://practice.example", game="practice-1")
    profiles.add("practice-two", {"base_url": "https://practice.example", "mode": "practice",
                                   "game_id": "practice-1"})
    profiles.auth("practice-two", token_file=token_file)
    args_a = _args(config, "practice", game="practice-1")
    args_b = _args(config, "practice-two", game="practice-1")
    context_a, token_a = practice._resolve_target(args_a)
    context_b, token_b = practice._resolve_target(args_b)

    class LostAck:
        def __init__(self, *_args): pass
        def request(self, *_args, **_kwargs):
            raise CliError("REQUEST_TIMEOUT", "lost", 5, operation_status="unknown")

    monkeypatch.setattr(backend, "_client", lambda *_args: LostAck())
    ledger = Ledger(tmp_path / "state")
    payload = {"game_id": "practice-1", "day": 0, "actions": [[-1] * 16] * 3}
    with pytest.raises(CliError):
        backend._post_once(context_a, token_a, backend.Budget(1), ledger, "submit", payload,
                           "/api/game/practice/actions", SimpleNamespace())
    assert context_a["auth_ref"] != context_b["auth_ref"]
    with pytest.raises(CliError) as held:
        backend._post_once(context_b, token_b, backend.Budget(1), ledger, "submit", payload,
                           "/api/game/practice/actions", SimpleNamespace())
    assert held.value.code == "UNKNOWN_OUTCOME_HOLD"


def test_score_rejects_board_id_mismatch_and_non_integer_values(tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    token_file = _token(tmp_path / "token.txt")
    _create_profile(config, token_file)
    context, token = practice._resolve_target(_args(config, "practice", game="saved-game"))
    snapshot = _snapshot(phase="finished", day=None, composite="other-game:71")
    with pytest.raises(CliError) as mismatch:
        practice._read_score_with(context, token, backend.Budget(1), snapshot)
    assert mismatch.value.code in {"PRACTICE_SCORE_ID_MISSING", "PRACTICE_SCORE_ID_INVALID"}

    snapshot = _snapshot(phase="finished", day=None, composite="saved-game:71")
    class BadScore:
        def request(self, *_args, **_kwargs):
            return {"status": 200, "body_valid_json": True,
                    "data": {"detail": {"71": {"distinct_types": True,
                                                   "cumulative_daily_types": 1,
                                                   "total_servings": 2}}}}
    monkeypatch.setattr(backend, "_client", lambda *_args: BadScore())
    with pytest.raises(CliError) as invalid:
        practice._read_score_with(context, token, backend.Budget(1), snapshot)
    assert invalid.value.code == "PRACTICE_SCORE_INVALID"


@pytest.mark.parametrize("status,code,exit_code", [
    ("rejected", "WRITE_REJECTED", 4),
    ("unknown", "WRITE_UNKNOWN", 7),
])
def test_mutation_failure_propagates_real_receipt_and_status(status, code, exit_code, monkeypatch, capsys):
    result = backend.CommandResult(exit_code=exit_code, error_code=code,
                                  message="synthetic result", operation_status=status,
                                  operation_id="receipt-77", data={"ok": False})
    with pytest.raises(CliError) as error:
        practice._post_failure(result)
    assert error.value.code == code
    assert error.value.exit_code == exit_code
    assert error.value.operation_status == status
    assert error.value.operation_id == "receipt-77"

    monkeypatch.setattr(practice, "submit_plan", lambda _args: practice._post_failure(result))
    returned = lean_cli.main(["--json", "submit", "plan.json", "--target=profile", "--yes"])
    envelope = json.loads(capsys.readouterr().out)
    assert returned == exit_code
    assert envelope["error"] == {"code": code, "message": "synthetic result"}
    assert envelope["operation_status"] == status
    assert envelope["operation_id"] == "receipt-77"


def test_accepted_post_then_failed_advance_keeps_receipt(tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    token_file = _token(tmp_path / "token.txt")
    _create_profile(config, token_file)
    calls = [0]
    def snapshot(*_args, **_kwargs):
        calls[0] += 1
        if calls[0] <= 3:
            return _snapshot(phase="open", day=0, total_days=1), {"replay_state_sha256": "same"}
        raise CliError("TIMEOUT", "advance unavailable", 5)
    monkeypatch.setattr(practice, "_snapshot", snapshot)
    monkeypatch.setattr(practice, "_confirm", lambda *_args: None)
    monkeypatch.setattr(practice, "_solver", lambda *_args, **_kwargs:
                        {"game_id": "saved-game", "day": 0, "actions": [[-1] * 16] * 3})
    monkeypatch.setattr(backend, "_replay_values", lambda *_args: {"replay_state_sha256": "same"})
    monkeypatch.setattr(backend, "_post_once", lambda *_args, **_kwargs:
                        backend.CommandResult(operation_status="accepted", operation_id="accepted-1"))
    with pytest.raises(CliError) as error:
        practice.run_practice(_args(config, "practice", game="saved-game"))
    assert error.value.code == "ADVANCE_UNVERIFIED"
    assert error.value.operation_status == "unknown"
    assert error.value.operation_id == "accepted-1"
    assert error.value.details["accepted"] is True


def test_multiday_run_gets_fresh_budgets_after_slow_solver(tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    token_file = _token(tmp_path / "token.txt")
    _create_profile(config, token_file)
    snapshots = [
        _snapshot(phase="open", day=0, total_days=2),
        _snapshot(phase="open", day=0, total_days=2),
        _snapshot(phase="open", day=0, total_days=2),
        _snapshot(phase="open", day=1, total_days=2),
        _snapshot(phase="open", day=1, total_days=2),
        _snapshot(phase="open", day=1, total_days=2),
        _snapshot(phase="finished", day=None, total_days=2),
        _snapshot(phase="finished", day=None, total_days=2),
    ]
    monkeypatch.setattr(practice, "_snapshot", lambda *_args, **_kwargs: (snapshots.pop(0), {"replay_state_sha256": "same"}))
    monkeypatch.setattr(practice, "_confirm", lambda *_args: None)
    now = [100.0]
    monkeypatch.setattr(practice.time, "monotonic", lambda: now[0])
    plans = []
    def slow_solver(_solver, _snapshot, game, day, **_kwargs):
        now[0] += 2.0  # Deliberately longer than --timeout=1.
        plans.append(day)
        return {"game_id": game, "day": day, "actions": [[-1] * 16] * 3}
    monkeypatch.setattr(practice, "_solver", slow_solver)
    monkeypatch.setattr(backend, "_replay_values", lambda *_args: {"replay_state_sha256": "same"})
    monkeypatch.setattr(practice, "_read_score_with", lambda *_args, **_kwargs:
                        {"distinct_types": 1, "cumulative_daily_types": 2, "total_servings": 3})
    def accept(_context, _token, _budget, _ledger, _kind, _payload, _path, _args, *, preflight=None, **_kwargs):
        preflight()
        return backend.CommandResult(operation_status="accepted", operation_id=f"r{len(plans)}")
    monkeypatch.setattr(backend, "_post_once", accept)
    result = practice.run_practice(_args(config, "practice", game="saved-game", timeout=1.0,
                                         run_timeout=30.0, max_days=4))
    assert result["days_completed"] == 2
    assert plans == [0, 1]


def test_real_btc_transport_replay_external_solver_ledger_and_score(tmp_path, monkeypatch):
    service = _SyntheticBtcService()
    try:
        args, _ = _real_btc_case(tmp_path, service, monkeypatch)
        result = practice.run_practice(args)
        assert result["days_completed"] == 2
        assert result["score"] == {"game_id": "btc-run-uuid", "score_game_id": "btc-run-uuid:54",
                                   "distinct_types": 2, "cumulative_daily_types": 3,
                                   "total_servings": 11}
        assert [row["day"] for row in service.state["posts"]] == [0, 1]
        assert service.state["day"] == 2
    finally:
        service.close()


def test_real_btc_lost_ack_ledger_blocks_second_same_day_post(tmp_path, monkeypatch):
    service = _SyntheticBtcService(drop_first=True)
    try:
        args, _ = _real_btc_case(tmp_path, service, monkeypatch)
        with pytest.raises(CliError) as first:
            practice.run_practice(args)
        assert first.value.operation_status == "unknown"
        assert len(service.state["posts"]) == 1

        with pytest.raises(CliError) as second:
            practice.run_practice(args)
        assert second.value.code == "UNKNOWN_OUTCOME_HOLD"
        assert second.value.operation_status in {"unknown", "not_sent"}
        assert len(service.state["posts"]) == 1
    finally:
        service.close()
