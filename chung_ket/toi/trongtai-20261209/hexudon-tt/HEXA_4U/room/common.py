from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path


DEFAULT_PATHS = {
    "config": "/api/game/config",
    "board": "/api/game/board",
    "day": "/api/game/day",
    "state": "/api/game/state",
    "types": "/api/game/agent-types",
    "actions": "/api/game/practice/actions",  # day plans when board.is_practice is true
    "actions_match": "/api/game/actions",       # day plans for timed matches (mock / real contest)
}
DEFAULTS = {
    "base_url": "https://hexudon.hairbui76.id.vn",
    "token": "",
    "game_id": "",
    "paths": DEFAULT_PATHS,
    "http_timeout_seconds": 5,
    "solve_seconds": 3.0,
    "solvers": {
        "types_backup": ["python", "solver/fallback.py", "types"],
        "types_main": [],
        "day_backup": ["python", "solver/fallback.py", "day"],
        "day_main": [],
    },
    "debug": False,
}


class RoomError(Exception):
    """Error with a short user-facing code and message."""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


def room_dir() -> Path:
    """Return the active room directory, reading the environment each time."""
    return Path(os.environ.get("HEX_ROOM_DIR", Path(__file__).resolve().parent))


def load_config() -> dict:
    """Load and validate config.json from the active room directory."""
    try:
        cfg = json.loads((room_dir() / "config.json").read_text(encoding="utf-8"))
        if not isinstance(cfg, dict):
            raise ValueError
    except FileNotFoundError as exc:
        raise RoomError("CONFIG", "Thiếu room/config.json") from exc
    except Exception as exc:
        raise RoomError("CONFIG", "Không đọc được config.json") from exc

    out = dict(DEFAULTS)
    out.update(cfg)
    paths = dict(DEFAULT_PATHS)
    if isinstance(cfg.get("paths"), dict):
        paths.update(cfg["paths"])
    out["paths"] = paths
    required = ("base_url", "token", "game_id")
    if any(not isinstance(out.get(key), str) or not out[key].strip() for key in required):
        raise RoomError("CONFIG", "Thiếu base_url, token hoặc game_id trong config.json")
    for key in ("http_timeout_seconds", "solve_seconds"):
        value = out.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise RoomError("CONFIG", f"{key} phải lớn hơn 0")
    if any(not paths.get(key) for key in DEFAULT_PATHS):
        raise RoomError("CONFIG", "Thiếu đường dẫn API trong config.json")
    return out


def debug_log(cfg: dict, record: dict) -> None:
    """Append a token-free JSON debug record when debugging is enabled."""
    if not cfg.get("debug"):
        return
    logs_dir = room_dir() / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    safe = {key: value for key, value in record.items() if key.lower() not in {"authorization", "token"}}
    safe["timestamp"] = time.time()
    filename = datetime.now().strftime("%Y%m%d") + ".jsonl"
    with (logs_dir / filename).open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(safe, ensure_ascii=False) + "\n")


def _request(cfg: dict, name: str, method: str, body: dict | None = None) -> dict:
    path = cfg["paths"][name]
    url = cfg["base_url"].rstrip("/") + path
    if method == "GET":
        url += "?" + urllib.parse.urlencode({"game_id": cfg["game_id"]})
    # Cloudflare in front of the BTC server bans urllib's default "Python-urllib" User-Agent (error 1010).
    headers = {
        "Authorization": "Bearer " + cfg["token"],
        "Accept": "application/json",
        "User-Agent": cfg.get("user_agent") or "hexudon-room/1.0",
    }
    data = None
    if method == "POST":
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, separators=(",", ":")).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    result = {"ok": False, "status": None, "data": None, "error": None}
    try:
        with urllib.request.urlopen(request, timeout=cfg["http_timeout_seconds"]) as response:
            result["status"] = response.status
            try:
                result["data"] = json.loads(response.read().decode("utf-8"))
            except Exception:
                result["error"] = "Phản hồi không phải JSON"
            result["ok"] = 200 <= response.status < 300 and isinstance(result["data"], (dict, list))
    except urllib.error.HTTPError as exc:
        result["status"] = exc.code
        try:
            result["data"] = json.loads(exc.read().decode("utf-8"))
        except Exception:
            pass
        result["error"] = "HTTP error"
    except Exception as exc:
        result["error"] = "Hết thời gian chờ" if isinstance(exc, TimeoutError) or "timed out" in str(exc).lower() else "Lỗi kết nối"
        if method == "POST":
            result["sent_unknown"] = True
    debug_log(cfg, {"method": method, "path": path, "status": result["status"], "data": result["data"], "error": result["error"]})
    return result


