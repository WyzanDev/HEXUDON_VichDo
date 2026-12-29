"""Process-crash recovery checks for the CLI intent journal.

The first test kills a real CLI parent after a loopback fixture has received a
mutation. The second exits a subprocess during an open SQLite T2 transaction.
The latter exercises operating-system process exit and SQLite rollback; it does
not claim to simulate storage-device failure or sudden power loss.
"""

from __future__ import annotations

import json
import importlib.util
import os
import subprocess
import sys
import threading
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from hexudon_cli.ledger import Ledger


_PACKAGE_SPEC = importlib.util.find_spec("hexudon_cli")
if _PACKAGE_SPEC is None or _PACKAGE_SPEC.origin is None:
    raise RuntimeError("hexudon_cli must be installed to run subprocess crash tests")
PACKAGE_ROOT = Path(_PACKAGE_SPEC.origin).resolve().parent.parent
TOKEN_NAME = "HEXUDON_CRASH_TEST_TOKEN"
TOKEN_VALUE = "crash-fixture-only-secret-91c7"
GAME_ID = "crash-recovery-game"


def _agents() -> list[dict[str, int]]:
    return [{"position": index, "fuel": 6, "type": 0} for index in range(3)]


class _DelayedFixture:
    def __init__(self):
        self.post_entered = threading.Event()
        self.release_post = threading.Event()
        self.post_finished = threading.Event()
        self.lock = threading.Lock()
        self.requests: list[dict[str, Any]] = []

        fixture = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, _format: str, *_args: Any) -> None:
                return

            def _respond(self, status: int, data: Any) -> None:
                body = json.dumps(data, separators=(",", ":")).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass

            def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
                path = urlsplit(self.path).path
                with fixture.lock:
                    fixture.requests.append({"method": "GET", "path": path})
                if path == "/api/game/config":
                    return self._respond(200, {"agentCount": 3, "phase": "running"})
                if path == "/api/game/board":
                    return self._respond(200, {
                        "height": 8, "width": 8, "cells": [0] * 64,
                        "spots": [{"brand": 1, "pos": 63, "stocks": 10}],
                        "fuelLimit": 6, "daySteps": [2, 2],
                    })
                if path == "/api/game/day":
                    return self._respond(200, {"day": 0, "step_limit": 2, "agents": _agents()})
                if path == "/api/game/state":
                    return self._respond(200, {"agents": _agents()})
                return self._respond(404, {"error": "not_found"})

            def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
                path = urlsplit(self.path).path
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                try:
                    body = json.loads(raw.decode("utf-8"))
                except (UnicodeError, json.JSONDecodeError):
                    body = None
                with fixture.lock:
                    fixture.requests.append({"method": "POST", "path": path, "body": body})
                fixture.post_entered.set()
                # Event coordination keeps the CLI alive after T1 and while its
                # spawned Requests worker is blocked waiting for this response.
                fixture.release_post.wait(timeout=20)
                try:
                    self._respond(200, {"ok": True, "applied": True})
                finally:
                    fixture.post_finished.set()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.server.handle_error = lambda *_args: None  # type: ignore[method-assign]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def post_count(self) -> int:
        with self.lock:
            return sum(row["method"] == "POST" for row in self.requests)

    def close(self) -> None:
        self.release_post.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


@pytest.fixture
def delayed_fixture():
    service = _DelayedFixture()
    try:
        yield service
    finally:
        service.close()


