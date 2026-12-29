from __future__ import annotations

import concurrent.futures
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from room.common import (RoomError, atomic_write_json, day_info, http_get, load_config, load_state, new_state, phase,
                         room_dir, state_says_selecting, static_fingerprint)


def _time_left(responses: dict, state_fresh: bool) -> str:
    """Seconds left in the day: prefer the server's own countdown (/state.day_deadline_in, immune to local clock skew)."""
    state_data = responses.get("state", {}).get("data")
    left = state_data.get("day_deadline_in") if state_fresh and isinstance(state_data, dict) else None
    if not isinstance(left, (int, float)) or isinstance(left, bool):
        day_data = responses.get("day", {}).get("data")
        ends_at = day_data.get("endsAt") if isinstance(day_data, dict) else None
        if not isinstance(ends_at, (int, float)) or isinstance(ends_at, bool):
            return ""
        left = ends_at - time.time()
    return f" · còn {max(0.0, left):.1f}s"


def run_get(cfg: dict) -> dict:
    """Fetch the four snapshot resources and save the merged state."""
    state = load_state()
    if state.get("game_id") != cfg["game_id"]:
        state = new_state(cfg["game_id"])
        print("Đổi đề → xóa state cũ")
    names = ("config", "board", "day", "state")
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = {name: pool.submit(http_get, cfg, name) for name in names}
        results = {name: future.result() for name, future in futures.items()}
    responses = state.setdefault("responses", {})
    last_get = state.setdefault("last_get", {})
    config_result = results["config"]
    if config_result["ok"] and isinstance(config_result["data"], dict):
        old_config = responses.get("config", {}).get("data")
        if isinstance(old_config, dict) and static_fingerprint(old_config) != static_fingerprint(config_result["data"]):
            state = new_state(cfg["game_id"])
            responses = state["responses"]
            last_get = state["last_get"]
            print("Đề/map thay đổi → xóa state cũ")
        responses["config"] = {"ok": True, "status": config_result["status"], "data": config_result["data"]}
    # Fresh responses from this run always replace the stored ones (also right after a reset above).
    for name in ("board", "day", "state"):
        result = results[name]
        if result["ok"] and isinstance(result["data"], dict):
            responses[name] = {"ok": True, "status": result["status"], "data": result["data"]}
    # A kept /day entry is stale when this run's /day failed (e.g. 409) but this run's /state shows the
    # selection phase or another day — typical right after a practice reset. Drop it so nobody solves an old day.
    fresh_state = results["state"]["data"] if results["state"]["ok"] else None
    if not results["day"]["ok"] and "day" in responses and isinstance(fresh_state, dict):
        stored_day = responses["day"].get("data", {}).get("day") if isinstance(responses["day"].get("data"), dict) else None
        if state_says_selecting(fresh_state) or (type(fresh_state.get("day")) is int and fresh_state.get("day") != stored_day):
            del responses["day"]
            print("Bỏ dữ liệu ngày cũ trong state.json (server không còn ở ngày đó)")
    for name, result in results.items():
        last_get[name] = {"ok": result["ok"], "status": result["status"], "at": time.time()}
    state["complete_for_submit"] = "config" in responses and phase(state) == "day"
    atomic_write_json(room_dir() / "state.json", state)
    summary = " · ".join(f"{name} {results[name]['status'] if results[name]['status'] is not None else 'ERR'}" for name in names)
    print(summary)
    if phase(state) == "day":
        api_day, total = day_info(state)
        print(f"Giai đoạn: ngày {api_day + 1}/{total if total is not None else '?'} (API day {api_day})"
              + _time_left(responses, results["state"]["ok"]))
    elif phase(state) == "finished":
        print("Giai đoạn: trận đã kết thúc")
    else:
        print("Giai đoạn: chọn xe")
    if "config" not in responses:
        print("Không lấy được cấu hình trận")
    return state


def main() -> int:
    """Run get.py and return its process exit code."""
    try:
        state = run_get(load_config())
        return 0 if "config" in state.get("responses", {}) else 1
    except RoomError as exc:
        print(exc.message)
        return 2


if __name__ == "__main__":
    sys.exit(main())
