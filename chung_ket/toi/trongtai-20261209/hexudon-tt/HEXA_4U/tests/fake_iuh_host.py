"""Loopback stand-in for the third-party IUHEXUDON host (tests only).

Implements the endpoints `online_pvp_client.py` uses for a single match:
config/board, agent-types, state, day, actions, result, and "not found" answers
for the series / tournament / battle-royale probes. Other endpoints answer
"Endpoint not found" like a host without them (the client then skips the newer
join and solution-upload steps). All teams share one map and
the road traffic (stays by the BTC server rule, divided by the team count);
spot stocks are per team. Every submitted plan is replayed with the shared rule
simulator; an invalid plan is rejected with HTTP 400 and recorded in `errors`.
"""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from hexudon_cli.core.day import DayState, ReplayError, simulate_day  # noqa: E402

from hexa.game import STATUS_NAMES, Game  # noqa: E402
from hexa.host_solver import board_of  # noqa: E402


class FakeHost:
    def __init__(self, config: dict, teams: list[str], game_id: str = "pvp_test", config_players: int | None = None):
        # Like the real host, traffic is divided by the teams in this match; the config may
        # still report another `players` value (the real host sends 59 for 2 teams).
        self.cfg = dict(config, players=config_players or len(teams))
        self.teams = list(teams)
        self.game_id = game_id
        self.game = Game.from_config(self.cfg)
        self.game.players = len(teams)
        self.board = board_of(self.game)
        n = len(self.game.agents)
        self.types: dict[str, list[int]] = {}
        self.day = -1
        self.status = "selecting_agents"
        self.pos = {t: list(self.game.agents) for t in teams}
        self.fuel = {t: [self.game.fuel_limit] * n for t in teams}
        self.statuses = {c: 0 for c in self.game.roads}
        self.stays: list[dict[int, int]] = []
        self.pending: dict[str, list[list[int]]] = {}
        self.score = {t: {"brands": set(), "daily": 0, "servings": 0} for t in teams}
        self.errors: list[str] = []
        self.lock = threading.Lock()

    # ---------------------------------------------------------------- handlers
    def config(self) -> dict:
        return dict(self.cfg, game_id=self.game_id)

    def agent_types(self, body: dict) -> tuple[int, dict]:
        team, types = body.get("team_id"), body.get("types")
        if team not in self.teams or not isinstance(types, list) or len(types) != len(self.game.agents):
            return 400, {"error": "bad agent types"}
        self.types[team] = [int(x) for x in types]
        if len(self.types) == len(self.teams) and self.day < 0:
            self.day, self.status = 0, "in_progress"
        return 200, {"status": 200, "message": "Agent types accepted."}

    def state(self) -> dict:
        return {"status": self.status, "day": self.day}

    def day_info(self, team: str | None) -> dict:
        if self.day < 0 or self.status == "finished" or team not in self.teams:
            return {"day": self.day if self.status != "finished" else self.game.days, "status": self.status}
        kinds = self.types[team]
        return {
            "day": self.day, "status": self.status, "endsAt": None,
            "agents": [{"pos": p, "fuel": f, "kind": k} for p, f, k in zip(self.pos[team], self.fuel[team], kinds)],
            "others": [{"pos": p, "kind": k} for t in self.teams if t != team
                       for p, k in zip(self.pos[t], self.types[t])],
            "traffics": [{"pos": c, "status": s} for c, s in sorted(self.statuses.items())],
        }

    def _replay(self, team: str, actions) -> dict:
        state = DayState(self.day, self.game.day_steps[self.day], tuple(self.pos[team]), tuple(self.fuel[team]),
                         tuple(self.types[team]), {c: STATUS_NAMES[s] for c, s in self.statuses.items()})
        return simulate_day(self.board, state, actions)

    def actions(self, body: dict) -> tuple[int, dict]:
        team, day, actions = body.get("team_id"), body.get("day"), body.get("actions")
        if self.status != "in_progress" or team not in self.teams or day != self.day:
            return 409, {"error": f"not accepting team {team} day {day} (server day {self.day})"}
        try:
            self._replay(team, actions)
        except (ReplayError, TypeError, ValueError) as exc:
            self.errors.append(f"{team} day {day}: {exc}")
            return 400, {"error": str(exc)}
        self.pending[team] = actions
        if len(self.pending) < len(self.teams):
            return 200, {"advanced": False, "message": "Waiting for the opponent."}
        stays: dict[int, int] = {}
        for t in self.teams:
            out = self._replay(t, self.pending[t])
            for c, v in self.game.server_stays(self.pos[t], self.pending[t], self.statuses,
                                               self.game.day_steps[self.day]).items():
                stays[c] = stays.get(c, 0) + v
            self.pos[t], self.fuel[t] = list(out["positions"]), list(out["fuels"])
            sc = self.score[t]
            sc["brands"] |= set(out["brands"])
            sc["daily"] += len(out["brands"])
            sc["servings"] += out["servings"]
        self.stays.append(stays)
        self.pending = {}
        self.statuses = self.game.statuses_from_stays(self.stays[-1], self.stays[-2] if len(self.stays) > 1 else {})
        self.day += 1
        if self.day >= self.game.days:
            self.status = "finished"
        return 200, {"advanced": True, "next_day": self.day}

    def result(self) -> dict:
        detail = {t: {"distinct_types": len(s["brands"]), "cumulative_daily_types": s["daily"],
                      "total_servings": s["servings"]} for t, s in self.score.items()}
        ranking = sorted(self.teams, key=lambda t: (detail[t]["distinct_types"], detail[t]["cumulative_daily_types"],
                                                     detail[t]["total_servings"]), reverse=True)
        return {"ranking": ranking, "detail": detail}

    # ---------------------------------------------------------------- server
    def serve(self, port: int = 0) -> ThreadingHTTPServer:
        host = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):  # keep test output quiet
                pass

            def _send(self, code: int, obj) -> None:
                raw = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                u = urlparse(self.path)
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                with host.lock:
                    if u.path in ("/api/game/config", "/api/game/board"):
                        return self._send(200, host.config())
                    if u.path == "/api/game/state":
                        return self._send(200, host.state())
                    if u.path == "/api/game/day":
                        return self._send(200, host.day_info(q.get("team_id")))
                    if u.path == "/api/game/result":
                        return self._send(200, host.result())
                    if u.path == "/api/host/series":
                        return self._send(404, {"status": "NOT_FOUND"})
                    if u.path in ("/api/tournament/status", "/api/battle-royale/status"):
                        return self._send(404, {"ok": False})
                return self._send(404, {"error": "Endpoint not found"})

            def do_POST(self):
                u = urlparse(self.path)
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                with host.lock:
                    if u.path == "/api/game/agent-types":
                        return self._send(*host.agent_types(body))
                    if u.path == "/api/game/actions":
                        return self._send(*host.actions(body))
                return self._send(404, {"error": "Endpoint not found"})

        srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv


