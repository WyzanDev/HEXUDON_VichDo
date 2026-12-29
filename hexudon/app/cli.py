from __future__ import annotations

import argparse
import base64
import json
import subprocess
from pathlib import Path
import sys
import time

from hexudon.app.api import APIError, Client, Settings
from hexudon.solvers.greedy import plan_day
from hexudon.solvers.planning import plan as make_plan, prepare_solver
from hexudon.core.models import Agent, Board, road_statuses
from hexudon.core.records import RunStore, load_replay, read, save, require_same_round
from hexudon.app.runner import run_play, run_offline
from hexudon.core.simulator import InvalidPlan, next_roads, pad_day_actions, simulate_day


def team_state(client: Client, state: dict) -> dict:
    # The decoded ID only locates our row. Only the server verifies authentication.
    token = client.settings.token_file.read_text().strip()
    try:
        segment = token.split(".")[1]
        payload = json.loads(base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)))
        team_id = str(payload["id"])
    except (ValueError, KeyError, IndexError):
        raise ValueError("Cannot read the team ID from token") from None
    teams = state.get("teams", {})
    if team_id not in teams:
        raise ValueError("Authenticated team is not present in this game's state")
    return teams[team_id]


def print_json(data):
    print(json.dumps(data, ensure_ascii=False, indent=2), flush=True)


def summary(plan):
    return {"servings": plan.result.servings, "distinct_types": len(plan.result.brands),
            "rendezvous": plan.rendezvous,
            "end_agents": [vars(a) for a in plan.result.agents]}


def verify_replay(board, replay, history):
    plans = {(str(x["team_id"]), x["day"]): x["plan"] for x in history["actions"]}
    frames_checked = 0
    traffic_history = []
    teams_count = None
    for day in replay["days"]:
        total_traffic = None
        teams_count = len(day["teams"])
        full_traffic = teams_count == board.players
        if traffic_history and full_traffic:
            predicted = next_roads(board, traffic_history, players=teams_count)
            if predicted != road_statuses(day):
                raise ValueError(f"Traffic differs on day {day['day']}")
        for team in day["teams"]:
            key = str(team["team_id"]), day["day"]
            if key not in plans:
                raise ValueError(f"Missing action history for {key}")
            frames = team["frames"]
            agents = [Agent.from_json(a) for a in frames[0]["agents"]]
            result = simulate_day(board, agents, road_statuses(day), plans[key], day["steps"], capture=True)
            for expected, actual in zip(frames, result.frames, strict=True):
                if actual != expected:
                    raise ValueError(f"Replay differs: day={day['day']}, team={key[0]}, step={expected['step']}")
                frames_checked += 1
            if result.servings != team["servings"] or len(result.brands) != team["types"]:
                raise ValueError("Replay score differs")
            total_traffic = result.traffic if total_traffic is None else total_traffic + result.traffic
        if full_traffic:
            traffic_history.append(total_traffic)
    return {"verified_days": len(replay["days"]), "verified_team_frames": frames_checked,
            "verified_agents_per_frame": len(board.starts)}


def play(client, args):
    return run_play(client, args, team_resolver=team_state)


