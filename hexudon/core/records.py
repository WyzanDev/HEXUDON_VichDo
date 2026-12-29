"""Named, reproducible run records shared by offline and API execution."""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import time
from zoneinfo import ZoneInfo

from hexudon.core.models import Agent, Board, Kind, road_statuses
from hexudon.core.simulator import simulate_day


def now() -> str:
    return datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).isoformat(timespec="milliseconds")


def read(path):
    return json.loads(Path(path).read_text())


def save(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def component(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]*", name):
        raise ValueError("Game/run name must use letters, digits, '.', '_', '-' or ':'")
    return name


def require_same_round(saved_config, current_config):
    if saved_config.get("startsAt") != current_config.get("startsAt"):
        raise ValueError("Server restarted this game ID with a different startsAt; preserve this run and start a new one")


def fingerprint() -> str:
    digest = hashlib.sha256()
    package = Path(__file__).resolve().parents[1]
    for name, folder in (("models.py", "core"), ("simulator.py", "core"), ("routing.py", "core"),
                         ("greedy.py", "solvers")):
        digest.update(name.encode())  # file names only, so the digest is unchanged by the 16/11 folder move
        digest.update((package / folder / name).read_bytes())
    return digest.hexdigest()


def day_analysis(board, observation, actions, outcome, previous_brands, previous_types, previous_parts):
    """Metrics derived from actions and frames, never from guessed wall-clock times."""
    visited = [set() for _ in actions]
    stock = {p: s.stocks for p, s in board.spots.items()}
    pickups = [[] for _ in actions]
    for frame in outcome.frames[1:]:
        for i, car in enumerate(frame["agents"]):
            pos = car["cell"]
            if car["type"] == "patrol" and pos in stock and pos not in visited[i]:
                visited[i].add(pos)
                if stock[pos] > 0:
                    stock[pos] -= 1
                    pickups[i].append(pos)
    roads = road_statuses(observation)
    agent_metrics = []
    for i, (car, commands) in enumerate(zip(observation["agents"], actions, strict=True)):
        initial = Agent.from_json(car)
        pos, moving, waiting, fuel_used = initial.pos, 0, 0, 0
        for command in commands:
            if command < 0:
                waiting -= command
            else:
                duration, fuel = board.costs(pos, roads)
                moving += duration
                if initial.kind == Kind.PATROL:
                    fuel_used += fuel
                pos = board.neighbor(pos, command)
        waiting += max(0, observation["steps_today"] - moving - waiting)
        end = outcome.agents[i]
        agent_metrics.append({
            "agent": i, "kind": int(initial.kind), "start_pos": initial.pos, "end_pos": end.pos,
            "start_fuel": initial.fuel if initial.kind == Kind.PATROL else None,
            "end_fuel": end.fuel if initial.kind == Kind.PATROL else None,
            "move_steps": moving, "wait_steps": waiting, "fuel_used": fuel_used,
            "fuel_received": end.fuel - initial.fuel + fuel_used if initial.kind == Kind.PATROL else 0,
            "servings": len(pickups[i]), "daily_brands": sorted({board.spots[p].brand for p in pickups[i]})})
    available = {s.brand for s in board.spots.values()}
    seen = set()
    coverage_step = None
    for frame in outcome.frames:
        seen.update(board.spots[p].brand for p in frame["collected"])
        if seen == available and coverage_step is None:
            coverage_step = frame["step"]
    match_brands = set(previous_brands) | outcome.brands
    return {"valid": True, "score": [len(match_brands), previous_types + len(outcome.brands),
                                      previous_parts + outcome.servings],
            "parts_today": outcome.servings, "daily_types": len(outcome.brands),
            "daily_brands": sorted(outcome.brands), "missing_brands": sorted(available - outcome.brands),
            "match_brands": sorted(match_brands), "full_coverage_step": coverage_step,
            "agents": [vars(a) for a in outcome.agents], "agent_metrics": agent_metrics,
            "stock_remaining": outcome.stock, "traffic_counts": dict(outcome.traffic)}


class RunStore:
    @classmethod
    def open(cls, path):
        store = cls.__new__(cls)
        store.path = Path(path)
        store.data = read(store.path / "result.json")
        if store.data.get("schema_version") != 1:
            raise ValueError("Unsupported run record schema")
        store.board = Board.from_json(store.data["config"])
        return store

    def __init__(self, root, game_id, name, config, *, mode, planner=None, provenance=None):
        parent = Path(root) / component(game_id)
        parent.mkdir(parents=True, exist_ok=True)
        name = component(name)
        suffix = 1
        while True:
            candidate = name if suffix == 1 else f"{name}-{suffix:02d}"
            self.path = parent / candidate
            try:
                self.path.mkdir()
                break
            except FileExistsError:
                suffix += 1
        (self.path / "days").mkdir()
        self.board = Board.from_json(config)
        self.data = {
            "schema_version": 1, "game": game_id, "run_name": candidate,
            "solver": "coordinated-greedy", "seed": None, "deterministic": True,
            "mode": mode, "players": self.board.players, "agents": len(self.board.starts),
            "days": len(self.board.day_steps), "complete_match": False,
            "status": "started", "started_at": now(), "finished_at": None,
            "provenance": provenance or {"inputs": "server observations" if mode != "offline" else
                "initial board and own simulated history; no recorded future observations",
                "code_sha256": fingerprint()},
            "board_sha256": hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest(),
            "config": config, "planner": planner or {}, "team_id": None,
            "final": [0, 0, 0], "final_source": None, "server": None,
            "rows": [], "events": []}
        self.flush()

    def flush(self):
        rows = sorted(self.data["rows"], key=lambda r: r["day"])
        self.data["rows"] = rows
        completed = [r for r in rows if r["result"] is not None]
        self.data["recorded_days"] = len(rows)
        self.data["resolved_days"] = len(completed)
        self.data["submitted_days"] = sum(r.get("submission", {}).get("accepted") is True for r in rows)
        self.data["verification"] = {
            "verified_days": sum(r.get("verification", {}).get("matches") is True for r in rows),
            "mismatched_days": [r["day"] for r in rows if r.get("verification", {}).get("matches") is False],
            "final_matches": self.data.get("verification", {}).get("final_matches")}
        self.data["timing"] = {key: {
            "total": sum(values) if values else None,
            "mean": sum(values) / len(values) if values else None,
            "max": max(values) if values else None,
            "samples": len(values)} for key in ("planning_seconds", "validation_seconds", "submit_seconds", "cpu_seconds")
            for values in [[r["runtime"][key] for r in rows if r["runtime"].get(key) is not None]]}
        for row in rows:
            save(self.path / row["directory"] / "result.json", row)
        save(self.path / "result.json", self.data)

    def event(self, kind, data):
        self.data["events"].append({"at": now(), "kind": kind, "data": data})
        self.flush()

    def record(self, day, raw_observation, actions, *, runtime, rendezvous=(), prior_brands=(),
               prior_types=0, prior_parts=0, resolved=False, source="simulator", measure_validation=True):
        if any(r["day"] == day for r in self.data["rows"]):
            raise ValueError(f"Day {day} is already recorded in this run")
        observation = dict(raw_observation)
        observation["day"] = day
        observation["steps_today"] = self.board.day_steps[day]
        started = time.perf_counter()
        outcome = simulate_day(self.board, [Agent.from_json(a) for a in observation["agents"]],
                               road_statuses(observation), actions, observation["steps_today"], capture=True)
        runtime = dict(runtime)
        if measure_validation:
            runtime["validation_seconds"] = time.perf_counter() - started
        analysis = day_analysis(self.board, observation, actions, outcome, prior_brands, prior_types, prior_parts)
        payload = {"game_id": self.data["game"], "day": day, "actions": actions}
        row = {"day": day, "directory": f"days/day{day:02d}", "observation": observation,
               "plan": {**analysis, "actions": actions, "rendezvous": list(rendezvous)},
               "runtime": {key: runtime.get(key) for key in (
                   "planning_seconds", "validation_seconds", "submit_seconds", "cpu_seconds")},
               "submission": {"accepted": None, "response": None},
               "result": {**analysis, "source": source} if resolved else None,
               "verification": {}, "opponents": observation.get("others", [])}
        self.data["rows"].append(row)
        directory = self.path / row["directory"]
        save(directory / "observation.json", observation)
        save(directory / "plan.json", payload)
        save(directory / "prediction.json", row["plan"])
        if resolved:
            save(directory / "replay.json", {"day": day, "steps": observation["steps_today"],
                 "road_condition": road_statuses(observation), "teams": [{"team_id": "local",
                 "servings": outcome.servings, "types": len(outcome.brands),
                 "kinds": [int(a.kind) for a in outcome.agents], "frames": outcome.frames}]})
        self.data["final"] = analysis["score"]
        self.data["final_source"] = source if resolved else "prediction"
        self.flush()
        return row

    def accepted(self, day, response, seconds=None):
        row = next(r for r in self.data["rows"] if r["day"] == day)
        row["submission"] = {"accepted": True, "response": response}
        row["runtime"]["submit_seconds"] = seconds
        save(self.path / row["directory"] / "response.json", response)
        self.flush()

    def reconcile(self, replay, server_result):
        self.data["server"] = server_result
        brands, daily_types, parts = set(), 0, 0
        resolved_days = set()
        by_day = {r["day"]: r for r in self.data["rows"]}
        for day in sorted(replay.get("days", []), key=lambda d: d["day"]):
            team = next((t for t in day["teams"] if str(t["team_id"]) == str(self.data["team_id"])), None)
            if team is None:
                continue
            resolved_days.add(day["day"])
            seen = {self.board.spots[p].brand for f in team["frames"] for p in f["collected"]}
            row = by_day.get(day["day"])
            if row is not None:
                obs = {"day": day["day"], "steps_today": day["steps"],
                       "agents": [vars(Agent.from_json(a)) for a in team["frames"][0]["agents"]],
                       "road_condition": day["road_condition"]}
                outcome = simulate_day(self.board, [Agent.from_json(a) for a in obs["agents"]],
                                       road_statuses(obs), row["plan"]["actions"], day["steps"], capture=True)
                matches = (outcome.frames == team["frames"] and outcome.servings == team["servings"]
                           and len(outcome.brands) == team["types"]
                           and [Agent.from_json(a) for a in row["observation"]["agents"]]
                               == [Agent.from_json(a) for a in obs["agents"]]
                           and road_statuses(row["observation"]) == road_statuses(obs))
                row["verification"] = {"matches": matches, "frames": len(team["frames"])}
                analysis = day_analysis(self.board, obs, row["plan"]["actions"], outcome, brands, daily_types, parts)
                # Preserve the authoritative replay even if local verification fails.
                row["result"] = {**analysis, "source": "server_replay", "valid": True,
                    "metrics_source": "simulator_checked_against_replay" if matches else "unverified_simulator",
                    "score": [len(brands | seen), daily_types + team["types"], parts + team["servings"]],
                    "parts_today": team["servings"], "daily_types": team["types"],
                    "daily_brands": sorted(seen), "agents": [vars(Agent.from_json(a)) for a in team["frames"][-1]["agents"]]}
                save(self.path / row["directory"] / "replay.json", day)
            brands.update(seen)
            daily_types += team["types"]
            parts += team["servings"]
        detail = server_result.get("detail", {}).get(str(self.data["team_id"]), {})
        if detail:
            self.data["final"] = [detail["distinct_types"], detail["cumulative_daily_types"], detail["total_servings"]]
            self.data["final_source"] = "server"
            if resolved_days == set(range(self.data["days"])):
                self.data["verification"]["final_matches"] = self.data["final"] == [len(brands), daily_types, parts]
        self.flush()

    def finish(self, status):
        self.data["status"] = status
        rows = self.data["rows"]
        self.data["complete_match"] = (status == "finished"
            and {r["day"] for r in rows if r["result"] is not None} == set(range(self.data["days"]))
            and not any(r.get("verification", {}).get("matches") is False for r in rows)
            and self.data["verification"].get("final_matches") is not False)
        self.data["finished_at"] = now()
        self.flush()


def load_replay(path):
    """Load a named run as the legacy verifier's two in-memory documents."""
    path = Path(path)
    data = read(path / "result.json")
    days, actions = [], []
    team_id = str(data["team_id"]) if data["team_id"] is not None else "local"
    for row in data["rows"]:
        replay_path = path / row["directory"] / "replay.json"
        if not replay_path.exists():
            raise ValueError(f"Day {row['day']} has no resolved replay")
        replay = read(replay_path)
        team = next(t for t in replay["teams"] if str(t["team_id"]) == team_id)
        # Keep only our team: the run contains only our submitted actions.
        days.append({**replay, "teams": [team]})
        actions.append({"day": row["day"], "team_id": team_id, "plan": row["plan"]["actions"]})
    return data["config"], {"days": days}, {"actions": actions}
