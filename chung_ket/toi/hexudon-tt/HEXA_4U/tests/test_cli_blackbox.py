"""Subprocess-level CLI checks against an isolated loopback game service.

These tests intentionally use only the public executable boundary. They do not
import CLI implementation modules, and each case receives private config and
ledger directories plus a synthetic credential.
"""

from __future__ import annotations

import json
import importlib.util
import os
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest


_PACKAGE_SPEC = importlib.util.find_spec("hexudon_cli")
if _PACKAGE_SPEC is None or _PACKAGE_SPEC.origin is None:
    raise RuntimeError("hexudon_cli must be installed to run subprocess boundary tests")
PACKAGE_ROOT = Path(_PACKAGE_SPEC.origin).resolve().parent.parent
TOKEN_NAME = "HEXUDON_TEST_TOKEN"
TOKEN_VALUE = "fixture-only-secret-4e13d"
GAME_ID = "fixture-round"


def _agents() -> list[dict[str, int]]:
    return [
        {"position": index, "fuel": 6, "type": 0}
        for index in range(3)
    ]


@dataclass
class _ServiceState:
    lock: threading.Lock = field(default_factory=threading.Lock)
    requests: list[dict[str, Any]] = field(default_factory=list)
    post_behavior: str = "normal"
    response_echo: str | None = None
    post_status: int | None = None
    post_response: Any = None
    config_status: int = 200
    board_status: int = 200
    day_status: int = 200
    state_status: int = 200
    agent_count: int = 3
    config_uses_agents: bool = False
    day: int = 0
    advance_day_after_submit: bool = False
    selection_open: bool | None = None
    deadline: str | int | None = None
    is_practice_board: bool | None = None
    slow_get_path: str | None = None
    slow_get_seconds: float = 0.0

    def record(self, entry: dict[str, Any]) -> None:
        with self.lock:
            self.requests.append(entry)

    def snapshot(self) -> list[dict[str, Any]]:
        with self.lock:
            return list(self.requests)

    def post_count(self, path: str | None = None) -> int:
        rows = self.snapshot()
        return sum(row["method"] == "POST" and (path is None or row["path"] == path)
                   for row in rows)

    def get_count(self, path: str | None = None) -> int:
        rows = self.snapshot()
        return sum(row["method"] == "GET" and (path is None or row["path"] == path)
                   for row in rows)


