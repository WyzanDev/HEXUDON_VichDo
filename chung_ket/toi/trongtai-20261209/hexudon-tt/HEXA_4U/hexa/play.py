"""Play a BTC practice game end to end with the HEXA solver.

Uses room/config.json for base_url and token (game_id is given on the command
line). Safety rules from AGENTS.md:
* every write requires board.is_practice == true;
* each plan is replay-validated and the live day re-checked right before POST;
* each POST is sent once; an unknown outcome is journaled and the run stops.

    python -m hexa.play --game <question id> [--reset] [--seconds 20] [--threads 24]
    python -m hexa2.play --game <question id> ...   (same driver, HEXA2 engine)
"""
from __future__ import annotations

import argparse
import functools
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from room.common import _request, http_get, http_post, load_config  # noqa: E402
from hexudon_cli import replay  # noqa: E402

from . import solver  # noqa: E402
from .fleet import choose_types as choose_fleet  # noqa: E402
from .game import Game  # noqa: E402
from .traffic import others_scenario  # noqa: E402



print = functools.partial(print, flush=True)  # noqa: A001


class Stop(Exception):
    pass


def _cfg(game_id: str) -> dict:
    cfg = load_config()
    cfg = dict(cfg)
    cfg["game_id"] = game_id
    cfg["debug"] = False
    # BTC sometimes answers a POST after more than 5 s; a short timeout turns an
    # accepted submission into an "unknown" outcome. Waiting longer is harmless.
    cfg["http_timeout_seconds"] = max(15, int(cfg.get("http_timeout_seconds") or 0))
    cfg["paths"] = dict(cfg["paths"], score="/api/game/practice/score", reset="/api/game/practice/reset",
                        actions="/api/game/practice/actions")
    return cfg


def _get(cfg: dict, name: str, tries: int = 5) -> dict:
    """GET with retries (reads are safe to repeat). 409 on /day is a real answer, not retried."""
    r = http_get(cfg, name)
    for i in range(tries - 1):
        if r["ok"] or r["status"] in (401, 403, 404, 409, 422):
            break
        time.sleep(0.5 * (i + 1))
        r = http_get(cfg, name)
    return r


def fetch(cfg: dict) -> dict:
    out = {}
    for name in ("config", "board", "day", "state"):
        out[name] = _get(cfg, name)
    return out


def practice_score(cfg: dict, composite: str) -> dict | None:
    c2 = dict(cfg, game_id=composite)
    r = _request(c2, "score", "GET")
    return r["data"] if r["ok"] else {"status": r["status"], "data": r["data"]}


def snapshot(responses: dict, game_id: str) -> dict:
    return {
        "schema_version": "hexudon.snapshot/v1", "complete_for_submit": True,
        "responses": {k: {"ok": True, "status": v["status"], "data": v["data"]} for k, v in responses.items() if v["ok"]},
        "target": {"game_id": game_id, "adapter": "btc", "mode": "practice"},
    }


class Journal:
    def __init__(self, game_id: str, engine=None):
        self.dir = solver.get_engine(engine).local / "runs" / game_id[:8]
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "journal.json"
        self.data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {"game_id": game_id, "days": {}}

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def reset(self) -> None:
        old = self.path.with_name(f"journal-{int(time.time())}.json")
        if self.path.exists():
            self.path.replace(old)
        self.data = {"game_id": self.data["game_id"], "days": {}}
        self.save()


