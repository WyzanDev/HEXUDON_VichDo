"""HEXA as an external solver for the IUHEXUDON third-party host client.

The host's client (`online_pvp_client.py`) starts the solver once per phase and
talks to it over stdin/stdout:

* agent types: stdin `{"game_id", "responses": {"config": {"data": cfg}, "day": {"data": {}}}}`,
  stdout one JSON line `{"types": [...]}`. The type budget is the client's `--time`
  for this call (with `--time auto`: its type budget); `--types-time N` caps it at N
  seconds, e.g. 12 for an old client that kills the wait after 15 s.
* each day: stdin also holds `responses.day.data` (agents, others, traffics) and
  `x_history` (this match's earlier days: day, actions, day_data); stdout one JSON
  line `{"actions": [...]}`. Progress goes to stderr; the client shows its last line.

The solver itself is stateless per call, so past days are rebuilt from
`x_history` (our road stays by the BTC server rule, brands via the shared replay)
plus a small state file in `.local/hexa/host/` that also keeps yesterday's plan
as a warm start. Every plan is replay-checked before it is printed; a plan that
fails the check, or no plan at all (the core gave none before it was cut short),
is replaced by waiting all day. A type choice that fails makes every agent a
patrol, so that the client always gets an answer.

Road traffic is divided by the number of teams in the match, counted from the
opponents' agents in the day data (the host ignores the config's `players`).

Deadlines. The client kills the solver when its budget for the call runs out, and
with `--time auto` it passes that budget as `--time` (the type budget for the type
call, the day's budget for a day). The type choice therefore ends `TYPES_RESERVE`
seconds before `--time` (counted from this process's start), before 0.9 x the
config's `agent_selection_time_limit` (where the client kills the type call in
either mode), or after `--types-time`, whichever comes first. A day ends before the
client's kill time `deadline_epoch` (the client puts it in the day data, with a
fixed `--time` too): the core gets the time left minus `DAY_RESERVE`, at most
`--time`, and is itself killed `POST_RESERVE` seconds before the deadline, so the
replay check and the answer always fit. Without `deadline_epoch` a day gets
`--time` (capped by `endsAt` minus `--margin`), as before.

    python online_pvp_client.py <repo>/hexa5/host_solver.py --time auto --server <url> --game <id> --team <name>
    python online_pvp_client.py <repo>/hexa/hexa_host.cmd --time 15 --server <url> --game <id> --team <name>
"""
from __future__ import annotations

import time

T_PROC = time.time()   # before the imports below: the client's budget for this call started at about this moment

import argparse  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from hexudon_cli.core.day import Board, DayState, ReplayError, Spot, simulate_day  # noqa: E402

from hexa import solver  # noqa: E402
from hexa.fleet import choose_types as choose_fleet  # noqa: E402
from hexa.game import STATUS_NAMES, Game  # noqa: E402
from hexa.traffic import others_scenario  # noqa: E402

STATUS_BY_NAME = {"smooth": 0, "free": 0, "congested": 1, "busy": 1, "jammed": 2}
TYPES_TEAMS = 2  # traffic divisor while choosing agent types, before any opponent is visible
# Seconds kept free before the client's kill time (see "Deadlines" above). TYPES_RESERVE covers the interpreter's
# start before T_PROC, the type choice running a little past its budget and the answer; DAY_RESERVE the core ending
# a little past its time limit, the replay check, the state file and the answer; POST_RESERVE what follows a core
# killed at its timeout.
TYPES_RESERVE = 1.0
DAY_RESERVE = 0.9
POST_RESERVE = 0.4


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _seconds(text: str | None, default: float) -> float:
    try:
        return float(text)
    except (TypeError, ValueError):
        return default


def _data(resp) -> dict:
    """`responses.X` may be {"status", "data"} or the bare object."""
    if isinstance(resp, dict) and isinstance(resp.get("data"), dict):
        return resp["data"]
    return resp if isinstance(resp, dict) else {}


def _status(v) -> int:
    if isinstance(v, str):
        return STATUS_BY_NAME.get(v.lower(), 0)
    return max(0, min(2, int(v)))


def statuses_of(day_data: dict) -> dict[int, int]:
    out = {}
    for t in day_data.get("traffics") or []:
        if isinstance(t, dict) and "pos" in t:
            out[int(t["pos"])] = _status(t.get("status", 0))
    return out


def teams_in_match(day_data: dict, n_ours: int) -> int | None:
    """Teams in this match (us + opponents), counted from the opponents' agents.

    The host divides road stays by this number, not by the config's `players`
    (host replays of a 2-team match, 59 in the config: 0-4 wrong road statuses
    per map with 2, 336-847 with 59). None when the day data has no `others` list.
    """
    others = day_data.get("others")
    if not isinstance(others, list):
        return None
    return 1 + math.ceil(len(others) / max(1, n_ours))


def board_of(game: Game) -> Board:
    return Board(game.height, game.width, tuple(game.cells),
                 tuple(Spot(s["brand"], s["pos"], s["stocks"]) for s in game.spots),
                 game.fuel_limit, tuple(game.day_steps))


