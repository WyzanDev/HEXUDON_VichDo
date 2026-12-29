"""Focused real-socket and durable-ledger tests for transport and receipts.

The HTTP fixtures bind only to loopback and never target BTC.
"""

from __future__ import annotations

import gzip
import json
import multiprocessing
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import hexudon_cli.transport as transport_module
from hexudon_cli.errors import CliError
from hexudon_cli.ledger import Ledger
from hexudon_cli.transport import Budget, Client, MAX_RESPONSE_BYTES, _worker_request


class _State:
    def __init__(self):
        self.lock = threading.Lock()
        self.counts = {}
        self.posts = []
        self.redirect_followed = False

    def count(self, key):
        with self.lock:
            self.counts[key] = self.counts.get(key, 0) + 1
            return self.counts[key]


@pytest.fixture
def local_http_server():
    state = _State()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, _format, *_args):
            return

        def _respond(self, status, body, headers=None):
            headers = headers or {}
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            if body:
                self.wfile.write(body)
                self.wfile.flush()

        def do_GET(self):
            if self.path == "/retry":
                attempt = state.count("retry")
                if attempt == 1:
                    return self._respond(503, b'{"ok":false}', {"Retry-After": "0"})
                return self._respond(200, b'{"ok":true,"attempt":2}')
            if self.path == "/always-503":
                state.count("always-503")
                return self._respond(503, b'{"ok":false}', {"Retry-After": "0"})
            if self.path == "/redirect":
                state.count("redirect")
                return self._respond(302, b"", {"Location": "/redirect-target"})
            if self.path == "/redirect-target":
                state.redirect_followed = True
                return self._respond(200, b'{"followed":true}')
            if self.path == "/malformed":
                return self._respond(200, b"<html>not json</html>", {"Content-Type": "text/html"})
            if self.path == "/parent-watch":
                state.count("parent-watch")
                return self._respond(200, b'{"ok":true}')
            if self.path == "/large-gzip":
                body = gzip.compress(b"z" * (MAX_RESPONSE_BYTES + 1))
                return self._respond(200, body, {"Content-Encoding": "gzip"})
            return self._respond(200, b'{"ok":true}')

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            state.count("post")
            with state.lock:
                state.posts.append({
                    "path": self.path,
                    "body": raw,
                    "authorization": self.headers.get("Authorization"),
                })
            if self.path == "/slow-post":
                partial = b'{"ok":'
                self.send_response(200)
                self.send_header("Content-Length", str(len(partial) + 10))
                self.end_headers()
                self.wfile.write(partial)
                self.wfile.flush()
                time.sleep(2.0)
                return
            if self.path == "/echo-secret":
                return self._respond(200, b'{"message":"secret-value"}')
            return self._respond(200, b'{"ok":true}')

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    server.handle_error = lambda *_args: None
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state, f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _context(mode="practice", auth_ref="lineage-a", game_id="game-17", **extra):
    return {
        "profile": "test",
        "base_url": "https://solver.example/hexudon",
        "mode": mode,
        "game_id": game_id,
        "auth_ref": auth_ref,
        **extra,
    }


def _submit(day=1, agent_action=0):
    return {"game_id": "game-17", "day": day, "actions": [[agent_action], [-1], [5]]}


def _client(url, token="secret-value", seconds=4):
    return Client({"base_url": url}, token, Budget(seconds))


def test_budget_rejects_nonfinite_and_out_of_range_values():
    for value in (0, -1, 301, float("nan"), float("inf"), True):
        with pytest.raises(CliError) as caught:
            Budget(value)
        assert caught.value.code == "INVALID_TIMEOUT"


