"""Match orchestration; storage and solver stay independent of CLI parsing."""
from __future__ import annotations

import json
import time

from hexudon.app.api import APIError
from hexudon.solvers.greedy import Plan, select_kinds
from hexudon.solvers.planning import plan as make_plan, configure_record, record_diagnostics, prepare_solver
from hexudon.core.runtime import total_cpu_seconds
from hexudon.core.models import Agent, Board, road_statuses
from hexudon.core.records import RunStore, save, require_same_round
from hexudon.core.simulator import next_roads, pad_day_actions, simulate_day


def emit(data):
    print(json.dumps(data, ensure_ascii=False, indent=2), flush=True)


def run_offline(settings, args, config):
    prepare_solver(settings)
    board = Board.from_json(config)
    kinds = args.types if args.types is not None else select_kinds(board, settings.planner.get("refuelers", 1), settings.planner.get('role_policy', 'first'))
    agents = board.initial_agents(kinds)
    store = RunStore(settings.output_dir, settings.game_id, args.run_name or settings.run_name + "-offline",
                     config, mode="offline", planner=settings.planner)
    configure_record(store, settings)
    store.data["agent_types"] = kinds
    history, brands, continuation = [], set(), None
    try:
        for day, steps in enumerate(board.day_steps):
            roads = next_roads(board, history)
            observation = {"day": day, "agents": [vars(a) for a in agents],
                           "traffics": [{"pos": p, "status": s} for p, s in roads.items()], "others": []}
            wall, cpu = time.perf_counter(), total_cpu_seconds()
            plan = make_plan(settings, board, agents, roads, steps, day=day, collected_brands=brands,
                             traffic_history=history, continuation=continuation)
            runtime = {"planning_seconds": time.perf_counter() - wall,
                       "cpu_seconds": total_cpu_seconds() - cpu}
            score = store.data["final"]
            row = store.record(day, observation, plan.actions, runtime=runtime, rendezvous=plan.rendezvous,
                         prior_brands=brands, prior_types=score[1], prior_parts=score[2], resolved=True)
            record_diagnostics(store, row, plan, settings, day)
            agents = plan.result.agents
            brands.update(plan.result.brands)
            history.append(plan.result.traffic)
            continuation = getattr(plan, 'continuation', None)
        store.data["traffic_note"] = "Own-team traffic forecast; online always reads the server's roads."
        store.finish("finished")
    except (Exception, KeyboardInterrupt) as error:
        store.event("error", str(error))
        store.finish("interrupted" if isinstance(error, KeyboardInterrupt) else "failed")
        raise
    emit({"output": str(store.path), "final": store.data["final"],
          "complete_match": store.data["complete_match"], "timing": store.data["timing"]})
    return store