class _RunningService:
    def __init__(self):
        self.state = _ServiceState()

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, _format: str, *_args: Any) -> None:
                return

            def _respond(self, status: int, body: bytes, content_type: str = "application/json") -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if body:
                    try:
                        self.wfile.write(body)
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass

            def _json(self, status: int, value: Any) -> None:
                self._respond(status, json.dumps(value, separators=(",", ":")).encode("utf-8"))

            def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
                path = urlsplit(self.path).path
                state = self.server.fixture_state  # type: ignore[attr-defined]
                state.record({"method": "GET", "path": path,
                              "authorization": self.headers.get("Authorization"),
                              "query": urlsplit(self.path).query})
                if state.slow_get_path == path:
                    time.sleep(state.slow_get_seconds)
                if path == "/api/game/config":
                    if state.config_status != 200:
                        return self._json(state.config_status, {"error": "config_unavailable"})
                    config: dict[str, Any] = (
                        {"agents": _agents(), "phase": "selecting_agents"}
                        if state.config_uses_agents else
                        {"agentCount": state.agent_count, "phase": "running"}
                    )
                    if state.selection_open is not None:
                        config["selectionOpen"] = state.selection_open
                    if state.deadline is not None:
                        config["endsAt"] = state.deadline
                    return self._json(200, config)
                if path == "/api/game/board":
                    if state.board_status != 200:
                        return self._json(state.board_status, {"error": "board_unavailable"})
                    board = {
                        "height": 8,
                        "width": 8,
                        "cells": [0] * 64,
                        "spots": [{"brand": 1, "pos": 63, "stocks": 10}],
                        "fuelLimit": 6,
                        "daySteps": [2, 2],
                    }
                    if state.is_practice_board is not None:
                        board["is_practice"] = state.is_practice_board
                    return self._json(200, board)
                if path == "/api/game/day":
                    if state.day_status != 200:
                        return self._json(state.day_status, {"error": "day_unavailable"})
                    return self._json(200, {"day": state.day, "step_limit": 2, "agents": _agents()})
                if path == "/api/game/state":
                    if state.state_status != 200:
                        return self._json(state.state_status, {"error": "state_unavailable"})
                    return self._json(200, {"agents": _agents()})
                return self._json(404, {"error": "not_found"})

            def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
                path = urlsplit(self.path).path
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    raw = self.rfile.read(length)
                    parsed = json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeError, json.JSONDecodeError):
                    parsed = None
                state = self.server.fixture_state  # type: ignore[attr-defined]
                state.record({"method": "POST", "path": path,
                              "authorization": self.headers.get("Authorization"),
                              "body": parsed})
                if state.post_behavior == "drop":
                    # Count/apply the request, then sever the connection before
                    # any response bytes reach the client.
                    try:
                        self.connection.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    self.connection.close()
                    return
                if state.post_behavior == "html":
                    return self._respond(200, b"<html>accepted?</html>", "text/html")
                if state.post_behavior == "echo":
                    return self._json(200, {"ok": True, "echo": state.response_echo})
                if state.post_status is not None:
                    if state.post_response is None:
                        return self._respond(state.post_status, b"")
                    return self._json(state.post_status, state.post_response)
                if path in {
                    "/api/game/practice/actions",
                    "/api/game/competitive/actions",
                    "/api/game/actions",
                } and state.advance_day_after_submit:
                    state.day += 1
                if path == "/api/game/practice/reset":
                    state.day = 0
                return self._json(200, {"ok": True, "applied": True})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.server.fixture_state = self.state  # type: ignore[attr-defined]
        self.server.handle_error = lambda *_args: None  # type: ignore[method-assign]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def snapshot(self) -> list[dict[str, Any]]:
        return self.state.snapshot()

    def get_count(self, path: str | None = None) -> int:
        return self.state.get_count(path)

    def post_count(self, path: str | None = None) -> int:
        return self.state.post_count(path)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


@pytest.fixture
def service_factory():
    services: list[_RunningService] = []

    def start() -> _RunningService:
        service = _RunningService()
        services.append(service)
        return service

    yield start
    for service in reversed(services):
        service.close()


@dataclass
class _CliCase:
    root: Path
    env: dict[str, str]
    service: _RunningService

    @property
    def config(self) -> Path:
        return Path(self.env["HEXUDON_CONFIG"])

    @property
    def state_dir(self) -> Path:
        return Path(self.env["LOCALAPPDATA"]) / "hexudon" / "state"

    def run(self, *args: str, input_text: str | None = None,
            timeout: float = 25.0) -> subprocess.CompletedProcess[str]:
        command = [sys.executable, "-m", "hexudon_cli", *map(str, args)]
        return subprocess.run(
            command, cwd=self.root, env=self.env, text=True, input=input_text,
            encoding="utf-8", capture_output=True, timeout=timeout, check=False,
        )

    def json(self, *args: str, input_text: str | None = None,
             timeout: float = 25.0) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
        result = self.run("--json", *args, input_text=input_text, timeout=timeout)
        try:
            value = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            pytest.fail(f"CLI did not emit one JSON envelope: {result.stdout!r}; stderr={result.stderr!r}")
        assert isinstance(value, dict)
        assert value.get("schema_version") == "hexudon.cli/v1"
        return result, value

    def plan_file(self, path: Path, *, day: int = 0) -> Path:
        value = {"game_id": GAME_ID, "day": day,
                 "actions": [[-1, -1], [-1, -1], [-1, -1]]}
        path.write_text(json.dumps(value), encoding="utf-8")
        return path