def run_game(game_id: str, seconds: float, types_seconds: float, threads: int, seed: int, reset: bool,
             engine=None) -> dict:
    eng = solver.get_engine(engine)
    cfg = _cfg(game_id)
    journal = Journal(game_id, eng)
    log = open(journal.dir / "solver.log", "a", encoding="utf-8")
    board = _get(cfg, "board")
    if not board["ok"] or not isinstance(board["data"], dict) or board["data"].get("is_practice") is not True:
        raise Stop(f"board not confirmed as practice (status {board['status']})")
    composite = board["data"].get("game_id") or game_id
    if reset:
        before = practice_score(cfg, composite)
        journal.data.setdefault("scores_before_reset", []).append({"at": time.time(), "score": before})
        journal.save()
        r = http_post(cfg, "reset", {"game_id": game_id})
        if not (r["status"] and 200 <= r["status"] < 300):
            raise Stop(f"reset failed: {r['status']} {str(r['data'])[:200]}")
        journal.reset()
        journal.data["scores_before_reset"] = [{"at": time.time(), "score": before}]
        journal.save()
        print(f"[{game_id[:8]}] reset done (score before: {json.dumps(before)[:200]})")
    resp = fetch(cfg)
    game = Game.from_config(resp["config"]["data"])
    n = len(game.agents)
    state = resp["state"]["data"] or {}
    if state.get("status") == "selecting_agents" or (isinstance(state.get("day"), int) and state["day"] < 0):
        res = choose_fleet(game, types_seconds, threads, seed, engine=eng, log=log)
        types = res["types"]
        b2 = _get(cfg, "board")
        if not (b2["ok"] and b2["data"].get("is_practice") is True):
            raise Stop("practice not re-confirmed before choosing types")
        r = http_post(cfg, "types", {"game_id": game_id, "types": types})
        journal.data["types"] = {"types": types, "status": r["status"], "data": r["data"]}
        journal.save()
        if r["status"] is None:
            raise Stop("agent types POST outcome unknown; check the server before continuing")
        if not 200 <= r["status"] < 300:
            raise Stop(f"agent types rejected: {r['status']} {str(r['data'])[:200]}")
        how = f"window score {res['score']:.1f}" if res["stage"] == "core" else f"whole-game {res['stage']} round"
        print(f"[{game_id[:8]}] types {types} ({how})")
    while True:
        resp = fetch(cfg)
        day_data = resp["day"]["data"] if resp["day"]["ok"] else None
        if not isinstance(day_data, dict) or not isinstance(day_data.get("day"), int):
            st = resp["state"]["data"] or {}
            if st.get("status") == "finished":
                break
            raise Stop(f"day not available (status {resp['day']['status']}, state {st.get('status')})")
        day = day_data["day"]
        if day >= game.days:
            break
        bd = resp["board"]["data"] if resp["board"]["ok"] else None
        if not isinstance(bd, dict) or bd.get("is_practice") is not True:
            raise Stop(f"board not confirmed as practice before day {day} (status {resp['board']['status']})")
        agents = day_data["agents"]
        types = [int(a["kind"]) for a in agents]
        positions = [int(a["pos"]) for a in agents]
        fuels = [int(a["fuel"]) for a in agents]
        statuses = {int(t["pos"]): int(t["status"]) for t in day_data.get("traffics", [])}
        days = journal.data["days"]
        stays = {int(k): {int(c): float(v) for c, v in d.get("road_stay_server", d.get("road_stay", {})).items()}
                 for k, d in days.items() if d.get("sent") == "ok"}
        prev1, prev2 = stays.get(day - 1, {}), stays.get(day - 2, {})
        if day >= 1:
            pred = game.statuses_from_stays(prev1, prev2)
            diff = sum(1 for c in game.roads if pred.get(c, 0) != statuses.get(c, 0))
            if diff and game.players == 1:
                print(f"[{game_id[:8]}] ! day {day}: {diff} road statuses differ from our traffic model")
        history = set()
        for k, d in days.items():
            if int(k) < day and d.get("sent") == "ok":
                history |= set(d.get("brand_ids", []))
        n_window = min(eng.window(), game.days - day)
        others = others_scenario(game, day, statuses, prev1, prev2, n_window, seed * 1000 + day)
        warm = journal.data.get("warm") if journal.data.get("warm_day") == day - 1 else None
        inp = solver.build_input(game, mode=0, day=day, types=types, positions=positions, fuels=fuels,
                                 statuses=statuses, our_prev=prev1, others=others, history_brands=history,
                                 seconds=seconds, threads=threads, seed=seed + day,
                                 warm=solver.warm_from_routes(warm) if warm else None, engine=eng)
        t0 = time.time()
        try:
            res = solver.run(inp, n, timeout=seconds + solver.GRACE, log=log, engine=eng)
        except RuntimeError as exc:
            raise Stop(f"day {day}: no plan from the solver ({exc}); nothing sent")
        if res["cut"]:
            print(f"[{game_id[:8]}] ! day {day}: solver cut short ({res['cut']}), its last plan is used")
        body = {"game_id": game_id, "day": day, "actions": res["actions"]}
        snap = snapshot(resp, game_id)
        check = replay.validate(body, snap)
        live = _get(cfg, "day")
        if not (live["ok"] and isinstance(live["data"], dict) and live["data"].get("day") == day):
            raise Stop(f"live day changed before submit (status {live['status']})")
        r = http_post(cfg, "actions", body)
        sent = ("ok" if r["status"] is not None and 200 <= r["status"] < 300 else
                "unknown" if r.get("sent_unknown") or r["status"] is None else "rejected")
        days[str(day)] = {"sent": sent, "status": r["status"], "error": r.get("error"), "brands": check["brands"], "servings": check["servings"],
                          "brand_ids": check["brand_ids"], "road_stay": check["road_stay"],
                          "road_stay_server": {str(c): v for c, v in
                                               game.server_stays(positions, res["actions"], statuses, game.day_steps[day]).items()},
                          "actions": res["actions"],
                          "window": res["days"], "solve_seconds": round(res["wall"], 2)}
        journal.data["warm"] = res["routes"]
        journal.data["warm_day"] = day
        journal.save()
        print(f"[{game_id[:8]}] day {day}: brands {check['brands']} servings {check['servings']} "
              f"window {[d['brands'] for d in res['days']]} {sent} ({time.time() - t0:.1f}s)")
        if sent == "unknown":
            raise Stop(f"day {day} POST outcome unknown; journal kept, not resending")
        if sent == "rejected":
            raise Stop(f"day {day} rejected: {r['status']} {str(r['data'])[:200]}")
    score = practice_score(cfg, composite)
    journal.data["final_score"] = score
    journal.save()
    days = journal.data["days"]
    summary = {"game_id": game_id, "c2": sum(d["brands"] for d in days.values()),
               "c3": sum(d["servings"] for d in days.values()), "server_score": score}
    print(f"[{game_id[:8]}] finished: daily brands {summary['c2']} servings {summary['c3']} server {json.dumps(score)[:300]}")
    return summary


def main(argv: list[str] | None = None, default_engine: str = "hexa") -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--game", nargs="+", required=True)
    ap.add_argument("--engine", choices=sorted(solver.ENGINES), default=default_engine)
    ap.add_argument("--seconds", type=float, default=20.0)
    ap.add_argument("--types-seconds", type=float, default=20.0)
    ap.add_argument("--threads", type=int, default=24)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--reset", action="store_true", help="reset the practice game first (records the old score)")
    a = ap.parse_args(argv)
    solver.ensure_built(a.engine)
    out = []
    for g in a.game:
        try:
            out.append(run_game(g, a.seconds, a.types_seconds, a.threads, a.seed, a.reset, a.engine))
        except Stop as exc:
            print(f"[{g[:8]}] STOP: {exc}")
            out.append({"game_id": g, "error": str(exc)})
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
