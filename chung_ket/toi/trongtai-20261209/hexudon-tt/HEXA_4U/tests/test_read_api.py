import json
import os
import subprocess
import sys
import threading
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from hexudon_cli import api
from hexudon_cli.errors import CliError
from hexudon_cli.transport import Budget


class RecordingClient:
    def __init__(self, response=None, error=None):
        self.calls = []
        self.response = response or {
            "status": 200, "data": {"ok": True}, "headers": {"content-type": "application/json"},
            "body_valid_json": True,
        }
        self.error = error

    def request(self, method, path, params=None, body=None):
        self.calls.append((method, path, params, body))
        if self.error:
            raise self.error
        return self.response


def test_resource_paths_are_immutable_and_reads_issue_only_get():
    assert api.READ_API_VERSION == 1
    with pytest.raises(TypeError):
        api.RESOURCE_PATHS["other"] = "/other"
    client = RecordingClient()

    response = api.read_resource(client, "config", "game-1")

    assert response["status"] == 200
    assert client.calls == [("GET", "/api/game/config", {"game_id": "game-1"}, None)]


@pytest.mark.parametrize("resource", ["unknown", "/api/game/config", "https://evil.example/api/game/config", "../config"])
def test_unknown_resources_are_rejected_before_transport(resource):
    client = RecordingClient()
    with pytest.raises(CliError):
        api.read_resource(client, resource, "game")
    assert client.calls == []


@pytest.mark.parametrize("path", [
    "/api/game/unknown", "https://evil.example/api/game/config", "//evil.example/api/game/config",
    "/api/game/config?next=https://evil.example", "/prefix/api/game/config",
])
def test_unlisted_paths_are_rejected_before_transport(path):
    client = RecordingClient()
    with pytest.raises(CliError):
        api.read_path(client, path, "game")
    assert client.calls == []


@pytest.mark.parametrize("game_id", ["", "x" * 257, "bad\nvalue", "bad\x85value", None, 3])
def test_game_id_validation(game_id):
    client = RecordingClient()
    with pytest.raises(CliError):
        api.read_path(client, api.RESOURCE_PATHS["board"], game_id)
    assert client.calls == []


def test_raw_http_response_and_transport_errors_are_preserved():
    raw = {"status": 404, "data": {"detail": "missing"}, "headers": {}, "body_valid_json": True}
    client = RecordingClient(response=raw)
    assert api.read_resource(client, "board", "g") is raw
    assert client.calls[0][0] == "GET"
    failure = CliError("NETWORK_UNAVAILABLE", "unreachable", 5)
    with pytest.raises(CliError) as caught:
        api.read_resource(RecordingClient(error=failure), "board", "g")
    assert caught.value is failure


def test_readclient_creates_per_read_budget_but_reuses_injected_budget(monkeypatch):
    made = []

    class CaptureClient:
        def __init__(self, context, token, budget):
            made.append((context, token, budget))

        def request(self, method, path, params=None, body=None):
            return {"status": 200, "data": {"ok": True}, "headers": {}, "body_valid_json": True}

    monkeypatch.setattr(api, "Client", CaptureClient)
    reader = api.ReadClient("https://EXAMPLE.com/prefix/", "secret-token")
    reader.read("board", "g")
    reader.read("board", "g")
    assert made[0][2] is not made[1][2]
    assert made[0][0]["base_url"] == "https://example.com/prefix"
    assert "secret-token" not in repr(reader)

    made.clear()
    shared = Budget(10)
    reader = api.ReadClient("https://example.com", "secret-token", budget=shared)
    reader.read("state", "g")
    reader.read("state", "g")
    assert made[0][2] is shared and made[1][2] is shared


def test_readclient_passes_ca_file_and_proxy_to_transport(monkeypatch, tmp_path):
    captured = []

    class CaptureClient:
        def __init__(self, context, token, budget):
            captured.append((context, token))

        def request(self, method, path, params=None, body=None):
            return {"status": 200, "data": {}, "headers": {}, "body_valid_json": True}

    monkeypatch.setattr(api, "Client", CaptureClient)
    ca_path = tmp_path / "ca.pem"
    reader = api.ReadClient(
        "https://example.com", "local-token", ca_file=ca_path, proxy="http://proxy.example:8080"
    )
    reader.read("board", "g")
    assert captured[0][0]["ca_file"] == str(ca_path)
    assert captured[0][0]["proxy"] == "http://proxy.example:8080"


@pytest.mark.parametrize("ca_file", [b"ca.pem", "", "   ", 12])
def test_readclient_rejects_invalid_ca_file(ca_file):
    with pytest.raises(CliError) as caught:
        api.ReadClient("https://example.com", "token", ca_file=ca_file)
    assert caught.value.code == "INVALID_CA_FILE"


def test_readclient_does_not_expose_mutation_methods():
    reader = api.ReadClient("https://example.com", "secret-token")
    assert not any(hasattr(reader, name) for name in ("post", "submit", "reset"))


def test_importing_public_read_api_does_not_import_cli_profiles_or_ledger():
    package_src = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
    code = (
        "import sys; sys.path.insert(0, {!r}); import hexudon_cli.api; "
        "assert not any(name in sys.modules for name in "
        "('hexudon_cli.cli', 'hexudon_cli.profiles', 'hexudon_cli.ledger'))"
    ).format(package_src)
    subprocess.run([sys.executable, "-c", code], check=True)


class _ReadHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        _ReadHandler.last_request = (self.path, self.headers.get("Authorization"))
        payload = json.dumps({"resource": "board", "game_id": parse_qs(urlsplit(self.path).query)["game_id"][0]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        _ReadHandler.post_called = True
        self.send_error(405)

    def log_message(self, format, *args):
        pass


def test_real_localhost_get_uses_transport_prefix_and_keeps_token_out_of_response():
    _ReadHandler.last_request = None
    _ReadHandler.post_called = False
    server = HTTPServer(("127.0.0.1", 0), _ReadHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        reader = api.ReadClient(
            "http://127.0.0.1:{}/prefix".format(server.server_address[1]), "local-test-secret", timeout=5
        )
        result = reader.read("board", "safe-game-id")
        assert result["status"] == 200
        assert result["data"] == {"resource": "board", "game_id": "safe-game-id"}
        assert result["body_valid_json"] is True
        assert result["headers"]["content-type"] == "application/json"
        assert parsedate_to_datetime(result["headers"]["date"]) is not None
        path, authorization = _ReadHandler.last_request
        assert path == "/prefix/api/game/board?game_id=safe-game-id"
        assert authorization == "Bearer local-test-secret"
        assert "local-test-secret" not in repr(reader)
        assert "local-test-secret" not in repr(result)
        assert not _ReadHandler.post_called
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
