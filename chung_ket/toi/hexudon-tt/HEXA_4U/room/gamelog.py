"""Shared, replay-derived history for the manually operated room solvers."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from room.common import atomic_write_json, room_dir


def memory_directory(explicit: Path | str | None = None) -> Path:
    """Resolve explicit memory first, then HEX_ROOM_MEMORY, then room/memory."""
    if explicit is not None:
        return Path(explicit).resolve()
    if "HEX_ROOM_MEMORY" in os.environ:
        memory = Path(os.environ["HEX_ROOM_MEMORY"])
        return (memory if memory.is_absolute() else room_dir() / memory).resolve()
    return (room_dir() / "memory").resolve()


def game_log_path(memory_dir: Path | str, game_id: str) -> Path:
    digest = hashlib.sha256(game_id.encode("utf-8")).hexdigest()[:16]
    return Path(memory_dir) / f"game-{digest}.json"


def _empty(game_id: str) -> dict:
    return {"version": 1, "game_id": game_id, "days": {}}


def _integer(value) -> bool:
    return type(value) is int


def _cell_or_day(value) -> bool:
    if not (isinstance(value, str) and value.isascii() and value.isdigit()
            and (value == "0" or not value.startswith("0"))):
        return False
    try:
        int(value)
    except ValueError:
        return False
    return True


def _valid_record(record) -> bool:
    if not isinstance(record, dict) or record.get("source") not in ("main", "cover", "backup"):
        return False
    if "sent" in record and record["sent"] not in ("pending", "ok", "unknown", "rejected"):
        return False
    if "driver" in record and record["driver"] not in ("main", "cover"):
        return False
    brands = record.get("brands")
    road_stay = record.get("road_stay")
    agents = record.get("end_agents")
    if not isinstance(brands, list) or not all(_integer(value) for value in brands):
        return False
    if brands != sorted(set(brands)) or not _integer(record.get("servings")) or record["servings"] < 0:
        return False
    if not isinstance(road_stay, dict):
        return False
    for cell, count in road_stay.items():
        if not _cell_or_day(cell) or not _integer(count) or count < 0:
            return False
    if not isinstance(agents, list):
        return False
    return all(isinstance(agent, list) and len(agent) == 3
               and all(_integer(value) for value in agent)
               and agent[0] in (0, 1) and agent[1] >= 0 and agent[2] >= 0
               for agent in agents)


def load_game_log(memory_dir: Path | str, game_id: str) -> dict:
    """Return an empty history when the persisted document is absent or invalid."""
    try:
        data = json.loads(game_log_path(memory_dir, game_id).read_text(encoding="utf-8"))
        if (not isinstance(data, dict) or type(data.get("version")) is not int
                or data["version"] != 1 or data.get("game_id") != game_id
                or not isinstance(data.get("days"), dict)):
            return _empty(game_id)
        for day, record in data["days"].items():
            if not _cell_or_day(day) or not _valid_record(record):
                return _empty(game_id)
        return data
    except (OSError, ValueError, UnicodeError):
        return _empty(game_id)


def prior_days(memory_dir: Path | str, game_id: str, day: int) -> dict[int, dict]:
    """Only expose completed earlier days, never a prediction for the current day."""
    return {int(key): record for key, record in load_game_log(memory_dir, game_id)["days"].items()
            if int(key) < day and record.get("sent") != "rejected"}


def record_day(memory_dir: Path | str, game_id: str, day: int, source: str,
               summary: dict, agents: list[dict], *, sent: str = "pending",
               driver: str | None = None) -> None:
    """Atomically save one chosen day's replay results, keeping other days."""
    data = load_game_log(memory_dir, game_id)
    data["days"][str(day)] = {
        "source": source,
        "sent": sent,
        "brands": sorted(set(summary["brand_ids"])),
        "servings": summary["servings"],
        "road_stay": {str(cell): count for cell, count in summary["road_stay"].items()},
        "end_agents": [[agent.get("kind", agent.get("type")), position, fuel]
                       for agent, position, fuel in zip(agents, summary["final_positions"],
                                                        summary["final_fuel"])],
    }
    if driver is not None:
        data["days"][str(day)]["driver"] = driver
    atomic_write_json(game_log_path(memory_dir, game_id), data)