def _case(tmp_path: Path, service: _RunningService) -> _CliCase:
    config_root = tmp_path / "config"
    state_root = tmp_path / "local"
    roaming_root = tmp_path / "roaming"
    xdg_config = tmp_path / "xdg-config"
    xdg_state = tmp_path / "xdg-state"
    for path in (config_root, state_root, roaming_root, xdg_config, xdg_state):
        path.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update({
        "HEXUDON_CONFIG": str(config_root / "cli.json"),
        "APPDATA": str(roaming_root),
        "LOCALAPPDATA": str(state_root),
        "XDG_CONFIG_HOME": str(xdg_config),
        "XDG_STATE_HOME": str(xdg_state),
        TOKEN_NAME: TOKEN_VALUE,
        "PYTHONPATH": str(PACKAGE_ROOT),
        "PYTHONUTF8": "1",
        "PYTHONNOUSERSITE": "1",
        "NO_COLOR": "1",
    })
    # Run the console entry point from a fresh non-project working directory.
    # Source checkouts still import through absolute PYTHONPATH; installed-copy
    # checks therefore exercise the installed package without relying on cwd.
    return _CliCase(tmp_path, env, service)


def _configure(case: _CliCase, *, mode: str = "practice", adapter: str = "fixture-v1",
               allow_live: bool = False) -> None:
    add_args = [
        "profile", "add", "local", "--base-url", case.service.url,
        "--mode", mode, "--game", GAME_ID, "--adapter", adapter,
    ]
    if allow_live:
        add_args.append("--allow-live")
    added = case.json(*add_args)
    assert added[0].returncode == 0, added[0].stderr
    authed = case.json("auth", "set", "-p", "local", "--token-env", TOKEN_NAME)
    assert authed[0].returncode == 0, authed[0].stderr


def _json_error(value: dict[str, Any]) -> str | None:
    error = value.get("error")
    return error.get("code") if isinstance(error, dict) else None


def _json_ok(result: subprocess.CompletedProcess[str], value: dict[str, Any]) -> None:
    assert result.returncode == 0, result.stderr or result.stdout
    assert value["ok"] is True


def _json_failed(value: dict[str, Any], code: str) -> None:
    assert value["ok"] is False
    assert _json_error(value) == code


def test_practice_submit_posts_once_and_records_accepted_receipt(tmp_path, service_factory):
    service = service_factory()
    service.state.advance_day_after_submit = True
    case = _case(tmp_path, service)
    _configure(case)
    plan = case.plan_file(tmp_path / "ordinary-plan.json")

    result, output = case.json("submit", str(plan), "-p", "local", "--yes")

    _json_ok(result, output)
    assert output["operation_status"] == "accepted"
    assert service.post_count("/api/game/practice/actions") == 1
    posted = next(row for row in service.snapshot() if row["method"] == "POST")
    assert posted["authorization"] == f"Bearer {TOKEN_VALUE}"
    assert posted["body"] == {
        "game_id": GAME_ID, "day": 0,
        "actions": [[-1, -1], [-1, -1], [-1, -1]],
    }
    assert service.state.day == 1


@pytest.mark.parametrize(
    ("mode", "allow_live", "command_flags", "expected_path"),
    [
        ("competitive", False, (), "/api/game/competitive/actions"),
        ("live", True, ("--allow-live",), "/api/game/actions"),
    ],
)
def test_mode_selects_exact_submit_endpoint(tmp_path, service_factory, mode,
                                            allow_live, command_flags, expected_path):
    service = service_factory()
    if mode == "live":
        service.state.deadline = (datetime.now(timezone.utc) + timedelta(minutes=3)).isoformat()
    case = _case(tmp_path, service)
    _configure(case, mode=mode, allow_live=allow_live)
    plan = case.plan_file(tmp_path / f"{mode}-plan.json")

    result, output = case.json("submit", str(plan), "-p", "local", "--yes", *command_flags)

    _json_ok(result, output)
    assert output["operation_status"] == "accepted"
    assert service.post_count() == 1
    assert service.post_count(expected_path) == 1


