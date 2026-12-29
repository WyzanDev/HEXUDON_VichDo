from __future__ import annotations

import json
import importlib.util
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from room.common import RoomError, http_get, http_post, load_config, load_state, phase, room_dir


def _validate_types(body: dict, state: dict, cfg: dict) -> None:
    if set(body) != {"game_id", "types"} or body.get("game_id") != cfg["game_id"]:
        raise ValueError("định dạng hoặc game_id sai")
    values = body.get("types")
    if not isinstance(values, list) or any(type(value) is not int or value not in (0, 1) for value in values):
        raise ValueError("types phải gồm số 0/1")
    responses = state.get("responses", {})
    config_data = responses.get("config", {}).get("data", {})
    count = None
    if isinstance(config_data, dict) and isinstance(config_data.get("agents"), list):
        count = len(config_data["agents"])
    if count is None:
        for name in ("day", "state"):
            data = responses.get(name, {}).get("data", {})
            agents = data.get("agents") if isinstance(data, dict) else None
            if isinstance(agents, list):
                count = len(agents)
                break
    if count is not None and len(values) != count:
        raise ValueError("số loại xe không khớp số agent")
    if count is None and not 3 <= len(values) <= 8:
        raise ValueError("số agent phải từ 3 đến 8")


def validate_file(cfg: dict, state: dict, path: Path) -> tuple[bool, str, dict]:
    """Validate an answer file offline and return a short score summary."""
    try:
        body = json.loads(Path(path).read_text(encoding="utf-8"))
        return validate_body(cfg, state, body)
    except Exception as exc:
        reason = getattr(exc, "message", None) or (str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
        return False, str(reason)[:120], {}


def record_sent_day(cfg: dict, state: dict, body: dict, filename: str, sent: str,
                    memory_dir: Path | None = None) -> None:
    """Persist the executed body's replay, without affecting the send result."""
    try:
        from room.gamelog import load_game_log, memory_directory, record_day

        ok, _, summary = validate_body(cfg, state, body)
        if not ok or not summary:
            return
        memory = memory_directory(memory_dir)
        existing = load_game_log(memory, cfg["game_id"])["days"].get(str(body["day"]), {})
        source = "backup" if filename == "backup.json" else existing.get("source", "main")
        agents = state["responses"]["day"]["data"]["agents"]
        record_day(memory, cfg["game_id"], body["day"], source, summary, agents, sent=sent,
                   driver=existing.get("driver"))
    except Exception:
        # History is advisory; even a failed write must preserve send's output and exit code.
        pass


def validate_body(cfg: dict, state: dict, body: dict) -> tuple[bool, str, dict]:
    """Validate an answer object and return a short score summary."""
    try:
        if not isinstance(body, dict):
            raise ValueError("đầu ra không phải JSON object")
        if phase(state) == "types":
            _validate_types(body, state, cfg)
            return True, "", {}
        if body.get("game_id") != cfg["game_id"]:
            raise ValueError("game_id sai")
        board = state.get("responses", {}).get("board", {}).get("data", {})
        snap = {"schema_version": "hexudon.snapshot/v1", "complete_for_submit": True,
                "responses": state["responses"], "target": {"game_id": cfg["game_id"],
                "adapter": "btc", "mode": "practice" if isinstance(board, dict) and board.get("is_practice") is True else "live"}}
        if importlib.util.find_spec("hexudon_cli") is None:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
        from hexudon_cli import replay
        replay_result = replay.validate(body, snap)
        summary = {key: replay_result[key] for key in (
            "brands", "servings", "brand_ids", "road_stay", "final_positions", "final_fuel",
        )}
        return True, "", summary
    except Exception as exc:
        reason = getattr(exc, "message", None) or (str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
        return False, str(reason)[:120], {}


def day_resource(state: dict) -> str:
    """Pick the day-plan endpoint: practice boards use paths.actions, timed matches (mock/real) use paths.actions_match."""
    board = state.get("responses", {}).get("board", {}).get("data")
    return "actions_match" if isinstance(board, dict) and board.get("is_practice") is False else "actions"


def run_send(cfg: dict) -> int:
    """Validate one answer, confirm the live phase, and POST once."""
    state = load_state()
    responses = state.get("responses", {})
    if state.get("game_id") != cfg["game_id"] or "config" not in responses:
        print("state.json không khớp đề hiện tại, chạy get.py trước")
        return 1
    current_phase = phase(state)
    if current_phase == "finished":
        print("Trận đã kết thúc → không gửi")
        return 1
    picked = None
    body = None
    for filename in ("answer.json", "backup.json"):
        answer_path = room_dir() / "answer" / filename
        if not answer_path.exists():
            print(f"{filename}: không có")
            continue
        try:
            candidate = json.loads(answer_path.read_text(encoding="utf-8"))
        except Exception as exc:
            reason = getattr(exc, "message", None) or (str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
            print(f"{filename}: không hợp lệ – {str(reason)[:120]}")
            continue
        ok, reason, summary = validate_body(cfg, state, candidate)
        if ok:
            picked = answer_path
            body = candidate
            if summary:
                print(f"{filename}: hợp lệ · brands {summary['brands']} · servings {summary['servings']}")
            break
        print(f"{filename}: không hợp lệ – {reason}")
    if body is None:
        print("Không có lời giải hợp lệ để gửi")
        return 1

    live_day = http_get(cfg, "day")
    live_data = live_day.get("data")
    if current_phase == "day":
        if not live_day["ok"] or not isinstance(live_data, dict) or live_data.get("day") != body.get("day"):
            if live_day["ok"] and isinstance(live_data, dict):
                print(f"Ngày trên server là {live_data.get('day')}, lời giải cho ngày {body.get('day')} → không gửi")
            else:
                print(f"Không xác nhận được ngày (status {live_day['status']}) → không gửi")
            return 1
    else:
        if live_day["ok"] and isinstance(live_data, dict) and type(live_data.get("day")) is int:
            print("Trận đã vào ngày → không gửi chọn xe")
            return 1
        if live_day["status"] is None:
            print("Không xác nhận được giai đoạn → không gửi")
            return 1

    resource = "types" if current_phase == "types" else day_resource(state)
    result = http_post(cfg, resource, body)
    status = result["status"]
    if current_phase == "day":
        sent = ("ok" if status is not None and 200 <= status < 300 else
                "unknown" if result.get("sent_unknown") or status is None else "rejected")
        record_sent_day(cfg, state, body, picked.name, sent)
    if status is not None and 200 <= status < 300:
        label = "chọn xe" if current_phase == "types" else f"ngày {body['day']}"
        print(f"Đã gửi {picked.name} ({label}) · OK")
        return 0
    if result.get("sent_unknown") or status is None:
        print("KHÔNG RÕ: có thể server đã nhận. Kiểm tra lại trước khi gửi tiếp.")
        return 4
    if 400 <= status < 600:
        detail = result.get("data")
        if isinstance(detail, dict):
            detail = detail.get("detail", detail.get("message", ""))
        elif isinstance(detail, list):
            detail = json.dumps(detail, ensure_ascii=False)
        else:
            detail = str(detail or "")
        if isinstance(detail, (dict, list)):
            detail = json.dumps(detail, ensure_ascii=False)
        print(f"Bị từ chối {status}: {str(detail)[:200]}")
        return 3
    print(f"Bị từ chối {status}: ")
    return 3


def main() -> int:
    """Run send.py and return its process exit code."""
    try:
        return run_send(load_config())
    except RoomError as exc:
        print(exc.message)
        return 2


if __name__ == "__main__":
    sys.exit(main())
