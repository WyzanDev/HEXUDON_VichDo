"""CLI parser and output boundary tests. The parent agent runs this suite serially."""

from __future__ import annotations

import json
from types import SimpleNamespace

from hexudon_cli import __version__
from hexudon_cli import cli


def _run(monkeypatch, argv):
    import io

    stdout = io.StringIO()
    stderr = io.StringIO()
    monkeypatch.setattr(cli.sys, "stdout", stdout)
    monkeypatch.setattr(cli.sys, "stderr", stderr)
    code = cli.main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


def test_version_json_wins_over_missing_command(monkeypatch):
    code, stdout, stderr = _run(monkeypatch, ["--version", "--json"])
    assert code == 0
    assert not stderr
    result = json.loads(stdout)
    assert result["command"] == "version"
    assert result["data"] == {"version": __version__}


def test_help_skips_profile_value_that_looks_like_command(monkeypatch):
    code, stdout, stderr = _run(monkeypatch, ["-p", "submit", "status", "--help"])
    assert code == 0
    assert not stderr
    assert "hex status" in stdout
    assert "hex submit" not in stdout


def test_help_and_version_ignore_separator(monkeypatch):
    code, stdout, stderr = _run(monkeypatch, ["--", "--help"])
    assert code == 2
    assert not stdout
    assert stderr


def test_schema_json_is_wrapped_once(monkeypatch):
    code, stdout, stderr = _run(monkeypatch, ["--json", "schema", "plan"])
    assert code == 0
    assert not stderr
    result = json.loads(stdout)
    assert result["command"] == "schema plan"
    assert set(result["data"]) == {"schema"}
    assert result["data"]["schema"]["title"] == "HEXUDON API plan payload"


def test_schema_text_is_raw_schema(monkeypatch):
    code, stdout, stderr = _run(monkeypatch, ["schema", "output"])
    assert code == 0
    assert not stderr
    result = json.loads(stdout)
    assert result["title"] == "HEXUDON CLI JSON output"
    assert "schema_version" in result["properties"]


def test_json_output_conflict_is_one_json_error(monkeypatch):
    code, stdout, stderr = _run(monkeypatch, ["--json", "--output", "text", "submit"])
    assert code == 2
    assert not stderr
    result = json.loads(stdout)
    assert result["ok"] is False
    assert result["error"]["code"] == "CONFLICTING_OUTPUT_OPTIONS"
    assert result["operation_status"] == "not_sent"


def test_unknown_command_and_option_are_usage_errors_not_help(monkeypatch):
    code, stdout, stderr = _run(monkeypatch, ["--json", "submitt", "plan.json"])
    assert code == 2
    assert not stderr
    result = json.loads(stdout)
    assert result["ok"] is False
    assert result["error"]["code"] == "USAGE_ERROR"

    code, stdout, stderr = _run(monkeypatch, ["--json", "--bogus"])
    assert code == 2
    assert not stderr
    result = json.loads(stdout)
    assert result["ok"] is False
    assert result["error"]["code"] == "USAGE_ERROR"


def test_duplicate_local_option_is_rejected_before_profile_resolution(monkeypatch):
    code, stdout, stderr = _run(
        monkeypatch,
        ["--json", "receipts", "acknowledge", "not-a-uuid", "--reason", "one",
         "--reason", "two", "-p", "missing", "--yes"],
    )
    assert code == 2
    assert not stderr
    result = json.loads(stdout)
    assert result["error"]["code"] == "DUPLICATE_OPTION"


def test_option_values_do_not_select_machine_mode_or_command():
    assert not cli._machine_mode(["receipts", "acknowledge", "id", "--reason=--json"])
    assert not cli._machine_mode(["check", "--", "plan--json"])
    assert cli._guess_command(["-p", "submit", "status", "--help"]) == "status"