def _isolated_env(tmp_path: Path) -> dict[str, str]:
    config_root = tmp_path / "config"
    local_root = tmp_path / "local"
    roaming_root = tmp_path / "roaming"
    xdg_config = tmp_path / "xdg-config"
    xdg_state = tmp_path / "xdg-state"
    for path in (config_root, local_root, roaming_root, xdg_config, xdg_state):
        path.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update({
        "HEXUDON_CONFIG": str(config_root / "cli.json"),
        "APPDATA": str(roaming_root),
        "LOCALAPPDATA": str(local_root),
        "XDG_CONFIG_HOME": str(xdg_config),
        "XDG_STATE_HOME": str(xdg_state),
        TOKEN_NAME: TOKEN_VALUE,
        "PYTHONPATH": str(PACKAGE_ROOT),
        "PYTHONUTF8": "1",
        "PYTHONNOUSERSITE": "1",
        "NO_COLOR": "1",
    })
    return env


def _cli(env: dict[str, str], *args: str, timeout: float = 20) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "hexudon_cli", "--json", *map(str, args)],
        cwd=Path(env["HEXUDON_CONFIG"]).parent.parent, env=env, text=True, encoding="utf-8",
        capture_output=True,
        timeout=timeout, check=False,
    )


def _cli_json(env: dict[str, str], *args: str, timeout: float = 20) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
    result = _cli(env, *args, timeout=timeout)
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        pytest.fail(f"CLI did not return a JSON envelope: {result.stdout!r}; stderr={result.stderr!r}")
    assert isinstance(data, dict)
    assert data.get("schema_version") == "hexudon.cli/v1"
    return result, data


def _setup_cli(env: dict[str, str], base_url: str, tmp_path: Path) -> Path:
    added, add_json = _cli_json(
        env, "profile", "add", "crash", "--base-url", base_url,
        "--mode", "competitive", "--game", GAME_ID, "--adapter", "fixture-v1",
    )
    assert added.returncode == 0 and add_json["ok"] is True, added.stderr or added.stdout
    authed, auth_json = _cli_json(env, "auth", "set", "-p", "crash", "--token-env", TOKEN_NAME)
    assert authed.returncode == 0 and auth_json["ok"] is True, authed.stderr or authed.stdout
    plan_path = tmp_path / "competitive-plan.json"
    plan_path.write_text(json.dumps({
        "game_id": GAME_ID,
        "day": 0,
        "actions": [[-1, -1], [-1, -1], [-1, -1]],
    }), encoding="utf-8")
    return plan_path