def synthetic_config(seed: int = 7, size: int = 12, days: int = 4) -> dict:
    """A small random map (no real board data) shaped like the host's config."""
    import random
    rng = random.Random(seed)
    cells = [[rng.choices((0, 1, 2, 3), weights=(55, 25, 15, 5))[0] for _ in range(size)] for _ in range(size)]
    free = [r * size + c for r in range(size) for c in range(size) if cells[r][c] != 3]
    rng.shuffle(free)
    spots = [{"pos": p, "brand": i, "stocks": 3} for i, p in enumerate(free[:8])]
    agents = free[8:12]
    return {"map": {"width": size, "height": size, "cells": cells}, "spots": spots, "agents": agents,
            "daySteps": [rng.randint(30, 40) for _ in range(days)], "daySeconds": [30.0] * days,
            "fuelLimits": 40, "players": 2, "busyThreshold": 2, "jammedThreshold": 4,
            "agent_selection_time_limit": 30.0}


if __name__ == "__main__":
    import argparse
    import time
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", help="JSON config (BTC/host shape); default is a synthetic map")
    ap.add_argument("--teams", default="A,B")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    if a.config:
        raw = json.loads(Path(a.config).read_text(encoding="utf-8"))
        cfg = raw.get("responses", {}).get("config", {}).get("data", raw)
    else:
        cfg = synthetic_config()
    h = FakeHost(cfg, a.teams.split(","))
    h.serve(a.port)
    print(f"fake host on http://127.0.0.1:{a.port}", flush=True)
    while h.status != "finished":
        time.sleep(1)
    time.sleep(3)
    print(json.dumps({"result": h.result(), "errors": h.errors}), flush=True)