def run_play(client, args, *, team_resolver):
    settings = client.settings
    prepare_solver(settings)
    config = client.get("config")
    board = Board.from_json(config)
    try:
        metadata = client.get("board")
    except APIError as error:
        if error.status != 409:
            raise
        metadata = None
    if args.mode == "practice" and metadata is not None and not metadata.get("is_practice", False):
        raise ValueError("This is not a self-paced practice game")
    if args.mode != "practice" and args.reset:
        raise ValueError("--reset is only supported for self-paced practice")
    if args.reset and (metadata is None or metadata.get("no_reset", False)):
        raise ValueError("Practice reset is unavailable: board is hidden or no_reset is enabled")
    store = RunStore(settings.output_dir, settings.game_id, getattr(args, "run_name", None) or settings.run_name,
                     config, mode=args.mode, planner=settings.planner)
    configure_record(store, settings)
    store.data["api"] = {"base_url": settings.base_url, "timeout_seconds": settings.timeout_seconds,
                         "poll_seconds": settings.poll_seconds,
                         "deadline_margin_seconds": settings.deadline_margin_seconds}
    submitted, last_submitted, continuation = 0, None, None
    wait_started = time.monotonic()

    def archive():
        require_same_round(config, client.get("config"))
        server_result = client.get("result")
        replay = {"days": []}
        if submitted:
            try:
                replay = client.get("replay")
            except APIError as error:
                store.event("replay_unavailable", str(error))
        state = client.get("state")
        require_same_round(config, client.get("config"))
        store.reconcile(replay, server_result)
        store.data["server_state"] = state
        finished = state.get("status") == "finished" or state["day"] >= len(board.day_steps)
        store.finish("finished" if finished else "partial")
        emit({"status": store.data["status"], "submitted_days": submitted,
              "final": store.data["final"], "complete_match": store.data["complete_match"],
              "output": str(store.path)})

    try:
        if args.reset:
            previous = {resource: client.get(resource) for resource in ("state", "day", "actions", "replay", "result")}
            store.data["before_reset"] = previous
            store.flush()
            store.event("practice_reset", client.reset_practice())
            print("Đã lưu trận cũ và reset bài luyện tập.", flush=True)
        while submitted < args.max_days:
            state = client.get("state")
            state_received = time.monotonic()
            team = team_resolver(client, state)
            if last_submitted is not None and state["day"] < last_submitted:
                raise ValueError("Server day moved backwards; this game was restarted")
            store.data["team_id"] = next((str(k) for k, v in state.get("teams", {}).items() if v is team), None)
            if store.data["team_id"] is None:
                raise ValueError("Cannot identify our team in the game state")
            if state.get("status") == "finished" or state["day"] >= len(board.day_steps):
                archive()
                return store
            if not team.get("types_selected", False):
                opens_in = state.get("selection_opens_in")
                if opens_in and opens_in > 0:
                    if not args.watch:
                        raise ValueError("Agent selection has not opened; use --watch")
                else:
                    kinds = args.types if args.types is not None else select_kinds(board, settings.planner.get("refuelers", 1), settings.planner.get('role_policy', 'first'))
                    board.initial_agents(kinds)
                    response = client.select(kinds)
                    store.data["agent_types"] = kinds
                    store.event("agent_selection", response)
                    emit({"selected_types": kinds})
                    continue
            if state.get("status") not in ("in_progress", "running") or state["day"] == last_submitted:
                if not args.watch and args.mode != "practice":
                    archive()
                    return store
                if time.monotonic() - wait_started > args.max_wait:
                    raise ValueError("Timed out waiting for the next playable day")
                time.sleep(settings.poll_seconds)
                continue
            day = client.get("day")
            index = day["day"]
            if index != state["day"] or index >= len(board.day_steps):
                if time.monotonic() - wait_started > args.max_wait:
                    raise ValueError("Timed out waiting for consistent day observations")
                time.sleep(settings.poll_seconds)
                continue
            if metadata is None:
                metadata = client.get("board")
                if args.mode == "practice" and not metadata.get("is_practice", False):
                    raise ValueError("This is not a self-paced practice game")
            remaining = state.get("day_deadline_in")
            if args.mode == "live" and day.get("endsAt") is not None and config.get("startsAt") is not None:
                expected_end = config["startsAt"] + sum(config["daySeconds"][:index + 1])
                if abs(day["endsAt"] - expected_end) > 1e-5:
                    raise ValueError("Server deadline belongs to a different round of this game ID")

            def check_deadline():
                if args.mode == "live" and ((remaining is not None and
                        remaining - (time.monotonic() - state_received) <= settings.deadline_margin_seconds)
                        or (day.get("endsAt") is not None and
                            time.time() + settings.deadline_margin_seconds >= day["endsAt"])):
                    raise ValueError("Too close to the deadline to plan and submit safely")

            check_deadline()
            agents = [Agent.from_json(a) for a in day["agents"]]
            store.data["agent_types"] = [int(a.kind) for a in agents]
            prior = store.data["final"]
            if not store.data["rows"] and index > 0:
                details = client.get("result").get("detail", {}).get(store.data["team_id"], {})
                if not details:
                    raise ValueError("Cannot establish cumulative score when resuming mid-match")
                prior = [details["distinct_types"], details["cumulative_daily_types"], details["total_servings"]]
                store.data["initial_score"] = prior
            wall, cpu = time.perf_counter(), total_cpu_seconds()
            roads, steps = road_statuses(day), board.day_steps[index]
            deadlines = []
            if args.mode == "live":
                if remaining is not None:
                    deadlines.append(state_received + remaining)
                if day.get("endsAt") is not None:
                    deadlines.append(time.monotonic() + (day["endsAt"] - time.time()))
            kwargs = {"day": index, "collected_brands": set(team.get("distinct_types", [])),
                      "continuation": continuation}
            if deadlines:
                from hexudon.core.deadline import plan_before

                idle = [[] for _ in agents]
                fallback = Plan(idle, simulate_day(board, agents, roads, idle, steps), [])
                # Reserve local validation and recording time before the configured submit margin.
                cutoff = min(deadlines) - settings.deadline_margin_seconds - 0.35
                plan = plan_before(make_plan, cutoff, fallback, settings, board, agents, roads,
                                   steps, **kwargs)
            else:
                plan = make_plan(settings, board, agents, roads, steps, **kwargs)
            runtime = {"planning_seconds": time.perf_counter() - wall,
                       "cpu_seconds": total_cpu_seconds() - cpu}
            plan.actions = pad_day_actions(board, agents, roads, plan.actions, steps)
            row = store.record(index, day, plan.actions, runtime=runtime, rendezvous=plan.rendezvous,
                               prior_brands=team.get("distinct_types", []), prior_types=prior[1],
                               prior_parts=team.get("total_servings", prior[2]))
            record_diagnostics(store, row, plan, settings, index)
            save(store.path / row["directory"] / "state.json", state)
            check_deadline()
            wall = time.perf_counter()
            response = client.submit(index, plan.actions, args.mode)
            store.accepted(index, response, time.perf_counter() - wall)
            submitted += 1
            last_submitted = index
            continuation = getattr(plan, 'continuation', None)
            wait_started = time.monotonic()
            emit({"day": index, "prediction": row["plan"]["score"], "runtime": row["runtime"], "response": response})
        archive()
        return store
    except (Exception, KeyboardInterrupt) as error:
        store.event("error", str(error))
        store.finish("interrupted" if isinstance(error, KeyboardInterrupt) else "failed")
        raise
