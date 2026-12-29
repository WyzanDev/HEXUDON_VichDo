"""Generate and replay synthetic national-map opponent traffic using the TT package."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sys
import traceback

ROOT = Path(__file__).resolve().parents[2]
DELIVERY = ROOT / "chung_ket/toi/trongtai-20261209"
HEXA = DELIVERY / "hexudon-tt/HEXA_4U"
HOST = DELIVERY / "host/hexudon_host_20261207/src"
OUTPUT = ROOT / "artifacts/tt-vn26-20261214/ghosts"
sys.path[:0] = [str(HEXA), str(HOST)]

from core.simulator import DayState, GameConfig, simulate_day
from hexa import solver
from hexa.game import Game

BUDGET = 0.15
SEED = 20261214
ENGINE = replace(solver.get_engine("hexa4u"), day_window=1)
SURROGATE = "team-0"


def fingerprint(path):
    return sha256(path.read_bytes()).hexdigest()


def save(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8")
    temporary.replace(path)


def frozen_day(game, state, others, actions, results, teams):
    expected_size = (game.players - 1) * len(game.agents)
    assert len(others) == expected_size
    shared_stays = Counter()
    opponent_stays = Counter()
    for team in teams:
        start = state[team]
        stays = game.server_stays(start.positions, actions[team], start.road_state, start.step_limit)
        frame_stays = Counter(agent["cell"]
                              for frame in results[team]["frames"][2:]
                              for agent in frame["agents"] if game.cells[agent["cell"]] == 1)
        assert stays == frame_stays, (start.day, team)
        shared_stays.update(stays)
        if team != SURROGATE:
            opponent_stays.update(stays)
    return {"others": others, "stays": dict(sorted(opponent_stays.items()))}, shared_stays


def make(job):
    index, path, verify_only = job
    raw = json.loads(path.read_text(encoding="utf-8"))
    game = Game.from_config(raw)
    config = GameConfig.from_snapshot({"responses": {"config": {"data": raw}}})
    teams = tuple(f"team-{team}" for team in range(game.players))
    roles = {team: [int(vehicle == number % len(game.agents)) for vehicle in range(len(game.agents))]
             for number, team in enumerate(teams)}
    seeds = {team: [SEED + 10000 * index + 100 * number + day for day in range(game.days)]
             for number, team in enumerate(teams)}
    meta = {"map": path.name, "map_sha256": fingerprint(path), "binary_sha256": fingerprint(ENGINE.bin),
            "surrogate": SURROGATE, "mode": 0, "threads": 1, "day_window": 1,
            "budget_seconds": BUDGET, "roles": roles, "seeds": seeds}
    replay_path = OUTPUT / "reference" / (path.stem + ".json")
    frozen_path = OUTPUT / (path.stem + ".json")
    reference = json.loads(replay_path.read_text()) if verify_only else None
    if verify_only:
        assert reference["map_config"] == raw and reference["x_meta"] == meta
        plans = {(entry["day"], entry["team_id"]): entry["plan"] for entry in reference["gactions"]["actions"]}
        assert len(plans) == game.players * game.days
    positions = {team: tuple(game.agents) for team in teams}
    fuels = {team: tuple(0 if kind else game.fuel_limit for kind in roles[team]) for team in teams}
    tc2 = Counter()
    tc3 = Counter()
    replay_days = []
    replay_actions = []
    history_brands = {team: set() for team in teams}
    shared = {}
    frozen = []
    for day in range(game.days):
        expected_road = game.statuses_from_stays(shared.get(day - 1), shared.get(day - 2))
        states = {team: DayState(day, game.day_steps[day], positions[team], fuels[team], tuple(roles[team]),
                                 expected_road) for team in teams}
        others = [{"pos": pos, "kind": kind} for team in teams if team != SURROGATE
                  for pos, kind in zip(positions[team], roles[team], strict=True)]
        actions = {}
        for team, state in states.items():
            try:
                if verify_only:
                    actions[team] = plans[day, team]
                else:
                    inputs = solver.build_input(
                        game, mode=0, day=day, types=list(state.types), positions=list(state.positions),
                        fuels=list(state.fuels), statuses=state.road_state, our_prev={}, others=[{}],
                        history_brands=history_brands[team], seconds=BUDGET, threads=1, seed=seeds[team][day],
                        engine=ENGINE,
                    )
                    plan = solver.run(inputs, len(state.types), timeout=BUDGET + 1.5, engine=ENGINE)
                    if plan["cut"] is not None or plan["types"] != roles[team] or len(plan["days"]) != 1:
                        raise ValueError(f"invalid solver result (cut={plan['cut']}, types={plan['types']})")
                    actions[team] = plan["actions"]
            except Exception as error:
                raise RuntimeError(f"{path.name}, day {day}, {team} solver failure") from error
        results = {}
        day_teams = []
        for team, state in states.items():
            try:
                result = simulate_day(config, state, actions[team], mode="server", record_frames=True)
            except Exception as error:
                raise RuntimeError(f"{path.name}, day {day}, {team} server replay failed") from error
            results[team] = result
            positions[team] = tuple(result["positions"])
            fuels[team] = tuple(result["fuels"])
            history_brands[team].update(result["brands"])
            tc2[team] += len(result["brands"])
            tc3[team] += result["servings"]
            day_teams.append({"team_id": team, "kinds": roles[team], "servings": result["servings"],
                              "types": len(result["brands"]), "refuel_events": result["refuel_events"],
                              "submitted": True, "frames": result["frames"]})
            replay_actions.append({"day": day, "team_id": team, "plan": actions[team]})
        replay_days.append({"day": day, "steps": game.day_steps[day],
                            "road_condition": {str(pos): level for pos, level in expected_road.items()},
                            "teams": day_teams})
        daily, shared[day] = frozen_day(game, states, others, actions, results, teams)
        frozen.append(daily)
    frozen_output = {"days": frozen}
    scores = {team: (len(history_brands[team]), tc2[team], tc3[team]) for team in teams}
    replay_output = {"map_config": raw, "replay": {"days": replay_days}, "gactions": {"actions": replay_actions},
                     "scores": {team: list(score) for team, score in scores.items()}, "x_meta": meta}
    if verify_only:
        assert replay_output == reference, path.name
        assert json.dumps(frozen_output) == json.dumps(json.loads(frozen_path.read_text())), path.name
    else:
        save(replay_path, replay_output)
        save(frozen_path, frozen_output)
    return (f"{path.name}: {game.days} days x {game.players} teams, "
            f"{sum(sum(daily['stays'].values()) for daily in frozen)} opponent road stays, "
            f"frozen SHA256 {fingerprint(frozen_path)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true", help="replay saved actions without rerunning planners")
    options = parser.parse_args()
    maps = sorted((ROOT / "chung_ket/maps/vn-2026").glob("*.json"))
    assert len(maps) == 15
    assert ENGINE.bin == HEXA / "hexa4u/bin/hexa4u" and ENGINE.bin.is_file()
    (OUTPUT / "reference").mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as workers:
        futures = {workers.submit(make, (index, path, options.verify_only)): path for index, path in enumerate(maps)}
        failures = []
        for future in as_completed(futures):
            try:
                print(future.result(), flush=True)
            except Exception:
                traceback.print_exc()
                failures.append(futures[future].name)
    if failures:
        raise RuntimeError(f"failed maps: {', '.join(failures)}")
    print(f"{'Verified' if options.verify_only else 'Generated'} {len(maps)} synthetic references.", flush=True)


if __name__ == "__main__":
    main()