def test_worker_file_options_preserve_paths_starting_with_dash(monkeypatch):
    calls = []

    def fake_worker(args, budget, *, input_bytes=None, inherit_stdin=False):
        calls.append((args, inherit_stdin))
        return {}

    monkeypatch.setattr(cli, "_run_worker", fake_worker)
    cli._load_plan("-candidate.json", object())
    cli._load_snapshot("-snapshot.json", object())
    assert calls[0] == (["--op", "load-plan", "--plan=-candidate.json"], False)
    assert calls[1] == (["--op", "load-snapshot", "--snapshot=-snapshot.json"], False)


def test_text_summaries_are_short_and_include_actionable_fields():
    profiles = cli.CommandResult(data=[{"name": "local", "mode": "practice", "game_id": "demo", "active": True}])
    assert "local" in cli._human_summary("profile list", profiles, "vi")
    assert "{" not in cli._human_summary("profile list", profiles, "vi")

    status = cli.CommandResult(
        data={"phase": "open", "current_day": 0},
        target={"profile": "local", "mode": "practice", "game_id": "demo",
                "base_url": "http://127.0.0.1:9000", "adapter": "fixture-v1"},
    )
    summary = cli._human_summary("status", status, "vi")
    assert "Ngày API 0 (Ngày 1)" in summary
    assert "http://127.0.0.1:9000" in summary

    unknown = cli.CommandResult(operation_status="unknown", operation_id="receipt-1")
    summary = cli._human_summary("submit", unknown, "vi")
    assert "receipt-1" in summary
    assert "không gửi lại" in summary


def test_profile_commands_write_only_local_config(monkeypatch, tmp_path):
    config = tmp_path / "config.json"
    code, stdout, stderr = _run(
        monkeypatch,
        ["--json", "--config", str(config), "profile", "add", "local",
         "--base-url", "http://127.0.0.1:8765", "--mode", "practice", "--game", "demo",
         "--adapter", "fixture-v1"],
    )
    assert code == 0
    assert not stderr
    result = json.loads(stdout)
    assert result["ok"] is True
    assert result["data"]["name"] == "local"
    assert result["data"]["adapter"] == "fixture-v1"
    assert config.exists()


def test_status_recognizes_selecting_agents_and_blocks_preflight_submit(monkeypatch):
    state = {
        "status": "selecting_agents",
        "day": -1,
        "teams": {"54": {"types_selected": False, "agents": []}},
    }

    class FakeClient:
        def request(self, method, path, params=None):
            if path == cli._RESOURCE_PATHS["state"]:
                return {"status": 200, "data": state, "body_valid_json": True, "headers": {}}
            if path == cli._RESOURCE_PATHS["day"]:
                return {"status": 409, "data": None, "body_valid_json": True, "headers": {}}
            return {"status": 200, "data": {}, "body_valid_json": True, "headers": {}}

    context = {"profile": "fixture", "base_url": "http://127.0.0.1:8080", "mode": "practice",
               "game_id": "demo", "adapter": "fixture-v1"}
    monkeypatch.setattr(cli, "_resolve", lambda args, mutation=False: (context, "synthetic-token"))
    monkeypatch.setattr(cli, "_budget", lambda args: object())
    monkeypatch.setattr(cli, "_client", lambda context, token, budget: FakeClient())

    result = cli._dispatch_status(SimpleNamespace(timeout=20.0))
    assert result.data["phase"] == "selection"
    assert result.data["phase_known"] is True
    assert result.data["can_preflight_submit"] is False
    assert result.data["current_day"] is None


def test_phase_aliases_are_canonicalized_before_conflict_check():
    equivalent = {
        "state": {"data": {"status": "running"}},
        "day": {"data": {"phase": "open"}},
    }
    conflicting = {
        "state": {"data": {"status": "selecting_agents"}},
        "day": {"data": {"phase": "running"}},
    }
    assert cli._phase_from(equivalent) == ("open", True)
    assert cli._phase_from(conflicting) == ("unknown", False)