def record_of(day_data: dict, actions: list[list[int]]) -> dict:
    agents = day_data.get("agents") or []
    return {"positions": [int(a["pos"]) for a in agents], "fuels": [int(a.get("fuel", 0)) for a in agents],
            "kinds": [int(a.get("kind", 0)) for a in agents],
            "statuses": {str(c): s for c, s in statuses_of(day_data).items()}, "actions": actions}


def replay(game: Game, board: Board, day: int, rec: dict) -> dict:
    statuses = {int(c): s for c, s in rec["statuses"].items()}
    state = DayState(day, game.day_steps[day], tuple(rec["positions"]), tuple(rec["fuels"]), tuple(rec["kinds"]),
                     {c: STATUS_NAMES[statuses.get(c, 0)] for c in game.roads})
    return simulate_day(board, state, rec["actions"])


def state_dir(engine) -> Path:
    env = os.environ.get("HEXA_HOST_STATE")
    return Path(env) if env else solver.get_engine(engine).local / "host"


class State:
    """Per match and team: past days we solved and yesterday's plan (warm start)."""

    def __init__(self, game_id: str, game: Game, engine=None):
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", game_id or "unknown")[:80]
        fp = hashlib.sha1(json.dumps(game.agents).encode()).hexdigest()[:8]
        d = state_dir(engine)
        d.mkdir(parents=True, exist_ok=True)
        self.path = d / f"{safe}-{fp}.json"
        self.log_path = self.path.with_suffix(".log")
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {"days": {}}

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data), encoding="utf-8")
        tmp.replace(self.path)


def choose_types(cfg: dict, args) -> int:
    game = Game.from_config(cfg)
    n = len(game.agents)
    if n == 0:
        log("HEXA: config has no agents; leaving agent types to the client")
        return 1
    t0 = time.time()
    # Opponents are not visible yet: assume the host's usual one opponent unless --players says otherwise.
    game.players = args.players or TYPES_TEAMS
    st = State(args.game_id, game, args.engine)
    # With --time auto the client's budget for this call is --time from about T_PROC. With a fixed --time it is still
    # 0.9 x the selection time the server gives, which the config's limit bounds; either way the smallest one counts.
    spent = time.time() - T_PROC
    seconds = min(args.types_time, args.time - spent - TYPES_RESERVE)
    limit = cfg.get("agent_selection_time_limit") or cfg.get("agentSelectionTimeLimit")
    if isinstance(limit, (int, float)) and limit > 0:
        seconds = min(seconds, 0.9 * limit - spent - TYPES_RESERVE)
    seconds = max(0.5, seconds)
    try:
        with open(st.log_path, "a", encoding="utf-8") as lf:
            types = choose_fleet(game, seconds, args.threads, args.seed, engine=args.engine, log=lf)["types"]
    except Exception as exc:   # no answer would leave the client without types: every agent a patrol
        log(f"HEXA: type choice failed ({type(exc).__name__}: {exc}); every agent a patrol")
        types = [0] * len(game.agents)
    print(json.dumps({"types": types}), flush=True)
    log(f"{args.engine.upper()} types {types} players {game.players} ({time.time() - t0:.1f}s of {seconds:.1f}s)")
    return 0