@pytest.mark.parametrize(
    ("adapter", "mode", "board_is_practice", "allow_live", "command_flags", "expected"),
    [
        ("btc", "practice", True, False, (), "accepted"),
        ("btc", "practice", False, False, (), "DEADLINE_PASSED"),
        ("btc", "practice", None, False, (), "DEADLINE_PASSED"),
        ("btc", "competitive", True, False, (), "DEADLINE_PASSED"),
        ("btc", "live", True, True, ("--allow-live",), "DEADLINE_PASSED"),
        ("fixture-v1", "practice", True, False, (), "DEADLINE_PASSED"),
    ],
)
def test_only_verified_btc_practice_ignores_historical_deadline(
        tmp_path, service_factory, adapter, mode, board_is_practice,
        allow_live, command_flags, expected):
    service = service_factory()
    service.state.deadline = 1785054045  # 2026-07-26, already elapsed.
    service.state.is_practice_board = board_is_practice
    case = _case(tmp_path, service)
    _configure(case, mode=mode, adapter=adapter, allow_live=allow_live)
    plan = case.plan_file(tmp_path / f"{adapter}-{mode}-expired-deadline.json")

    result, output = case.json("submit", str(plan), "-p", "local", "--yes", *command_flags)

    if expected == "accepted":
        _json_ok(result, output)
        assert output["operation_status"] == "accepted"
        assert service.post_count() == 1
    else:
        _json_failed(output, expected)
        assert output["operation_status"] == "not_sent"
        assert service.post_count() == 0


def test_types_selection_can_run_before_day_opens_when_api_returns_409(tmp_path, service_factory):
    service = service_factory()
    service.state.day_status = 409
    case = _case(tmp_path, service)
    _configure(case)

    result, output = case.json("types", "0,1,0", "-p", "local", "--yes")

    _json_ok(result, output)
    assert output["operation_status"] == "accepted"
    assert service.get_count("/api/game/day") >= 1
    assert service.post_count("/api/game/agent-types") == 1
    assert service.post_count() == 1


@pytest.mark.parametrize("day", [0, 2])
def test_types_selection_is_blocked_after_day_opens(tmp_path, service_factory, day):
    service = service_factory()
    service.state.day = day
    case = _case(tmp_path, service)
    _configure(case, adapter="btc")

    result, output = case.json("types", "0,1,0", "-p", "local", "--yes")

    _json_failed(output, "SELECTION_CLOSED")
    assert result.returncode != 0
    assert output["operation_status"] == "not_sent"
    assert service.get_count("/api/game/day") == 1
    assert service.post_count("/api/game/agent-types") == 0
    assert service.post_count() == 0


def test_type_vector_mismatch_is_blocked_before_post(tmp_path, service_factory):
    service = service_factory()
    case = _case(tmp_path, service)
    _configure(case)

    result, output = case.json("types", "0,1,0,1", "-p", "local", "--yes")

    _json_failed(output, "TEAM_COUNT_MISMATCH")
    assert result.returncode != 0
    assert output["operation_status"] == "not_sent"
    assert service.get_count("/api/game/config") == 1
    assert service.post_count() == 0


def test_practice_reset_posts_after_finished_day_conflict(tmp_path, service_factory):
    service = service_factory()
    service.state.day_status = 409
    case = _case(tmp_path, service)
    _configure(case)

    result, output = case.json("practice", "reset", "-p", "local", "--yes")

    _json_ok(result, output)
    assert output["operation_status"] == "accepted"
    assert service.get_count() == 0
    assert service.post_count("/api/game/practice/reset") == 1


def test_snapshot_offline_check_prepare_and_prepared_submit_flow(tmp_path, service_factory):
    service = service_factory()
    case = _case(tmp_path, service)
    _configure(case)
    plan = case.plan_file(tmp_path / "candidate.json")
    snapshot_path = tmp_path / "captured.json"
    prepared_path = tmp_path / "prepared.json"

    fetched, fetched_json = case.json("fetch", "snapshot", "-p", "local", "-o", str(snapshot_path))
    _json_ok(fetched, fetched_json)
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    assert snapshot["complete_for_submit"] is True

    checked, checked_json = case.json("check", str(plan), "--snapshot", str(snapshot_path))
    _json_ok(checked, checked_json)

    prepared, prepared_json = case.json("prepare", str(plan), "-p", "local", "-o", str(prepared_path))
    _json_ok(prepared, prepared_json)
    envelope = json.loads(prepared_path.read_text(encoding="utf-8"))
    assert envelope["kind"] == "plan"

    submitted, submit_json = case.json("submit", str(prepared_path), "-p", "local", "--yes")
    _json_ok(submitted, submit_json)
    assert submit_json["operation_status"] == "accepted"
    assert service.post_count("/api/game/practice/actions") == 1


