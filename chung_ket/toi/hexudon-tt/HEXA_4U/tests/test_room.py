"""Stage-one room tool regression tests with a loopback-only server."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest


ROOT = Path(__file__).resolve().parents[1]


def load_module(module_name, filename):
    """Load a room script under a test-specific module name."""
    spec = importlib.util.spec_from_file_location(module_name, ROOT / "room" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeServer:
    """Scriptable HTTP server that binds only to loopback."""

    def __init__(self):
        self.responses = {}
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def _respond(self):
                parsed = urlsplit(self.path)
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length) if self.command == "POST" else b""
                outer.requests.append((self.command, parsed.path, parsed.query, dict(self.headers), body))
                configured = outer.responses.get((self.command, parsed.path), (200, {}, 0))
                status, data, delay = configured if len(configured) == 3 else (*configured, 0)
                if delay:
                    time.sleep(delay)
                try:
                    raw = json.dumps(data).encode("utf-8")
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            do_GET = _respond
            do_POST = _respond

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def env(tmp_path, monkeypatch):
    server = FakeServer()
    monkeypatch.setenv("HEX_ROOM_DIR", str(tmp_path))
    config = {
        "base_url": server.url,
        "token": "test-token-abc",
        "game_id": "g1",
        "http_timeout_seconds": 0.15,
    }
    (tmp_path / "config.json").write_text(json.dumps(config), encoding="utf-8")
    sample = json.loads((ROOT / "examples" / "snapshot.json").read_text(encoding="utf-8"))
    config_data = sample["responses"]["config"]["data"]
    board_data = sample["responses"]["board"]["data"]
    day_data = sample["responses"]["day"]["data"]
    state_data = sample["responses"]["state"]["data"]
    for data in (config_data, board_data, day_data, state_data):
        data["game_id"] = "g1"
    day_data["day"] = 0
    server.responses = {
        ("GET", "/api/game/config"): (200, config_data),
        ("GET", "/api/game/board"): (200, board_data),
        ("GET", "/api/game/day"): (200, day_data),
        ("GET", "/api/game/state"): (200, state_data),
        ("POST", "/api/game/practice/actions"): (200, {"ok": True}),
        ("POST", "/api/game/agent-types"): (200, {"ok": True}),
    }
    yield tmp_path, server, config_data, board_data, day_data, state_data
    server.close()


def get_module():
    return load_module("room_get_test", "get.py")


def send_module():
    return load_module("room_send_test", "send.py")


def prepare_day_answer(path, filename="answer.json"):
    """Write the shipped valid wait plan for the fixture game."""
    (path / "answer").mkdir(exist_ok=True)
    plan = json.loads((ROOT / "examples" / "plan.json").read_text(encoding="utf-8"))
    plan["game_id"] = "g1"
    (path / "answer" / filename).write_text(json.dumps(plan), encoding="utf-8")
    return plan


def test_get_saves_resources_and_hides_token(env, capsys):
    path, server, *_ = env
    module = get_module()
    state = module.run_get(module.load_config())
    state_text = (path / "state.json").read_text(encoding="utf-8")
    output = capsys.readouterr().out
    assert set(state["responses"]) == {"config", "board", "day", "state"}
    assert "test-token-abc" not in state_text + output
    assert server.requests[0][3]["Authorization"] == "Bearer test-token-abc"
    # Cloudflare rejects urllib's default agent with error 1010.
    assert all(not r[3]["User-Agent"].startswith("Python-urllib") for r in server.requests)


def test_get_409_retains_day_and_records_status(env):
    _, server, *_ = env
    module = get_module()
    state = module.run_get(module.load_config())
    previous_day = state["responses"]["day"]
    server.responses[("GET", "/api/game/day")] = (409, {"detail": "not ready"})
    state = module.run_get(module.load_config())
    assert state["responses"]["day"] == previous_day
    assert state["last_get"]["day"]["status"] == 409


def test_get_changed_map_fingerprint_clears_other_responses(env):
    _, server, config_data, *_ = env
    module = get_module()
    module.run_get(module.load_config())
    changed = json.loads(json.dumps(config_data))
    map_data = changed["map"]
    if isinstance(map_data, dict):
        map_data["changed_for_test"] = True
    else:
        changed["map"] = list(map_data) + ["changed-for-test"]
    server.responses[("GET", "/api/game/config")] = (200, changed)
    # Board and day fail this time: entries from the old map must not survive; fresh /state is kept.
    server.responses[("GET", "/api/game/board")] = (409, {"detail": "not open"})
    server.responses[("GET", "/api/game/day")] = (409, {"detail": "not open"})
    state = module.run_get(module.load_config())
    assert state["responses"]["config"]["data"] == changed
    assert "board" not in state["responses"]
    assert "day" not in state["responses"]
    assert "state" in state["responses"]


def test_get_changed_map_keeps_fresh_responses_from_same_run(env):
    _, server, config_data, *_ = env
    module = get_module()
    module.run_get(module.load_config())
    changed = json.loads(json.dumps(config_data))
    changed["map"]["changed_for_test"] = True
    server.responses[("GET", "/api/game/config")] = (200, changed)
    state = module.run_get(module.load_config())
    assert set(state["responses"]) == {"config", "board", "day", "state"}


def test_get_practice_reset_to_selection_drops_stale_day(env, capsys):
    """After a practice reset /day is 409 and /state says selecting_agents: the old day must not be solved."""
    path, server, config_data, board_data, day_data, state_data = env
    module = get_module()
    state = module.run_get(module.load_config())
    assert module.phase(state) == "day"
    server.responses[("GET", "/api/game/day")] = (409, {"detail": "selecting"})
    server.responses[("GET", "/api/game/state")] = (200, {"status": "selecting_agents", "day": -1})
    state = module.run_get(module.load_config())
    assert "day" not in state["responses"]
    assert module.phase(state) == "types"
    assert "chọn xe" in capsys.readouterr().out


def test_phase_prefers_state_selection_over_kept_day(env):
    path, *_ = env
    module = get_module()
    state = module.run_get(module.load_config())
    state["responses"]["state"] = {"ok": True, "status": 200, "data": {"status": "selecting_agents", "day": -1}}
    assert module.phase(state) == "types"


def test_get_day_change_with_failed_day_drops_old_day(env):
    _, server, *_ = env
    module = get_module()
    module.run_get(module.load_config())
    server.responses[("GET", "/api/game/day")] = (500, {"detail": "boom"})
    server.responses[("GET", "/api/game/state")] = (200, {"status": "in_progress", "day": 3})
    state = module.run_get(module.load_config())
    assert "day" not in state["responses"]


def test_get_changed_game_id_resets_state(env):
    path, server, *_ = env
    module = get_module()
    module.run_get(module.load_config())
    config_path = path / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["game_id"] = "g2"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    state = module.run_get(module.load_config())
    assert state["game_id"] == "g2"
    assert state["responses"]["config"]["data"]["game_id"] == "g1"


def test_get_endpoint_timeout_does_not_block_other_responses(env):
    _, server, *_ = env
    server.responses[("GET", "/api/game/state")] = (200, {}, 0.35)
    module = get_module()
    state = module.run_get(module.load_config())
    assert "config" in state["responses"]
    assert "board" in state["responses"]
    assert state["last_get"]["state"]["status"] is None


def test_send_day_posts_valid_answer_once(env):
    _, server, *_ = env
    module = get_module()
    module.run_get(module.load_config())
    plan = prepare_day_answer(env[0])
    assert send_module().run_send(send_module().load_config()) == 0
    posts = [request for request in server.requests if request[0] == "POST"]
    assert len(posts) == 1
    assert posts[0][1] == "/api/game/practice/actions"
    assert json.loads(posts[0][4]) == plan


def test_send_invalid_answer_falls_back_to_valid_backup(env):
    path, server, *_ = env
    module = get_module()
    module.run_get(module.load_config())
    valid_plan = prepare_day_answer(path, "backup.json")
    invalid_plan = json.loads(json.dumps(valid_plan))
    invalid_plan["actions"][0] = invalid_plan["actions"][0][:-1]
    (path / "answer" / "answer.json").write_text(json.dumps(invalid_plan), encoding="utf-8")
    assert send_module().run_send(send_module().load_config()) == 0
    posts = [request for request in server.requests if request[0] == "POST"]
    assert len(posts) == 1
    assert json.loads(posts[0][4]) == valid_plan


def test_send_missing_answers_returns_one_without_post(env):
    _, server, *_ = env
    get_module().run_get(get_module().load_config())
    (env[0] / "answer").mkdir()
    assert send_module().run_send(send_module().load_config()) == 1
    assert not any(request[0] == "POST" for request in server.requests)


def test_send_live_day_mismatch_refuses_post(env):
    _, server, *_ = env
    get_module().run_get(get_module().load_config())
    prepare_day_answer(env[0])
    server.responses[("GET", "/api/game/day")] = (200, {"day": 1})
    assert send_module().run_send(send_module().load_config()) == 1
    assert not any(request[0] == "POST" for request in server.requests)


def test_send_types_after_409_posts_to_types_endpoint(env):
    path, server, *_ = env
    get_module().run_get(get_module().load_config())
    state_path = path / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["responses"].pop("day")
    state_path.write_text(json.dumps(state), encoding="utf-8")
    server.responses[("GET", "/api/game/day")] = (409, {"detail": "selecting"})
    (path / "answer").mkdir()
    (path / "answer" / "answer.json").write_text(json.dumps({"game_id": "g1", "types": [0, 0, 1]}), encoding="utf-8")
    assert send_module().run_send(send_module().load_config()) == 0
    assert any(request[0] == "POST" and request[1] == "/api/game/agent-types" for request in server.requests)


def test_send_types_refuses_when_server_reports_day_started(env):
    path, server, *_ = env
    get_module().run_get(get_module().load_config())
    state_path = path / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["responses"].pop("day")
    state_path.write_text(json.dumps(state), encoding="utf-8")
    server.responses[("GET", "/api/game/day")] = (200, {"day": 0})
    (path / "answer").mkdir()
    (path / "answer" / "answer.json").write_text(json.dumps({"game_id": "g1", "types": [0, 0, 1]}), encoding="utf-8")
    assert send_module().run_send(send_module().load_config()) == 1
    assert not any(request[0] == "POST" for request in server.requests)


def test_send_422_and_no_response_codes_and_one_post(env):
    path, server, *_ = env
    get_module().run_get(get_module().load_config())
    prepare_day_answer(path)
    server.responses[("POST", "/api/game/practice/actions")] = (422, {"detail": [{"msg": "bad"}]})
    module = send_module()
    assert module.run_send(module.load_config()) == 3
    server.responses[("POST", "/api/game/practice/actions")] = (200, {"ok": True}, 0.4)
    assert module.run_send(module.load_config()) == 4
    posts = [request for request in server.requests if request[0] == "POST"]
    assert len(posts) == 2


def test_atomic_write_leaves_no_temporary_file(env):
    path, *_ = env
    from room.common import atomic_write_json

    atomic_write_json(path / "test.json", {"ready": True})
    assert not list(path.glob("test.json.tmp-*"))


def test_get_script_runs_as_subprocess(env):
    path, *_ = env
    environment = os.environ.copy()
    environment["HEX_ROOM_DIR"] = str(path)
    result = subprocess.run([sys.executable, str(ROOT / "room" / "get.py")], cwd=path, env=environment, capture_output=True, text=True, timeout=5)
    assert result.returncode == 0
    assert (path / "state.json").exists()


def test_send_script_runs_as_subprocess(env):
    path, server, *_ = env
    get_module().run_get(get_module().load_config())
    state_path = path / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["responses"].pop("day")
    state_path.write_text(json.dumps(state), encoding="utf-8")
    (path / "answer").mkdir()
    (path / "answer" / "answer.json").write_text(json.dumps({"game_id": "g1", "types": [0, 0, 1]}), encoding="utf-8")
    server.responses[("GET", "/api/game/day")] = (409, {"detail": "select"})
    environment = os.environ.copy()
    environment["HEX_ROOM_DIR"] = str(path)
    result = subprocess.run([sys.executable, str(ROOT / "room" / "send.py")], cwd=path, env=environment, capture_output=True, text=True, timeout=5)
    assert result.returncode == 0


def _configure_solver(path, **slots):
    """Set a short solve budget and requested fake solver commands."""
    config_path = path / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["solve_seconds"] = 1.5
    config.setdefault("solvers", {}).update(slots)
    config_path.write_text(json.dumps(config), encoding="utf-8")


def _solver(path, name, source):
    """Write a fake Python solver into the room directory."""
    target = path / name
    target.write_text(source, encoding="utf-8")
    return ["python", name]


def test_fallback_types_and_day_validate(env):
    path, *_ = env
    get_module().run_get(get_module().load_config())
    for mode in ("types", "day"):
        state = json.loads((path / "state.json").read_text(encoding="utf-8"))
        if mode == "types":
            state["responses"]["day"]["data"].pop("day", None)
        state_bytes = json.dumps(state).encode("utf-8")
        result = subprocess.run([sys.executable, str(ROOT / "room" / "solver" / "fallback.py"), mode], input=state_bytes,
                                capture_output=True, cwd=path, timeout=3)
        assert result.returncode == 0
        body = json.loads(result.stdout)
        answer_dir = path / "answer"
        answer_dir.mkdir(exist_ok=True)
        answer_path = answer_dir / "answer.json"
        answer_path.write_text(json.dumps(body), encoding="utf-8")
        cfg = send_module().load_config()
        assert send_module().validate_file(cfg, json.loads(state_bytes), answer_path)[0]


def test_sol_clears_stale_and_writes_backup_and_main(env):
    path, *_ = env
    get_module().run_get(get_module().load_config())
    answer_dir = path / "answer"
    answer_dir.mkdir()
    for name in ("answer.json", "backup.json", "x.tmp-1"):
        (answer_dir / name).write_text("stale", encoding="utf-8")
    backup = _solver(path, "backup_fake.py", "import json,sys\ns=json.load(sys.stdin); d=s['responses']['day']['data']; print(json.dumps({'game_id':s['game_id'],'day':d['day'],'actions':[[-s['responses']['config']['data']['daySteps'][d['day']]] for _ in d['agents']]}))\n")
    main = _solver(path, "main_fake.py", "import json,sys\ns=json.load(sys.stdin); d=s['responses']['day']['data']; print(json.dumps({'game_id':s['game_id'],'day':d['day'],'actions':[[-s['responses']['config']['data']['daySteps'][d['day']]] for _ in d['agents']]}))\n")
    _configure_solver(path, day_backup=backup, day_main=main)
    sol = load_module("room_sol_test", "sol.py")
    assert sol.main(sol.load_config()) == 0
    assert (answer_dir / "backup.json").exists() and (answer_dir / "answer.json").exists()
    assert not (answer_dir / "x.tmp-1").exists()


def test_sol_timeout_kills_solver_and_keeps_backup(env):
    path, *_ = env
    get_module().run_get(get_module().load_config())
    valid = json.loads((ROOT / "examples" / "plan.json").read_text(encoding="utf-8"))
    valid["game_id"] = "g1"
    backup = _solver(path, "backup_fake.py", f"import json; print({json.dumps(json.dumps(valid))})\n")
    marker = path / "solver_pid"
    main = _solver(path, "slow_fake.py", f"import os,time; open({str(marker)!r},'w').write(str(os.getpid())); time.sleep(30)\n")
    _configure_solver(path, day_backup=backup, day_main=main)
    sol = load_module("room_sol_timeout_test", "sol.py")
    started = time.monotonic()
    assert sol.main(sol.load_config()) == 0
    assert time.monotonic() - started < 3.5
    assert (path / "answer" / "backup.json").exists()
    assert not (path / "answer" / "answer.json").exists()
    if marker.exists():
        pid = int(marker.read_text())
        probe = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                               capture_output=True, text=True)
        assert str(pid) not in probe.stdout


def test_sol_garbage_main_uses_backup_for_post(env):
    path, server, *_ = env
    get_module().run_get(get_module().load_config())
    valid = json.loads((ROOT / "examples" / "plan.json").read_text(encoding="utf-8"))
    valid["game_id"] = "g1"
    backup = _solver(path, "backup_fake.py", f"print({json.dumps(json.dumps(valid))})\n")
    main = _solver(path, "garbage.py", "print('garbage')\n")
    _configure_solver(path, day_backup=backup, day_main=main)
    sol = load_module("room_sol_garbage_test", "sol.py")
    import sys as system
    original = system.argv
    system.argv = ["sol.py", "-s"]
    try:
        assert sol.main(sol.load_config()) == 0
    finally:
        system.argv = original
    assert not (path / "answer" / "answer.json").exists()
    post = [r for r in server.requests if r[0] == "POST"]
    assert len(post) == 1 and json.loads(post[0][4]) == valid


@pytest.mark.parametrize("types_phase", [False, True])
def test_sol_get_send_posts_main_body(env, types_phase):
    path, server, *_ = env
    if types_phase:
        server.responses[("GET", "/api/game/day")] = (409, {"detail": "selecting"})
    else:
        server.responses[("GET", "/api/game/day")] = (200, env[4])
    if not types_phase:
        get_module().run_get(get_module().load_config())
    payload = {"game_id": "g1", "types": [0, 0, 0]} if types_phase else json.loads((ROOT / "examples" / "plan.json").read_text(encoding="utf-8"))
    payload["game_id"] = "g1"
    source = f"import json; print({json.dumps(json.dumps(payload))})\n"
    slot = "types_main" if types_phase else "day_main"
    key = "types_backup" if types_phase else "day_backup"
    _configure_solver(path, **{slot: _solver(path, "main_fake.py", source), key: []})
    sol = load_module("room_sol_flow_test", "sol.py")
    import sys as system
    original = system.argv
    system.argv = ["sol.py", "-g", "-s"]
    try:
        assert sol.main(sol.load_config()) == 0
    finally:
        system.argv = original
    posts = [r for r in server.requests if r[0] == "POST"]
    expected_path = "/api/game/agent-types" if types_phase else "/api/game/practice/actions"
    assert len(posts) == 1 and posts[0][1] == expected_path and json.loads(posts[0][4]) == payload


def test_sol_full_flow_as_subprocess(env):
    path, server, *_ = env
    source = "import json,sys; s=json.load(sys.stdin); d=s['responses']['day']['data']; print(json.dumps({'game_id':s['game_id'],'day':d['day'],'actions':[[-s['responses']['config']['data']['daySteps'][d['day']]] for _ in d['agents']]}))\n"
    _configure_solver(path, day_main=_solver(path, "main_fake.py", source), day_backup=[])
    environment = os.environ.copy()
    environment["HEX_ROOM_DIR"] = str(path)
    result = subprocess.run([sys.executable, str(ROOT / "room" / "sol.py"), "-g", "-s"], cwd=path,
                            env=environment, capture_output=True, text=True, timeout=6)
    assert result.returncode == 0
    posts = [r for r in server.requests if r[0] == "POST"]
    assert len(posts) == 1 and posts[0][1] == "/api/game/practice/actions"


def _wait_plan(path):
    """Return a valid all-wait plan for the fixture snapshot."""
    plan = json.loads((ROOT / "examples" / "plan.json").read_text(encoding="utf-8"))
    plan["game_id"] = "g1"
    return plan


def _run_sol(path, *args, timeout=6):
    """Run sol.py against a prepared temporary room."""
    environment = os.environ.copy()
    environment["HEX_ROOM_DIR"] = str(path)
    return subprocess.run([sys.executable, str(ROOT / "room" / "sol.py"), *args], cwd=path,
                          env=environment, capture_output=True, text=True, timeout=timeout)


def test_sol_streaming_timeout_keeps_latest_and_kills_process(env):
    path, *_ = env
    get_module().run_get(get_module().load_config())
    plan_a = _wait_plan(path)
    plan_b = json.loads(json.dumps(plan_a))
    plan_b["actions"][0] = [-1, -3]
    marker = path / "stream_pid"
    source = (
        "import json,os,sys,time\n"
        f"open({str(marker)!r}, 'w').write(str(os.getpid()))\n"
        f"print({json.dumps(json.dumps(plan_a))}, flush=True)\n"
        "time.sleep(0.2)\n"
        f"print({json.dumps(json.dumps(plan_b))}, flush=True)\n"
        "time.sleep(30)\n"
    )
    _configure_solver(path, day_backup=[], day_main=_solver(path, "stream.py", source))
    started = time.monotonic()
    result = _run_sol(path, timeout=5)
    assert time.monotonic() - started < 3.5
    assert result.returncode == 0
    assert json.loads((path / "answer" / "answer.json").read_text(encoding="utf-8")) == plan_b
    pid = int(marker.read_text())
    probe = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True)
    assert str(pid) not in probe.stdout


def test_sol_streaming_invalid_candidate_preserves_last_valid(env):
    path, *_ = env
    get_module().run_get(get_module().load_config())
    valid = _wait_plan(path)
    invalid = json.loads(json.dumps(valid))
    invalid["actions"][0] = [99]
    source = (f"import json,time; print({json.dumps(json.dumps(valid))}, flush=True); "
              f"time.sleep(0.2); print({json.dumps(json.dumps(invalid))}, flush=True)\n")
    _configure_solver(path, day_backup=[], day_main=_solver(path, "stream_invalid.py", source))
    result = _run_sol(path)
    assert json.loads((path / "answer" / "answer.json").read_text(encoding="utf-8")) == valid
    assert "bỏ qua" in result.stdout


def test_sol_pretty_json_at_exit_is_supported(env):
    path, *_ = env
    get_module().run_get(get_module().load_config())
    plan = _wait_plan(path)
    source = f"import json; print(json.dumps({json.dumps(plan)}, indent=2))\n"
    _configure_solver(path, day_backup=[], day_main=_solver(path, "pretty.py", source))
    result = _run_sol(path)
    assert result.returncode == 0
    assert json.loads((path / "answer" / "answer.json").read_text(encoding="utf-8")) == plan


def test_sol_garbage_only_uses_backup_for_post(env):
    path, server, *_ = env
    get_module().run_get(get_module().load_config())
    valid = _wait_plan(path)
    backup = f"print({json.dumps(json.dumps(valid))}, flush=True)\n"
    _configure_solver(path, day_backup=_solver(path, "backup_stream.py", backup),
                      day_main=_solver(path, "garbage_only.py", "print('garbage', flush=True)\n"))
    result = _run_sol(path, "-s")
    assert result.returncode == 0
    assert not (path / "answer" / "answer.json").exists()
    posts = [request for request in server.requests if request[0] == "POST"]
    assert len(posts) == 1 and json.loads(posts[0][4]) == valid


def test_sol_get_send_streaming_posts_last_valid_once(env):
    path, server, *_ = env
    valid_a = _wait_plan(path)
    valid_b = json.loads(json.dumps(valid_a))
    valid_b["actions"][0] = [-1, -3]
    source = (f"import json,time; print({json.dumps(json.dumps(valid_a))}, flush=True); "
              f"time.sleep(0.2); print({json.dumps(json.dumps(valid_b))}, flush=True)\n")
    _configure_solver(path, day_backup=[], day_main=_solver(path, "stream_post.py", source))
    result = _run_sol(path, "-g", "-s")
    assert result.returncode == 0
    posts = [request for request in server.requests if request[0] == "POST"]
    assert len(posts) == 1 and json.loads(posts[0][4]) == valid_b


def test_sol_types_phase_streaming_accepts_valid_types(env):
    path, server, *_ = env
    get_module().run_get(get_module().load_config())
    state_path = path / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["responses"].pop("day")
    state_path.write_text(json.dumps(state), encoding="utf-8")
    valid_types = {"game_id": "g1", "types": [0, 1, 0]}
    source = f"import json; print({json.dumps(json.dumps(valid_types))}, flush=True)\n"
    _configure_solver(path, types_backup=[], types_main=_solver(path, "types_stream.py", source))
    result = _run_sol(path)
    assert result.returncode == 0
    assert json.loads((path / "answer" / "answer.json").read_text(encoding="utf-8")) == valid_types


def test_sol_resolves_relative_solver_script_from_room_when_started_elsewhere(env, tmp_path, greedy_exe):
    path, *_ = env
    get_module().run_get(get_module().load_config())
    source = (
        "import json,sys\n"
        "s=json.load(sys.stdin); d=s['responses']['day']['data']; "
        "print(json.dumps({'game_id':s['game_id'],'day':d['day'],"
        "'actions':[[-s['responses']['config']['data']['daySteps'][d['day']]] for _ in d['agents']]}))\n"
    )
    script = _solver(path, "relative_only_in_room.py", source)
    _configure_solver(path, day_backup=[], day_main=["python", *script[1:]])
    environment = os.environ.copy()
    environment["HEX_ROOM_DIR"] = str(path)
    result = subprocess.run([sys.executable, str(ROOT / "room" / "sol.py")], cwd=tmp_path,
                            env=environment, capture_output=True, text=True, timeout=6)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (path / "answer" / "answer.json").exists()

    # A relative native executable is resolved against room/, even though sol.py starts elsewhere.
    native = path / ("relative_solver.exe" if os.name == "nt" else "relative_solver")
    shutil.copy2(greedy_exe, native)
    _configure_solver(path, day_backup=[], day_main=[native.name])
    result = subprocess.run([sys.executable, str(ROOT / "room" / "sol.py")], cwd=tmp_path,
                            env=environment, capture_output=True, text=True, timeout=6)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (path / "answer" / "answer.json").exists()


@pytest.fixture(scope="module")
def greedy_exe(tmp_path_factory):
    compiler = shutil.which("g++")
    if compiler is None:
        pytest.skip("g++ is not installed")
    build_dir = tmp_path_factory.mktemp("room-greedy")
    executable = build_dir / ("greedy.exe" if os.name == "nt" else "greedy")
    result = subprocess.run([compiler, "-O2", "-std=c++17", "-o", str(executable), str(ROOT / "room" / "solver" / "greedy.cpp")],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    return executable


def _run_greedy(executable, state):
    return subprocess.run([str(executable)], input=json.dumps(state).encode("utf-8"),
                          capture_output=True, timeout=5)


def _assert_greedy_lines(result, cfg, state, minimum_lines):
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    lines = result.stdout.decode("utf-8").splitlines()
    assert len(lines) >= minimum_lines
    bodies = [json.loads(line) for line in lines]
    checks = [send_module().validate_body(cfg, state, body) for body in (bodies[0], bodies[-1])]
    assert all(check[0] for check in checks), checks
    return bodies


def test_greedy_cpp_day_and_types_protocol(env, greedy_exe):
    path, *_ = env
    state = get_module().run_get(get_module().load_config())
    cfg = send_module().load_config()
    day_result = _run_greedy(greedy_exe, state)
    _assert_greedy_lines(day_result, cfg, state, 2)

    types_state = json.loads(json.dumps(state))
    types_state["responses"]["config"]["data"]["agents"] = types_state["responses"]["day"]["data"]["agents"]
    types_state["responses"].pop("day", None)
    types_result = _run_greedy(greedy_exe, types_state)
    type_bodies = _assert_greedy_lines(types_result, cfg, types_state, 1)
    assert len(type_bodies) == 1


def test_greedy_cpp_handles_richer_board(env, greedy_exe):
    path, *_ = env
    state = get_module().run_get(get_module().load_config())
    state = json.loads(json.dumps(state))
    core_cells = [
        [0, 0, 1, 0, 0, 0],
        [0, 2, 1, 0, 3, 0],
        [0, 0, 0, 0, 0, 0],
        [1, 0, 2, 0, 0, 1],
        [1, 0, 0, 3, 0, 0],
        [0, 0, 0, 1, 0, 0],
    ]
    # Replay enforces an 8x8 minimum; keep the requested 6x6 mixed terrain and add a plain border.
    cells = [row + [0, 0] for row in core_cells] + [[0] * 8 for _ in range(2)]
    spots = [{"pos": 5, "brand": 10, "stocks": 2},
             {"pos": 20, "brand": 20, "stocks": 2},
             {"pos": 34, "brand": 30, "stocks": 2}]
    map_data = {"height": 8, "width": 8, "cells": cells}
    config_data = state["responses"]["config"]["data"]
    config_data.update({"map": map_data, "spots": spots, "daySteps": [30], "fuelLimit": 30})
    board_data = state["responses"]["board"]["data"]
    board_data.update(map_data)
    board_data["spots"] = spots
    board_data["is_practice"] = True
    traffics = [{"pos": r * 8 + c, "status": 0}
                for r, row in enumerate(cells) for c, terrain in enumerate(row) if terrain == 1]
    day_data = state["responses"]["day"]["data"]
    day_data.update({"day": 0, "steps": 30, "agents": [
        {"kind": 0, "type": 0, "pos": 0, "fuel": 30},
        {"kind": 0, "type": 0, "pos": 16, "fuel": 30},
        {"kind": 1, "type": 1, "pos": 63, "fuel": 0},
    ], "traffics": traffics})
    result = _run_greedy(greedy_exe, state)
    bodies = _assert_greedy_lines(result, send_module().load_config(), state, 2)
    ok, reason, summary = send_module().validate_body(send_module().load_config(), state, bodies[-1])
    assert ok, reason
    assert summary["brands"] >= 1


def _compositions(total):
    """All ways to split `total` wait steps into negative wait actions."""
    if total == 0:
        return [[]]
    result = []
    for first in range(1, total + 1):
        for rest in _compositions(total - first):
            result.append([-first] + rest)
    return result


@pytest.mark.parametrize("interval", [0.02, 0.0])
def test_sol_send_at_deadline_posts_newest_line_while_solver_still_printing(env, interval):
    """A solver streaming improvements until it is killed: the POST must be the newest printed line."""
    path, server, *_ = env
    base = _wait_plan(path)
    steps = -sum(base["actions"][0])
    splits = _compositions(steps)
    plans = []
    for index in range(len(splits) ** len(base["actions"])):
        plan = json.loads(json.dumps(base))
        code = index
        for agent in range(len(plan["actions"])):
            plan["actions"][agent] = splits[code % len(splits)]
            code //= len(splits)
        plans.append(plan)
    (path / "plans.json").write_text(json.dumps(plans), encoding="utf-8")
    log = path / "printed.log"
    source = (
        "import json,sys,time\n"
        "plans=json.load(open('plans.json'))\n"
        "log=open('printed.log','a')\n"
        "i=0\n"
        "while True:\n"
        "    sys.stdout.write(json.dumps(plans[i % len(plans)])+'\\n'); sys.stdout.flush()\n"
        "    log.write(str(i)+'\\n'); log.flush()\n"
        "    i+=1\n"
        f"    time.sleep({interval})\n"
    )
    _configure_solver(path, day_backup=[], day_main=_solver(path, "endless.py", source))
    result = _run_sol(path, "-g", "-s", timeout=8)
    assert result.returncode == 0, result.stdout
    printed = [int(line) for line in log.read_text().split()]
    assert len(printed) > 5, "solver must still be printing when the deadline hits"
    posts = [request for request in server.requests if request[0] == "POST"]
    assert len(posts) == 1
    body = json.loads(posts[0][4])
    sent = [i for i in range(len(plans)) if plans[i] == body]
    assert sent, "POSTed body is not one of the printed plans"
    last = printed[-1]
    # A line printed in the instant before the kill may exist on stdout without its log entry yet.
    assert (last % len(plans)) in sent or ((last + 1) % len(plans)) in sent, (last, sent)
    assert json.loads((path / "answer" / "answer.json").read_text(encoding="utf-8")) == body


@pytest.mark.parametrize("is_practice, expected", [(True, "/api/game/practice/actions"), (False, "/api/game/actions")])
def test_send_day_endpoint_follows_board_is_practice(env, is_practice, expected):
    """Practice boards post to paths.actions; timed matches (mock/real contest) post to paths.actions_match."""
    tmp, server, _, board_data, *_ = env
    board_data["is_practice"] = is_practice
    server.responses[("POST", "/api/game/actions")] = (200, {"ok": True})
    module = get_module()
    module.run_get(module.load_config())
    prepare_day_answer(tmp)
    assert send_module().run_send(send_module().load_config()) == 0
    posts = [request for request in server.requests if request[0] == "POST"]
    assert len(posts) == 1 and posts[0][1] == expected


@pytest.mark.parametrize("how", ["status", "day_past_last"])
def test_finished_match_neither_solves_nor_sends(env, capsys, how):
    """After the last day /day still answers 200 (day == len(daySteps), no endsAt); nothing may be solved or posted."""
    tmp, server, config_data, _, day_data, state_data = env
    if how == "status":
        state_data["status"] = "finished"
    day_data["day"] = len(config_data["daySteps"])
    day_data.pop("endsAt", None)
    module = get_module()
    state = module.run_get(module.load_config())
    assert module.phase(state) == "finished"
    assert "trận đã kết thúc" in capsys.readouterr().out
    prepare_day_answer(tmp)
    assert send_module().run_send(send_module().load_config()) == 1
    assert not [request for request in server.requests if request[0] == "POST"]


def test_get_time_left_prefers_server_countdown(env, capsys):
    """Remaining time comes from /state.day_deadline_in so a skewed local clock does not shift it."""
    _, _, _, _, day_data, state_data = env
    day_data["endsAt"] = 10.0  # long past by the local clock
    state_data["day_deadline_in"] = 12.5
    state_data.pop("status", None)
    module = get_module()
    module.run_get(module.load_config())
    assert "còn 12.5s" in capsys.readouterr().out


def test_greedy_cpp_moves_when_cars_start_on_spots(env, greedy_exe):
    """From day 2 on, cars usually start on the spot where they ended; greedy must still move (regression: all-wait)."""
    state = get_module().run_get(get_module().load_config())
    state = json.loads(json.dumps(state))
    cells = [[0] * 8 for _ in range(8)]
    spots = [{"pos": 5, "brand": 10, "stocks": 2},
             {"pos": 20, "brand": 20, "stocks": 2},
             {"pos": 34, "brand": 30, "stocks": 2},
             {"pos": 58, "brand": 40, "stocks": 2}]
    map_data = {"height": 8, "width": 8, "cells": cells}
    config_data = state["responses"]["config"]["data"]
    config_data.update({"map": map_data, "spots": spots, "daySteps": [30, 30], "fuelLimit": 30})
    board_data = state["responses"]["board"]["data"]
    board_data.update(map_data)
    board_data["spots"] = spots
    board_data["is_practice"] = True
    day_data = state["responses"]["day"]["data"]
    day_data.update({"day": 1, "steps": 30, "traffics": [], "agents": [
        {"kind": 0, "type": 0, "pos": 5, "fuel": 30},
        {"kind": 0, "type": 0, "pos": 20, "fuel": 30},
        {"kind": 1, "type": 1, "pos": 63, "fuel": 0},
    ]})
    cfg = send_module().load_config()
    bodies = _assert_greedy_lines(_run_greedy(greedy_exe, state), cfg, state, 2)
    final = bodies[-1]
    assert all(any(action >= 0 for action in actions) for actions in final["actions"][:2]), final
    ok, reason, summary = send_module().validate_body(cfg, state, final)
    assert ok, reason
    assert summary["brands"] == 4


def test_greedy_cpp_types_picks_one_refueler_for_four_agents(env, greedy_exe):
    """With >= 4 agents the last types line has exactly one refuel car; --refuelers 0 keeps all patrol."""
    state = get_module().run_get(get_module().load_config())
    state = json.loads(json.dumps(state))
    config_data = state["responses"]["config"]["data"]
    config_data["agents"] = [0, 7, 56, 63]
    state["responses"].pop("day", None)
    cfg = send_module().load_config()
    for extra, expected in (([], 1), (["--refuelers", "0"], 0)):
        result = subprocess.run([str(greedy_exe), *extra], input=json.dumps(state).encode("utf-8"),
                                capture_output=True, timeout=5)
        bodies = _assert_greedy_lines(result, cfg, state, 1)
        assert len(bodies[-1]["types"]) == 4 and sum(bodies[-1]["types"]) == expected, bodies