def test_budget_pause_excludes_human_wait_even_when_block_raises(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(transport_module.time, "monotonic", lambda: now[0])
    budget = Budget(20)
    now[0] += 3
    assert budget.remaining() == pytest.approx(17)
    with pytest.raises(RuntimeError):
        with budget.pause():
            now[0] += 900
            assert budget.remaining() == pytest.approx(17)
            with budget.pause():
                now[0] += 100
                assert budget.remaining() == pytest.approx(17)
            raise RuntimeError("prompt cancelled")
    assert budget.remaining() == pytest.approx(17)
    now[0] += 18
    with pytest.raises(CliError) as caught:
        budget.check()
    assert caught.value.code == "TIMEOUT"


def test_get_retries_one_transient_status_only(local_http_server):
    state, url = local_http_server
    result = _client(url).request("GET", "/retry")
    assert result["status"] == 200
    assert result["data"] == {"ok": True, "attempt": 2}
    assert state.counts["retry"] == 2


def test_get_never_exceeds_two_transient_attempts(local_http_server):
    state, url = local_http_server
    result = _client(url).request("GET", "/always-503")
    assert result["status"] == 503
    assert state.counts["always-503"] == 2


def test_redirect_is_returned_without_following(local_http_server):
    state, url = local_http_server
    result = _client(url).request("GET", "/redirect")
    assert result["status"] == 302
    assert state.counts["redirect"] == 1
    assert state.redirect_followed is False
    assert "location" not in result["headers"]


def test_post_is_canonical_and_never_retried_and_secret_echo_is_sanitized(local_http_server):
    state, url = local_http_server
    result = _client(url).request("POST", "/echo-secret", body={"z": 1, "a": "é"})
    assert result["status"] == 200
    assert result["body_valid_json"] is True
    assert result["data"]["message"] == "[REDACTED]"
    assert state.counts["post"] == 1
    assert state.posts[0]["authorization"] == "Bearer secret-value"
    assert state.posts[0]["body"] == '{"a":"é","z":1}'.encode("utf-8")


def test_malformed_response_is_not_returned_as_raw_text(local_http_server):
    _, url = local_http_server
    result = _client(url).request("GET", "/malformed")
    assert result["status"] == 200
    assert result["data"] is None
    assert result["body_valid_json"] is False


def test_decompressed_response_limit_applies_after_gzip(local_http_server):
    _, url = local_http_server
    with pytest.raises(CliError) as caught:
        _client(url).request("GET", "/large-gzip")
    assert caught.value.code == "RESPONSE_TOO_LARGE"
    assert caught.value.exit_code == 6


def test_post_timeout_is_unknown_and_worker_does_not_retry(local_http_server):
    state, url = local_http_server
    client = _client(url, seconds=1.2)
    with pytest.raises(CliError) as caught:
        client.request("POST", "/slow-post", body={"ok": True})
    assert caught.value.operation_status == "unknown"
    assert caught.value.exit_code == 7
    assert state.counts.get("post", 0) <= 1


def test_worker_with_closed_parent_channel_exits_before_network_dispatch(local_http_server):
    state, url = local_http_server
    mp = multiprocessing.get_context("spawn")
    result_recv, result_send = mp.Pipe(duplex=False)
    parent_watch_recv, parent_watch_send = mp.Pipe(duplex=False)
    # Simulate the parent disappearing before the worker receives its grant.
    parent_watch_send.close()
    request = {
        "method": "GET",
        "url": url + "/parent-watch",
        "params": None,
        "body_bytes": None,
        "headers": {"Accept": "application/json", "Authorization": "Bearer secret-value"},
        "socket_timeout": 2.0,
        "verify": True,
        "proxy": None,
    }
    worker = mp.Process(target=_worker_request, args=(result_send, parent_watch_recv, request))
    worker.start()
    result_send.close()
    parent_watch_recv.close()
    try:
        assert result_recv.poll(5)
        assert result_recv.recv() == ("error", "parent_gone")
        worker.join(5)
        assert not worker.is_alive()
        assert worker.exitcode == 0
        assert state.counts.get("parent-watch", 0) == 0
    finally:
        result_recv.close()
        if worker.is_alive():
            worker.terminate()
            worker.join()
        worker.close()


def test_request_path_cannot_traverse_or_change_target():
    client = _client("https://solver.example/prefix")
    for path in ("/../other", "/%2e%2e/other", "/x/%2f/y", "//evil.example/x", "/x?host=evil"):
        with pytest.raises(CliError):
            client.request("GET", path)
    with pytest.raises(CliError) as caught:
        client.request("POST", "/../other", body={"ok": True})
    assert caught.value.operation_status == "not_sent"


def test_t1_finish_unknown_receipts_and_exact_head_acknowledgement(tmp_path):
    ledger = Ledger(tmp_path)
    context = _context(mode="live")
    payload = _submit()
    first = ledger.intent(context, "submit", payload, request_path="/submit")
    assert ledger.show(first)["dispatch_state"] == "dispatch_possible"
    ledger.finish(first, "unknown", error={"code": "timeout"})

    second = ledger.intent(context, "submit", payload, ack_ids=[first])
    ledger.finish(second, "rejected", response={"ok": False})
    assert [r["id"] for r in ledger.heads(context, "submit", payload)] == [first]

    with pytest.raises(CliError) as caught:
        ledger.intent(context, "submit", payload)
    assert caught.value.code == "UNKNOWN_OUTCOME_HOLD"
    assert caught.value.details["required_ack_ids"] == [first]


def test_unknown_child_head_keeps_unknown_ancestor_after_accepted_child(tmp_path):
    ledger = Ledger(tmp_path)
    context = _context(mode="competitive")
    payload = _submit(day=2, agent_action=0)
    accepted = ledger.intent(context, "submit", payload)
    ledger.finish(accepted, "accepted", response={"accepted": True})

    unknown = ledger.intent(context, "submit", _submit(day=2, agent_action=1), replace=True)
    ledger.finish(unknown, "unknown")
    assert [r["id"] for r in ledger.heads(context, "submit", payload)] == [unknown]

    child = ledger.intent(context, "submit", _submit(day=2, agent_action=2), ack_ids=[unknown])
    ledger.finish(child, "accepted", response={"accepted": True})
    heads = ledger.heads(context, "submit", payload)
    assert [r["id"] for r in heads] == [unknown]
    assert ledger.show(unknown)["operation_status"] == "unknown"


def test_accepted_replacement_chain_reduces_to_latest_incumbent(tmp_path):
    ledger = Ledger(tmp_path)
    context = _context(mode="competitive")
    first = ledger.intent(context, "submit", _submit(day=3, agent_action=0))
    ledger.finish(first, "accepted")
    second = ledger.intent(context, "submit", _submit(day=3, agent_action=1), replace=True)
    ledger.finish(second, "accepted")
    third = ledger.intent(context, "submit", _submit(day=3, agent_action=2), replace=True)
    assert ledger.show(third)["parent_receipt_ids"] == [second]


def test_cross_kind_accepted_receipt_does_not_block_submit(tmp_path):
    ledger = Ledger(tmp_path)
    context = _context()
    types_id = ledger.intent(context, "types", [0, 1, 0], request_path="/agent-types")
    ledger.finish(types_id, "accepted")
    submit_id = ledger.intent(context, "submit", _submit())
    assert ledger.show(submit_id)["operation_kind"] == "submit"


def test_accepted_reset_epoch_changes_only_in_t2_and_does_not_clear_late_submit_hold(tmp_path):
    ledger = Ledger(tmp_path)
    context = _context()
    payload = _submit(day=0)
    prior_epoch = ledger.epoch(context)
    late_submit = ledger.intent(context, "submit", payload)
    ledger.finish(late_submit, "unknown")

    reset = ledger.intent(context, "practice_reset", {"game_id": "game-17"}, request_path="/practice/reset")
    assert ledger.epoch(context) == prior_epoch
    ledger.finish(reset, "accepted", response={"ok": True})
    assert ledger.epoch(context) != prior_epoch
    assert [r["id"] for r in ledger.heads(context, "submit", payload)] == [late_submit]


def test_local_types_acknowledgement_is_one_use_and_does_not_change_unknown_outcome(tmp_path):
    ledger = Ledger(tmp_path)
    context = _context()
    types_id = ledger.intent(context, "types", [0, 1, 0])
    ledger.finish(types_id, "unknown")
    ledger.acknowledge([types_id], "verified current selection outside CLI", context)

    submit_id = ledger.intent(context, "submit", _submit())
    assert ledger.show(submit_id)["risk_ack_ids"] == [types_id]
    assert ledger.show(types_id)["operation_status"] == "unknown"
    with pytest.raises(CliError) as caught:
        ledger.intent(context, "submit", _submit(day=1))
    assert caught.value.code == "UNKNOWN_OUTCOME_HOLD"


def test_new_run_acknowledges_unknown_reset_without_retiring_it(tmp_path):
    ledger = Ledger(tmp_path)
    context = _context()
    reset = ledger.intent(context, "practice_reset", {"game_id": "game-17"})
    ledger.finish(reset, "unknown")
    ledger.new_run(context, "I reset the practice game on the host", ack_reset_ids=[reset])
    payload = _submit(day=0)
    submit_id = ledger.intent(context, "submit", payload)
    assert ledger.show(submit_id)["risk_ack_ids"] == [reset]
    assert ledger.show(reset)["operation_status"] == "unknown"


def test_new_run_requires_explicit_external_reset_evidence(tmp_path):
    ledger = Ledger(tmp_path)
    context = _context()
    payload = _submit(day=0)
    first = ledger.intent(context, "submit", payload)
    ledger.finish(first, "accepted")
    with pytest.raises(CliError) as caught:
        ledger.new_run(context, "no reset evidence")
    assert caught.value.code == "RESET_EVIDENCE_REQUIRED"
    with pytest.raises(CliError) as duplicate:
        ledger.intent(context, "submit", payload)
    assert duplicate.value.code == "PRACTICE_ALREADY_SUBMITTED"

    previous_epoch = ledger.epoch(context)
    ledger.new_run(context, "reset on the host", external_reset=True)
    assert ledger.epoch(context) != previous_epoch


def test_verified_principal_merge_unions_unknown_and_accepted_heads(tmp_path):
    ledger = Ledger(tmp_path)
    slot_a = _context(mode="competitive", auth_ref="lineage-a")
    slot_b = _context(mode="competitive", auth_ref="lineage-b")
    payload = _submit(day=4)
    unknown = ledger.intent(slot_a, "submit", payload)
    ledger.finish(unknown, "unknown")
    accepted = ledger.intent(slot_b, "submit", payload)
    ledger.finish(accepted, "accepted")

    ledger.bind_principal(slot_a, "verified-team-17", "authenticated status endpoint")
    ledger.bind_principal(slot_b, "verified-team-17", "authenticated status endpoint")
    assert [r["id"] for r in ledger.heads(slot_a, "submit", payload)] == [unknown]
    summary = ledger.guard(slot_a, "submit", payload, ack_ids=[unknown])
    assert [r["id"] for r in summary["accepted_heads"]] == [accepted]
    child = ledger.intent(slot_a, "submit", payload, ack_ids=[unknown])
    assert accepted in ledger.show(child)["parent_receipt_ids"]
    assert ledger.show(unknown)["operation_status"] == "unknown"


def test_journal_corruption_fails_closed(tmp_path):
    ledger = Ledger(tmp_path)
    ledger.state_dir.mkdir(parents=True, exist_ok=True)
    ledger.db_path.write_bytes(b"not sqlite")
    with pytest.raises(CliError) as caught:
        ledger.intent(_context(), "submit", _submit())
    assert caught.value.code == "JOURNAL_CORRUPT"
    assert caught.value.exit_code == 8


def _hold_ledger_lock(state_dir, context, started, release):
    from hexudon_cli.transport import Budget as ChildBudget

    with Ledger(state_dir).lock(context, ChildBudget(5)):
        started.set()
        release.wait(5)


def test_mutation_lock_is_shared_across_processes(tmp_path):
    context = _context()
    mp = multiprocessing.get_context("spawn")
    started = mp.Event()
    release = mp.Event()
    process = mp.Process(target=_hold_ledger_lock, args=(str(tmp_path), context, started, release))
    process.start()
    try:
        assert started.wait(5)
        with pytest.raises(CliError) as caught:
            with Ledger(tmp_path).lock(context, Budget(0.2)):
                pytest.fail("a second process acquired the same mutation lock")
        assert caught.value.code == "MUTATION_LOCKED"
    finally:
        release.set()
        process.join(5)
        if process.is_alive():
            process.terminate()
            process.join()