def test_applied_then_dropped_post_is_unknown_persisted_and_never_retried(tmp_path, service_factory):
    service = service_factory()
    service.state.post_behavior = "drop"
    case = _case(tmp_path, service)
    _configure(case)
    plan = case.plan_file(tmp_path / "maybe-applied.json")

    first, first_json = case.json("submit", str(plan), "-p", "local", "--yes")
    _json_failed(first_json, "MUTATION_UNKNOWN")
    assert first_json["operation_status"] == "unknown"
    assert first_json["operation_id"]
    assert service.post_count("/api/game/practice/actions") == 1

    # A new invocation sees the local unresolved receipt and may not resend.
    service.state.post_behavior = "normal"
    second, second_json = case.json("submit", str(plan), "-p", "local", "--yes")
    _json_failed(second_json, "UNKNOWN_OUTCOME_HOLD")
    assert second_json["operation_status"] == "not_sent"
    assert service.post_count("/api/game/practice/actions") == 1


def test_html_200_is_unknown_without_retry(tmp_path, service_factory):
    service = service_factory()
    service.state.post_behavior = "html"
    service.state.day_status = 409
    case = _case(tmp_path, service)
    _configure(case)

    result, output = case.json("types", "0,0,0", "-p", "local", "--yes")

    _json_failed(output, "MUTATION_UNKNOWN")
    assert output["operation_status"] == "unknown"
    assert service.post_count("/api/game/agent-types") == 1


@pytest.mark.parametrize("adapter", ["fixture-v1", "btc"])
def test_response_echoed_secret_is_redacted_from_stdout_and_local_ledger(
        tmp_path, service_factory, adapter):
    service = service_factory()
    service.state.post_behavior = "echo"
    service.state.response_echo = TOKEN_VALUE
    service.state.day_status = 409
    case = _case(tmp_path, service)
    _configure(case, adapter=adapter)

    result, output = case.json("types", "0,0,0", "-p", "local", "--yes")

    _json_ok(result, output)
    assert TOKEN_VALUE not in result.stdout
    assert TOKEN_VALUE not in result.stderr
    assert all(TOKEN_VALUE.encode() not in item.read_bytes()
               for item in case.state_dir.rglob("*") if item.is_file())
    assert service.post_count("/api/game/agent-types") == 1


def test_btc_types_accepts_documented_200_json_object_and_config_agent_list(tmp_path, service_factory):
    service = service_factory()
    service.state.config_uses_agents = True
    service.state.day_status = 409
    case = _case(tmp_path, service)
    _configure(case, adapter="btc")

    result, output = case.json("types", "0,0,0", "-p", "local", "--yes")

    _json_ok(result, output)
    assert output["operation_status"] == "accepted"
    assert service.post_count("/api/game/agent-types") == 1
    posted = next(row for row in service.snapshot() if row["method"] == "POST")
    assert posted["body"] == {"game_id": GAME_ID, "types": [0, 0, 0]}


def test_btc_submit_accepts_200_json_object_without_fixture_marker(tmp_path, service_factory):
    service = service_factory()
    service.state.post_response = {}
    case = _case(tmp_path, service)
    _configure(case, adapter="btc")
    plan = case.plan_file(tmp_path / "btc-practice-plan.json")

    result, output = case.json("submit", str(plan), "-p", "local", "--yes")

    _json_ok(result, output)
    assert output["operation_status"] == "accepted"
    assert service.post_count("/api/game/practice/actions") == 1
    posted = next(row for row in service.snapshot() if row["method"] == "POST")
    assert posted["body"] == {
        "game_id": GAME_ID, "day": 0,
        "actions": [[-1, -1], [-1, -1], [-1, -1]],
    }


