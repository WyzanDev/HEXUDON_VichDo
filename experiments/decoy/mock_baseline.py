"""Play one Mock round per game with the baseline solver, entering at the agent-selection window.

Usage: .venv/bin/python -u experiments/decoy/mock_baseline.py [Q01 Q05 ...]

Mock games reuse their game ID and start a new round about every ten minutes; joining mid-round leaves a
partial run. This script only reads ``state`` until a game opens agent selection, then starts the normal
``play --mode live --watch`` command for that game with ``configs/baseline.json``. If that command fails
(server timeouts) while our round is still in progress, it is started again and resumes from the
server's current day, up to ``MAX_RESTARTS`` times per game. Logs go to
``artifacts/decoy/mock-QXX.log`` and runs to ``runs/<game-id>/decoy-baseline``.
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from hexudon.app.api import APIError, Client, Settings  # noqa: E402
from hexudon.core.records import now  # noqa: E402
from hexudon.app.scoreboard import own_team_id  # noqa: E402

CONFIG = ROOT / "configs" / "baseline.json"
GAMES = ROOT / "benchmarks" / "maps-20261114" / "games.json"
OUT = ROOT / "artifacts" / "decoy"
POLL_SECONDS, GIVE_UP_SECONDS, MAX_RESTARTS = 10, 30 * 60, 5


def main(only: list[str]) -> int:
    games = json.loads(GAMES.read_text())["mock_test"]
    waiting = {q: gid for q, gid in games.items() if not only or q in only}
    OUT.mkdir(parents=True, exist_ok=True)
    settings = Settings.load(str(CONFIG))
    team = own_team_id(settings)
    client = Client(settings)
    running: dict[str, subprocess.Popen] = {}
    finished: dict[str, int] = {}
    restarts = {question: 0 for question in waiting}
    give_up = time.monotonic() + GIVE_UP_SECONDS

    def start(question: str) -> subprocess.Popen:
        log = (OUT / f"mock-{question}.log").open("a")
        return subprocess.Popen(
            [sys.executable, "-u", "-m", "hexudon", "--config", str(CONFIG), "--game-id", games[question],
             "play", "--mode", "live", "--watch", "--run-name", "decoy-baseline",
             "--max-days", "10", "--max-wait", "900"],
            cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)

    def our_state(question: str) -> tuple[dict, dict] | None:
        settings.game_id = games[question]
        try:
            state = client.get("state")
        except APIError as error:
            print(json.dumps({"at": now(), "game": question, "error": error.status}), flush=True)
            return None
        return state, state.get("teams", {}).get(team, {})

    try:
        while (waiting and time.monotonic() < give_up) or running:
            for question in list(waiting) if time.monotonic() < give_up else []:
                observed = our_state(question)
                if observed is None:
                    continue
                state, ours = observed
                if state.get("status") != "selecting_agents" or ours.get("types_selected"):
                    continue
                running[question] = start(question)
                del waiting[question]
                print(json.dumps({"at": now(), "game": question, "started": True}), flush=True)
            for question, process in list(running.items()):
                code = process.poll()
                if code is None:
                    continue
                if code != 0:
                    # Server timeouts end the play command; resume while our round is still being played.
                    observed = our_state(question)
                    if observed is None:
                        continue  # read the state again on the next poll
                    state, ours = observed
                    if (state.get("status") in ("in_progress", "running") and ours.get("types_selected")
                            and restarts[question] < MAX_RESTARTS):
                        restarts[question] += 1
                        running[question] = start(question)
                        print(json.dumps({"at": now(), "game": question, "resumed": restarts[question],
                                          "day": state.get("day")}), flush=True)
                        continue
                finished[question] = code
                del running[question]
                print(json.dumps({"at": now(), "game": question, "exit": code}), flush=True)
            if waiting or running:
                time.sleep(POLL_SECONDS)
    finally:
        client.close()
    if waiting:
        print(json.dumps({"at": now(), "not_started": sorted(waiting)}), flush=True)
    return 0 if not waiting and all(code == 0 for code in finished.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