def main(argv=None):
    parser = argparse.ArgumentParser(description="HEXUDON: API, simulator and deterministic planners")
    parser.add_argument("--config", default="config.json", help="API settings file")
    parser.add_argument("--game-id", help="Override game_id in config.json")
    parser.add_argument("--solver", choices=("baseline", "hybrid", "coordinated", "portfolio"), help="Override solver in config.json")
    parser.add_argument("--seed", type=int, help="Override the explicit master seed")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("prepare", help="Build solver native helpers without API requests")
    sub.add_parser("auth", help="Verify the token with an authenticated server request")
    sub.add_parser("status", help="Read state and current day")
    refresh = sub.add_parser("refresh", help="Fetch resolved server replay/result for an existing online run")
    refresh.add_argument("--run", required=True)
    select = sub.add_parser("select", help="Select agent kinds before playing")
    select.add_argument("--types", nargs="+", type=int, required=True)
    submit = sub.add_parser("submit", help="Validate and submit a saved plan against the current day")
    submit.add_argument("--plan", required=True)
    submit.add_argument("--mode", choices=("practice", "live", "competitive"), default="practice")
    offline = sub.add_parser("offline", help="Run the selected solver locally for an entire match")
    offline.add_argument("--board", default="docs/reference/config.json")
    offline.add_argument("--types", nargs="+", type=int)
    offline.add_argument("--run-name", help="Readable run name (default: baseline-offline)")
    plan = sub.add_parser("plan", help="Save a locally validated plan without submitting")
    plan.add_argument("--output", default="artifacts/plan.json")
    sim = sub.add_parser("simulate", help="Validate a plan against a captured current-day state")
    sim.add_argument("--board", default="docs/reference/config.json")
    sim.add_argument("--state", default="docs/reference/day.json")
    sim.add_argument("--plan", required=True)
    sim.add_argument("--output", default="artifacts/simulation.json")
    verify = sub.add_parser("verify-replay", help="Compare the simulator against server replay")
    verify.add_argument("--run", help="Named run directory (default: runs/<game-id>/baseline)")
    verify.add_argument("--board", help="Optional board override; required with raw replay/actions")
    verify.add_argument("--replay", help="Raw server replay file (legacy input)")
    verify.add_argument("--actions", help="Raw action history file (legacy input)")
    run = sub.add_parser("play", help="Select agents, validate and submit daily plans")
    run.add_argument("--mode", choices=("practice", "live", "competitive"), default="practice")
    run.add_argument("--reset", action="store_true", help="Back up and reset YOUR self-paced practice game")
    run.add_argument("--watch", action="store_true", help="Wait for selection/next day")
    run.add_argument("--types", nargs="+", type=int)
    run.add_argument("--run-name", help="Readable run name (default from config.json)")
    run.add_argument("--max-days", type=int, default=10)
    run.add_argument("--max-wait", type=float, default=600)
    board = sub.add_parser("scoreboard", help="Collect Mock rounds and Practice scores of all teams (read-only)")
    board.add_argument("--games", default="benchmarks/maps-20261114/games.json", help="Game IDs by group")
    board.add_argument("--out", default="artifacts/scoreboard", help="Store for snapshots and summary")
    board.add_argument("--watch", action="store_true", help="Keep collecting every --interval seconds")
    board.add_argument("--interval", type=float, default=90, help="Seconds between passes (Mock rounds ~10 min)")
    board.add_argument("--passes", type=int, help="Stop after N passes (default: 1, or forever with --watch)")
    board.add_argument("--practice-every", type=int, default=7, help="Read Practice scores every N passes")
    board.add_argument("--no-practice", action="store_true", help="Collect Mock rounds only")
    board.add_argument("--report", action="store_true", help="Print the saved summary without API requests")
    args = parser.parse_args(argv)
    client = None
    try:
        settings = Settings.load(args.config)
        if args.game_id:
            settings.game_id = args.game_id
        if args.solver:
            settings.solver = args.solver
        if args.seed is not None:
            settings.seed = args.seed
        if args.command == 'prepare':
            print_json({'solver': settings.solver, 'native_kernels': prepare_solver(settings)})
            return 0
        if args.command == "verify-replay":
            if args.replay or args.actions:
                if not (args.replay and args.actions and args.board):
                    raise ValueError("Raw verification requires --board, --replay and --actions")
                config, replay, actions = read(args.board), read(args.replay), read(args.actions)
            else:
                config, replay, actions = load_replay(args.run or settings.output_dir / settings.game_id / settings.run_name)
                if args.board:
                    config = read(args.board)
            print_json(verify_replay(Board.from_json(config), replay, actions))
            return 0
        if args.command == "scoreboard":
            from hexudon.app.scoreboard import Collector, own_team_id, render_markdown, summarise, team_names, watch
            out = Path(args.out)
            team = own_team_id(settings)
            if args.report:
                print(render_markdown(summarise(out, team), team, "saved data", team_names(out)), end="")
                return 0
            games = read(args.games)
            if args.no_practice:
                games = {k: v for k, v in games.items() if k != "practice"}
            if args.interval < 30 or args.practice_every < 1:
                raise ValueError("Use --interval >= 30 seconds and --practice-every >= 1")
            client = Client(settings)
            collector = Collector(client, games, out, team_id=team, practice_every=args.practice_every)
            passes = args.passes if args.passes is not None else (None if args.watch else 1)
            watch(collector, interval=args.interval, passes=passes)
            print((out / "summary.md").read_text(), end="")
            return 0
        if args.command == "offline":
            run_offline(settings, args, read(args.board))
            return 0
        if args.command == "simulate":
            board, state, payload = Board.from_json(read(args.board)), read(args.state), read(args.plan)
            if payload["day"] != state["day"]:
                raise ValueError("Plan day does not match input state")
            if not 0 <= payload["day"] < len(board.day_steps):
                raise ValueError("No playable day in this state")
            result = simulate_day(board, [Agent.from_json(a) for a in state["agents"]],
                                  road_statuses(state), payload["actions"], board.day_steps[payload["day"]], capture=True)
            save(args.output, {"servings": result.servings, "brands": sorted(result.brands),
                               "frames": result.frames})
            print_json({"valid": True, "servings": result.servings, "distinct_types": len(result.brands)})
            return 0
        if args.command in ('plan', 'play'):
            prepare_solver(settings)
        client = Client(settings)
        if args.command == "auth":
            config = client.get("config")
            print_json({"authenticated": True, "game_id": settings.game_id,
                        "agents": len(config.get("agents", []))})
        elif args.command == "status":
            print_json({"state": client.get("state"), "day": client.get("day")})
        elif args.command == "refresh":
            store = RunStore.open(args.run)
            if store.data["mode"] == "offline":
                raise ValueError("Offline runs have no server submissions to refresh")
            if args.game_id and args.game_id != store.data["game"]:
                raise ValueError("--game-id does not match the saved run")
            settings.game_id = store.data["game"]
            require_same_round(store.data["config"], client.get("config"))
            state = client.get("state")
            team = team_state(client, state)
            identity = next(str(k) for k, v in state["teams"].items() if v is team)
            if store.data["team_id"] != identity:
                raise ValueError("Token team does not match this run")
            replay, result = client.get("replay"), client.get("result")
            require_same_round(store.data["config"], client.get("config"))
            store.reconcile(replay, result)
            store.data["server_state"] = state
            store.event("refresh", {"status": state["status"], "day": state["day"]})
            store.finish("finished" if state["status"] == "finished" else "partial")
            print_json({"output": str(store.path), "final": store.data["final"],
                        "complete_match": store.data["complete_match"], "verification": store.data["verification"]})
        elif args.command == "select":
            board = Board.from_json(client.get("config"))
            board.initial_agents(args.types)
            print_json(client.select(args.types))
        elif args.command == "submit":
            payload = read(args.plan)
            board = Board.from_json(client.get("config"))
            state = client.get("state")
            state_received = time.monotonic()
            if state.get("status") not in ("in_progress", "running"):
                raise ValueError("Game is not in progress")
            team_state(client, state)
            day = client.get("day")
            if payload.get("game_id") != settings.game_id:
                raise ValueError("Plan game_id does not match the configured game_id")
            if payload["day"] != day["day"] or day["day"] != state["day"]:
                raise ValueError("Plan day does not match the current server day")
            if not 0 <= day["day"] < len(board.day_steps):
                raise ValueError("No playable day")
            payload["actions"] = pad_day_actions(
                board, [Agent.from_json(a) for a in day["agents"]], road_statuses(day),
                payload["actions"], board.day_steps[day["day"]])
            if args.mode == "practice" and not client.get("board").get("is_practice", False):
                raise ValueError("This is not a self-paced practice game")
            if args.mode == "live":
                remaining = state.get("day_deadline_in")
                if ((day.get("endsAt") is not None and time.time() + settings.deadline_margin_seconds >= day["endsAt"])
                        or (remaining is not None and remaining - (time.monotonic() - state_received)
                            <= settings.deadline_margin_seconds)):
                    raise ValueError("Too close to deadline to submit")
            print_json(client.submit(day["day"], payload["actions"], args.mode))
        elif args.command == "plan":
            board = Board.from_json(client.get("config"))
            state = client.get("state")
            day = client.get("day")
            if state.get("status") == "finished" or day["day"] >= len(board.day_steps):
                raise ValueError("Match finished; use offline or play --mode practice --reset")
            if not team_state(client, state).get("types_selected"):
                raise ValueError("Select agent types before planning")
            if day["day"] != state["day"]:
                raise ValueError("Day changed while fetching state; run plan again")
            p = make_plan(settings, board, [Agent.from_json(a) for a in day["agents"]], road_statuses(day),
                          board.day_steps[day["day"]], day=day["day"],
                          collected_brands=set(team_state(client, state).get("distinct_types", [])))
            p.actions = pad_day_actions(board, [Agent.from_json(a) for a in day["agents"]],
                                        road_statuses(day), p.actions, board.day_steps[day["day"]])
            save(args.output, {"game_id": settings.game_id, "day": day["day"], "actions": p.actions})
            print_json({"valid": True, "output": args.output, **summary(p)})
        elif args.command == "play":
            if args.max_days < 1 or args.max_wait <= 0:
                raise ValueError("max-days and max-wait must be positive")
            play(client, args)
        return 0
    except (APIError, InvalidPlan, ValueError, KeyError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"Lỗi: {error}", file=sys.stderr, flush=True)
        return 1
    except KeyboardInterrupt:
        print("Đã dừng.", file=sys.stderr)
        return 130
    finally:
        if client:
            client.close()