def plan_day(cfg: dict, day_data: dict, x_history: list, args) -> int:
    t0 = time.time()
    game = Game.from_config(cfg)
    day = int(day_data["day"])
    if day < 0 or day >= game.days:
        log(f"HEXA: day {day} is outside 0..{game.days - 1}")
        return 1
    agents = day_data.get("agents") or []
    n = len(agents)
    positions = [int(a["pos"]) for a in agents]
    fuels = [int(a.get("fuel", 0)) for a in agents]
    kinds = [int(a.get("kind", 0)) for a in agents]
    if not game.agents:
        game.agents = list(positions)
    statuses = statuses_of(day_data)
    board = board_of(game)
    steps = game.day_steps[day]

    st = State(args.game_id, game, args.engine)
    # traffic divisor: teams in this match (the largest count seen in this match so far)
    seen = teams_in_match(day_data, n)
    if seen is not None or st.data.get("teams"):
        st.data["teams"] = max(int(st.data.get("teams") or 1), seen or 1)
        game.players = st.data["teams"]
    if args.players:
        game.players = args.players
    days = st.data.setdefault("days", {})
    for e in x_history or []:
        if isinstance(e, dict) and isinstance(e.get("day"), int) and isinstance(e.get("day_data"), dict) \
                and isinstance(e.get("actions"), list) and e["day"] < day:
            days[str(e["day"])] = record_of(e["day_data"], e["actions"])

    stays: dict[int, dict[int, float]] = {}
    history: set[int] = set()
    missing = []
    for k in range(day):
        rec = days.get(str(k))
        if rec is None:
            missing.append(k)
            continue
        statuses_k = {int(c): s for c, s in rec["statuses"].items()}
        stays[k] = {c: float(v) for c, v in
                    game.server_stays(rec["positions"], rec["actions"], statuses_k, game.day_steps[k]).items()}
        try:
            history |= set(replay(game, board, k, rec)["brands"])
        except ReplayError as exc:
            log(f"HEXA: replay of day {k} failed ({exc}); its brands are not counted")
    if missing:
        log(f"HEXA: no record of days {missing}; traffic and brand history are partial")

    kill = day_data.get("deadline_epoch")   # the client kills this process then (it puts it in the day data)
    if isinstance(kill, (int, float)) and kill > 1e9:
        # the client puts it there with a fixed --time too: --time still caps the day
        left = kill - time.time()
        seconds = max(0.2, min(args.time, left - DAY_RESERVE))
        timeout = max(0.1, min(seconds + solver.GRACE, left - POST_RESERVE))
    else:
        seconds = args.time
        ends = day_data.get("endsAt")
        if isinstance(ends, (int, float)) and ends > 1e9:
            seconds = min(seconds, ends - time.time() - args.margin)
        seconds = max(1.0, seconds)
        timeout = seconds + solver.GRACE

    prev1, prev2 = stays.get(day - 1, {}), stays.get(day - 2, {})
    n_window = min(solver.get_engine(args.engine).window(), game.days - day)
    others = others_scenario(game, day, statuses, prev1, prev2, n_window, args.seed * 1000 + day)
    warm = st.data.get("warm") if st.data.get("warm_day") == day - 1 else None
    inp = solver.build_input(game, mode=0, day=day, types=kinds, positions=positions, fuels=fuels,
                             statuses=statuses, our_prev=prev1, others=others, history_brands=history,
                             seconds=seconds, threads=args.threads, seed=args.seed + day,
                             warm=solver.warm_from_routes([[tuple(x) for x in r] for r in warm]) if warm else None,
                             engine=args.engine)
    try:
        with open(st.log_path, "a", encoding="utf-8") as lf:
            res = solver.run(inp, n, timeout=timeout, log=lf, engine=args.engine)
        actions = res["actions"]
    except RuntimeError as exc:   # the core gave no plan before it was cut short
        log(f"HEXA: no plan for day {day} ({exc}); waiting all day instead")
        res = None
        actions = [[-steps] for _ in range(n)]
    rec = {"positions": positions, "fuels": fuels, "kinds": kinds,
           "statuses": {str(c): s for c, s in statuses.items()}, "actions": actions}
    try:
        out = replay(game, board, day, rec)
        summary = f"brands {len(out['brands'])} servings {out['servings']}" if res else "fallback wait"
        if res and res["cut"]:
            summary += f" (solver cut short: {res['cut']})"
    except ReplayError as exc:
        log(f"HEXA: plan for day {day} failed the replay check ({exc}); waiting all day instead")
        actions = [[-steps] for _ in range(n)]
        rec["actions"] = actions
        summary = "fallback wait"
    days[str(day)] = rec
    st.data["warm"] = res["routes"] if res else None
    st.data["warm_day"] = day
    st.save()
    print(json.dumps({"actions": actions}), flush=True)
    log(f"{args.engine.upper()} day {day}: {summary} window {[d['brands'] for d in res['days']] if res else []} "
        f"players {game.players} ({time.time() - t0:.1f}s, core {seconds:.1f}s)")
    return 0


def main(argv: list[str] | None = None, default_engine: str = "hexa", day_planner=None) -> int:
    """`day_planner` replaces plan_day for the day calls (HEXA5de2: hexa5/m2day.py); the type call is unchanged."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--engine", choices=sorted(solver.ENGINES), default=default_engine)
    ap.add_argument("--time", default="15", help="seconds per day (the host client passes its --time here)")
    ap.add_argument("--types-time", default="auto",
                    help="most seconds for agent types; auto (default): the client's budget for the call (--time). "
                         "Give 12 for an old client that waits at most 15 s.")
    ap.add_argument("--threads", type=int, default=24)
    ap.add_argument("--margin", type=float, default=3.0, help="seconds kept free before the day ends (endsAt)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--players", type=int, default=0,
                    help="traffic divisor; default: teams in this match, counted from the opponents' agents "
                         f"({TYPES_TEAMS} while choosing types). The config's `players` is not used.")
    args = ap.parse_args(argv)
    args.time = _seconds(args.time, 15.0)
    # TC4 counts day answers only, so the type choice may use the client's whole type budget
    args.types_time = float("inf") if str(args.types_time).lower() == "auto" else _seconds(args.types_time, 10.0)
    payload = json.loads(sys.stdin.read() or "{}")
    responses = payload.get("responses") or {}
    cfg = _data(responses.get("config"))
    day_data = _data(responses.get("day"))
    args.game_id = str(payload.get("game_id") or cfg.get("game_id") or "unknown")
    if not cfg:
        log("HEXA: payload has no config")
        return 1
    solver.ensure_built(args.engine)
    if not isinstance(day_data.get("day"), int) or not day_data.get("agents"):
        return choose_types(cfg, args)
    return (day_planner or plan_day)(cfg, day_data, payload.get("x_history") or [], args)


if __name__ == "__main__":
    sys.exit(main())