def test_process_death_after_t1_leaves_unknown_head_and_prevents_retry(tmp_path, delayed_fixture):
    env = _isolated_env(tmp_path)
    plan_path = _setup_cli(env, delayed_fixture.url, tmp_path)
    command = [
        sys.executable, "-m", "hexudon_cli", "--json", "submit", str(plan_path),
        "-p", "crash", "--yes", "--timeout", "15",
    ]
    process = subprocess.Popen(
        command, cwd=Path(env["HEXUDON_CONFIG"]).parent.parent, env=env, text=True,
        encoding="utf-8",
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        assert delayed_fixture.post_entered.wait(15), "CLI never dispatched the fixture POST"
        assert delayed_fixture.post_count() == 1

        # The fixture has received the POST, so the CLI must already have
        # committed T1. Terminate only the parent process to exercise the
        # transport worker's parent-liveness channel.
        process.kill()
        process.communicate(timeout=8)
        delayed_fixture.release_post.set()
        assert delayed_fixture.post_finished.wait(8), "fixture handler did not finish after parent death"

        listed, list_json = _cli_json(env, "receipts", "list")
        assert listed.returncode == 0, listed.stderr or listed.stdout
        receipts = list_json["data"]["receipts"]
        assert len(receipts) == 1
        receipt = receipts[0]
        assert receipt["operation_kind"] == "submit"
        assert receipt["operation_status"] == "unknown"
        assert receipt["dispatch_state"] in {"dispatch_possible", "unknown"}
        assert receipt["api_day"] == 0

        retry, retry_json = _cli_json(
            env, "submit", str(plan_path), "-p", "crash", "--yes", "--timeout", "15",
        )
        assert retry.returncode != 0
        assert retry_json["ok"] is False
        assert retry_json["operation_status"] == "not_sent"
        assert retry_json["error"]["code"] == "UNKNOWN_OUTCOME_HOLD"
        assert delayed_fixture.post_count() == 1
    finally:
        delayed_fixture.release_post.set()
        if process.poll() is None:
            process.kill()
        try:
            process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()


def test_process_exit_inside_t2_rolls_back_reset_outcome_and_epoch(tmp_path):
    state_dir = tmp_path / "ledger-state"
    context = {
        "base_url": "https://fixture.example/hexudon",
        "mode": "practice",
        "game_id": "t2-crash-game",
        "auth_ref": "test-credential-lineage",
    }
    ledger = Ledger(state_dir=state_dir)
    ledger.new_run(context, "initial local run", external_reset=True)
    old_epoch = ledger.epoch(context)
    operation_id = ledger.intent(
        context, "practice_reset", {"game_id": context["game_id"]},
        request_path="/api/game/practice/reset",
    )
    ledger.finish(operation_id, "unknown", error={"code": "response_lost"})
    assert ledger.show(operation_id)["operation_status"] == "unknown"
    assert ledger.epoch(context) == old_epoch

    replacement_epoch = str(uuid.uuid4())
    # This child manually applies the two coupled T2 effects inside the real
    # ledger transaction, then exits before __exit__ can commit. It uses SQL
    # only for fault injection; production code remains untouched.
    child_script = r'''
import os, sys
from datetime import datetime, timezone
from hexudon_cli.ledger import Ledger

state_dir, operation_id, replacement_epoch = sys.argv[1:]
ledger = Ledger(state_dir=state_dir)
now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
with ledger._transaction() as db:
    row = db.execute(
        "SELECT service,game_id,auth_ref,operation_kind,status FROM operations WHERE id=?",
        (operation_id,),
    ).fetchone()
    assert row is not None and row["operation_kind"] == "practice_reset"
    assert row["status"] == "unknown"
    db.execute(
        "UPDATE operations SET status='accepted',finished_at=?,response_json='{}',error_json=NULL WHERE id=?",
        (now, operation_id),
    )
    db.execute(
        "UPDATE runs SET active=0,closed_at=?,close_reason='accepted practice reset',reset_operation_id=? "
        "WHERE service=? AND game_id=? AND auth_ref=? AND active=1",
        (now, operation_id, row["service"], row["game_id"], row["auth_ref"]),
    )
    db.execute(
        "INSERT INTO runs(service,game_id,auth_ref,epoch,active,created_at,reset_operation_id) "
        "VALUES(?,?,?,?,1,?,?)",
        (row["service"], row["game_id"], row["auth_ref"], replacement_epoch, now, operation_id),
    )
    db.execute(
        "INSERT INTO run_events(epoch,service,game_id,auth_ref,event_type,reason,receipt_ids_json,created_at) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (replacement_epoch, row["service"], row["game_id"], row["auth_ref"],
         "accepted_reset", "fault injection", "[]", now),
    )
    os._exit(73)
'''
    child_env = os.environ.copy()
    child_env["PYTHONPATH"] = str(PACKAGE_ROOT)
    child_env["PYTHONUTF8"] = "1"
    child = subprocess.run(
        [sys.executable, "-c", child_script, str(state_dir), operation_id, replacement_epoch],
        cwd=state_dir.parent, env=child_env, capture_output=True, text=True, encoding="utf-8",
        timeout=15, check=False,
    )
    assert child.returncode == 73, child.stderr or child.stdout

    # Public reads reopen and validate the SQLite ledger after the child exit.
    receipt = ledger.show(operation_id)
    assert receipt is not None
    assert receipt["operation_status"] == "unknown"
    assert receipt["dispatch_state"] == "unknown"
    assert ledger.epoch(context) == old_epoch
    heads = ledger.heads(context, "practice_reset", {"game_id": context["game_id"]})
    assert [row["id"] for row in heads] == [operation_id]