@pytest.mark.parametrize("status,body", [
    (200, {"detail": "invalid request"}),
    (200, {"status": "fail"}),
    (200, {"status": "denied"}),
    (200, {"status": "pending"}),
    (200, {"result": "processing"}),
    (200, {"outcome": "unknown"}),
    (200, {"status": "in_progress"}),
    (200, {"status": "in-progress"}),
    (200, {"ok": False}),
    (200, ["unexpected response shape"]),
    (200, None),
    (201, {"ok": True}),
    (400, {"error": "bad request"}),
    (422, {"detail": "unrecognized validation body"}),
    (500, {"error": "temporary server failure"}),
])
def test_btc_ambiguous_or_undocumented_responses_stay_unknown_without_retry(
        tmp_path, service_factory, status, body):
    service = service_factory()
    service.state.day_status = 409
    service.state.post_status = status
    service.state.post_response = body
    case = _case(tmp_path, service)
    _configure(case, adapter="btc")

    first, first_json = case.json("types", "0,0,0", "-p", "local", "--yes")

    _json_failed(first_json, "MUTATION_UNKNOWN")
    assert first_json["operation_status"] == "unknown"
    assert first_json["operation_id"]
    assert service.post_count("/api/game/agent-types") == 1
    service.state.post_status = 200
    service.state.post_response = {"ok": True}
    second, second_json = case.json("types", "0,0,0", "-p", "local", "--yes")
    _json_failed(second_json, "UNKNOWN_OUTCOME_HOLD")
    assert second_json["operation_status"] == "not_sent"
    assert service.post_count("/api/game/agent-types") == 1


def test_btc_documented_422_validation_shape_is_rejected_once(tmp_path, service_factory):
    service = service_factory()
    service.state.day_status = 409
    service.state.post_status = 422
    service.state.post_response = {
        "detail": [{"loc": ["body", "types"], "msg": "invalid type", "type": "value_error"}]
    }
    case = _case(tmp_path, service)
    _configure(case, adapter="btc")

    result, output = case.json("types", "0,0,0", "-p", "local", "--yes")

    _json_failed(output, "API_REJECTED")
    assert output["operation_status"] == "rejected"
    assert service.post_count("/api/game/agent-types") == 1


def test_btc_malformed_200_body_is_unknown_once(tmp_path, service_factory):
    service = service_factory()
    service.state.day_status = 409
    service.state.post_behavior = "html"
    case = _case(tmp_path, service)
    _configure(case, adapter="btc")

    result, output = case.json("types", "0,0,0", "-p", "local", "--yes")

    _json_failed(output, "MUTATION_UNKNOWN")
    assert output["operation_status"] == "unknown"
    assert service.post_count("/api/game/agent-types") == 1


def test_btc_applied_then_dropped_post_keeps_unknown_and_is_never_retried(tmp_path, service_factory):
    service = service_factory()
    service.state.day_status = 409
    service.state.post_behavior = "drop"
    case = _case(tmp_path, service)
    _configure(case, adapter="btc")

    first, first_json = case.json("types", "0,0,0", "-p", "local", "--yes")

    _json_failed(first_json, "MUTATION_UNKNOWN")
    assert first_json["operation_status"] == "unknown"
    assert service.post_count("/api/game/agent-types") == 1
    second, second_json = case.json("types", "0,0,0", "-p", "local", "--yes")
    _json_failed(second_json, "UNKNOWN_OUTCOME_HOLD")
    assert second_json["operation_status"] == "not_sent"
    assert service.post_count("/api/game/agent-types") == 1


def test_btc_status_reports_operation_specific_write_support(tmp_path, service_factory):
    service = service_factory()
    case = _case(tmp_path, service)
    _configure(case, adapter="btc")

    result, output = case.json("status", "-p", "local")
    _json_ok(result, output)
    semantics = output["data"]["response_semantics"]
    assert semantics["types"] == "documented_200_json_object_422_validation_error_other_unknown_body_schema_unspecified"
    assert semantics["submit"] == "documented_200_json_object_422_validation_error_other_unknown_body_schema_unspecified"
    assert semantics["practice_reset"] == "unverified"

    text_result = case.run("status", "-p", "local")
    assert text_result.returncode == 0, text_result.stderr
    assert "BTC types/submit: HTTP 200 JSON object" in text_result.stdout
    assert "reset bị chặn" in text_result.stdout