def http_get(cfg: dict, name: str) -> dict:
    """GET one configured API resource."""
    return _request(cfg, name, "GET")


def http_post(cfg: dict, name: str, body: dict) -> dict:
    """POST one configured API resource once."""
    return _request(cfg, name, "POST", body)


def atomic_write_json(path: Path, obj: dict) -> None:
    """Atomically write a JSON object to disk."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".tmp-{os.getpid()}")
    with temporary.open("w", encoding="utf-8") as stream:
        json.dump(obj, stream, ensure_ascii=False, separators=(",", ":"))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def new_state(game_id: str | None) -> dict:
    """Return an empty snapshot state for a game."""
    return {"schema_version": "hexudon.snapshot/v1", "game_id": game_id, "complete_for_submit": False, "responses": {}, "last_get": {}}


def load_state() -> dict:
    """Load state.json, returning an empty state when unavailable."""
    try:
        state = json.loads((room_dir() / "state.json").read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else new_state(None)
    except Exception:
        return new_state(None)


def phase(state: dict) -> str:
    """Return the current phase represented by a snapshot."""
    responses = state.get("responses", {})
    state_data = responses.get("state", {}).get("data")
    if isinstance(state_data, dict) and state_data.get("status") == "finished":
        return "finished"
    if state_says_selecting(state_data):
        return "types"
    day = responses.get("day", {}).get("data")
    if not (isinstance(day, dict) and type(day.get("day")) is int and day["day"] >= 0):
        return "types"
    _, total = day_info(state)
    # After the last day /day still answers 200 with day == len(daySteps) and no endsAt.
    return "finished" if total is not None and day["day"] >= total else "day"


def state_says_selecting(state_data) -> bool:
    """True when a /state document reports the agent-selection phase (e.g. right after a practice reset)."""
    if not isinstance(state_data, dict):
        return False
    day = state_data.get("day")
    return state_data.get("status") == "selecting_agents" or (type(day) is int and day < 0)


def day_info(state: dict) -> tuple:
    """Return the API day and configured number of days."""
    responses = state.get("responses", {})
    day = responses.get("day", {}).get("data", {})
    config = responses.get("config", {}).get("data", {})
    steps = config.get("daySteps") if isinstance(config, dict) else None
    return (day.get("day") if isinstance(day, dict) else None, len(steps) if isinstance(steps, list) else None)


def static_fingerprint(data: dict) -> str:
    """Return canonical JSON for the static game configuration fields."""
    keys = ("map", "spots", "agents", "daySteps", "daySeconds", "startsAt", "fuelLimits", "fuelLimit", "players", "busyThreshold", "jammedThreshold")
    return json.dumps({key: data[key] for key in keys if key in data}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def validate_day(body: dict, state: dict, cfg: dict) -> None:
    """Replay-validate a day plan against the saved snapshot."""
    if not isinstance(body, dict) or not all(key in body for key in ("game_id", "day", "actions")):
        raise ValueError("thiếu game_id/day/actions")
    board = state.get("responses", {}).get("board", {}).get("data", {})
    snap = {
        "schema_version": "hexudon.snapshot/v1",
        "complete_for_submit": True,
        "responses": state["responses"],
        "target": {
            "game_id": cfg["game_id"],
            "adapter": "btc",
            "mode": "practice" if isinstance(board, dict) and board.get("is_practice") is True else "live",
        },
    }
    if importlib.util.find_spec("hexudon_cli") is None:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
    from hexudon_cli import replay
    replay.validate(body, snap)
