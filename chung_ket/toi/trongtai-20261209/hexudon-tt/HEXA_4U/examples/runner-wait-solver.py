"""Minimal protocol demo only; always waits and is not a scoring solver."""
import json
import sys


request = json.load(sys.stdin)
snapshot = request["snapshot"]
config = snapshot["responses"]["config"]["data"]
day = snapshot["responses"]["day"]["data"]["day"]
agent_count = len(config["teams"][0]["agents"])
steps = config["daySteps"][day]
plan = {
    "game_id": config["game_id"],
    "day": day,
    "actions": [[-steps] for _ in range(agent_count)],
}
sys.stdout.write(json.dumps(plan, separators=(",", ":")) + "\n")