def test_btc_reset_remains_blocked_before_network_request(tmp_path, service_factory):
    service = service_factory()
    case = _case(tmp_path, service)
    _configure(case, adapter="btc")

    result, output = case.json("practice", "reset", "-p", "local", "--yes")

    _json_failed(output, "ADAPTER_UNVERIFIED")
    assert output["operation_status"] == "not_sent"
    assert service.snapshot() == []


def test_target_url_override_does_not_inherit_credential_or_make_get(tmp_path, service_factory):
    original = service_factory()
    override = service_factory()
    case = _case(tmp_path, original)
    _configure(case)

    result, output = case.json("status", "-p", "local", "--base-url", override.url)

    _json_failed(output, "CREDENTIAL_REQUIRED_FOR_TARGET_OVERRIDE")
    assert result.returncode != 0
    assert override.state.snapshot() == []


def test_submit_accepts_raw_plan_from_stdin(tmp_path, service_factory):
    service = service_factory()
    case = _case(tmp_path, service)
    _configure(case)
    plan_text = json.dumps({"game_id": GAME_ID, "day": 0,
                            "actions": [[-1, -1], [-1, -1], [-1, -1]]})

    stdin_result, stdin_json = case.json("submit", "-p", "local", "--yes", "-", input_text=plan_text)
    _json_ok(stdin_result, stdin_json)
    assert stdin_json["operation_status"] == "accepted"


def test_double_dash_allows_hyphen_leading_plan_filename(tmp_path, service_factory):
    service = service_factory()
    work_dir = tmp_path / "separator"
    work_dir.mkdir()
    case = _case(work_dir, service)
    case.root = work_dir
    _configure(case)
    hyphen_plan = case.plan_file(work_dir / "-plan.json")

    file_result, file_json = case.json(
        "submit", "-p", "local", "--yes", "--", "-plan.json"
    )
    _json_ok(file_result, file_json)
    assert file_json["operation_status"] == "accepted"
    assert service.post_count("/api/game/practice/actions") == 1


def test_help_and_malformed_config_keep_machine_errors_parseable_and_plain(tmp_path, service_factory):
    service = service_factory()
    case = _case(tmp_path, service)

    help_result = case.run("--help")
    assert help_result.returncode == 0
    assert "HEXUDON CLI" in help_result.stdout
    assert "\x1b[" not in help_result.stdout + help_result.stderr

    parse_error, parse_json = case.json("profile", "show")
    _json_failed(parse_json, "USAGE_ERROR")
    assert parse_error.returncode != 0
    assert "\x1b[" not in parse_error.stdout + parse_error.stderr

    case.config.write_text("{ malformed", encoding="utf-8")
    result, output = case.json("profile", "list")
    assert result.returncode != 0
    assert output["ok"] is False
    assert isinstance(_json_error(output), str)
    assert "\x1b[" not in result.stdout + result.stderr


def test_conflicting_live_policy_options_are_machine_readable(tmp_path, service_factory):
    service = service_factory()
    case = _case(tmp_path, service)

    result, output = case.json(
        "profile", "add", "conflict", "--base-url", service.url,
        "--mode", "live", "--game", GAME_ID, "--adapter", "fixture-v1",
        "--allow-live", "--deny-live",
    )

    _json_failed(output, "CONFLICTING_OPTIONS")
    assert result.returncode != 0

    duplicate, duplicate_json = case.json("status", "-p", "conflict", "-p", "conflict")
    _json_failed(duplicate_json, "DUPLICATE_OPTION")
    assert duplicate.returncode != 0
    assert service.snapshot() == []


def test_slow_get_is_bounded_by_cli_budget(tmp_path, service_factory):
    service = service_factory()
    service.state.slow_get_path = "/api/game/config"
    service.state.slow_get_seconds = 5.0
    case = _case(tmp_path, service)
    _configure(case)
    started = time.monotonic()

    result, output = case.json("fetch", "config", "-p", "local", "--timeout", "2", timeout=8)

    elapsed = time.monotonic() - started
    _json_failed(output, "REQUEST_TIMEOUT")
    assert output["meta"]["exit_code"] == 5
    assert output["error"]["details"].get("reason") == "timeout"
    assert elapsed < 3.5
    assert service.get_count("/api/game/config") in {0, 1}
    assert service.post_count() == 0
