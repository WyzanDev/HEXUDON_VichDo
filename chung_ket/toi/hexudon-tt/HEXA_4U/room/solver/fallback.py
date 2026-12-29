"""Minimal valid backup answers for room contests."""
import json
import sys


def main() -> int:
    """Read a saved snapshot and emit a valid wait answer."""
    try:
        state = json.load(sys.stdin)
        responses = state["responses"]
        config = responses.get("config", {}).get("data", {})
        day = responses.get("day", {}).get("data", {})
        if len(sys.argv) != 2 or sys.argv[1] not in {"types", "day"}:
            raise ValueError("dùng solver/fallback.py types|day")
        if sys.argv[1] == "types":
            agents = config.get("agents")
            if not isinstance(agents, list):
                agents = day.get("agents")
            if not isinstance(agents, list):
                raise ValueError("thiếu danh sách agents")
            answer = {"game_id": state["game_id"], "types": [0] * len(agents)}
        else:
            d = day.get("day")
            steps = config.get("daySteps")
            agents = day.get("agents")
            if type(d) is not int or not isinstance(steps, list) or d < 0 or d >= len(steps) or not isinstance(agents, list):
                raise ValueError("thiếu dữ liệu ngày/agents/daySteps")
            answer = {"game_id": state["game_id"], "day": d, "actions": [[-steps[d]] for _ in agents]}
        print(json.dumps(answer, separators=(",", ":")))
        return 0
    except Exception as exc:
        print(str(exc) or "state không hợp lệ", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
