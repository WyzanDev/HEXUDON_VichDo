"""JP-rules arena: one full game of a client (default: the champion IUH.Brainiac's hexthi, patched copy) against a
fixed environment, refereed by jp_rules.

    python3 -I arena.py --map MAP.json --env recorded:environments/X.json | ghost:ghosts/X.json --out RUN_DIR
                        [--scale 2] [--slack 5] [--threads 0]

- Server: the hexthi fake BTC server (same paths and shapes as the VN BTC server) with the day resolved, POSTs
  validated and road statuses derived by jp_rules. A team without a type selection gets all patrols (Q&A A53); a team
  without a valid plan waits all day (A55).
- Environment:
  * recorded: road statuses and the other teams' dawn cars of every day as the real server sent them (our plans do
    not move the traffic; the real teams already did);
  * ghost: the synthetic opponents' road stays (ghosts_jp.py) plus our own stays decide tomorrow's statuses.
- Time (fair sequential replacement of the two contest machines): every day lasts scale x daySeconds + slack and
  the type selection scale x selection seconds + slack. hexthi without an M3 machine plans each day with HEXA4U for
  half of the time and M3 for the other half, then judges, so each planner gets about one contest day and the judge
  the slack. The client and every core run alone on this machine (one game at a time).
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CLIENT_ROOT = ROOT / "versions/hexthi-jp-20261218"
sys.path[:0] = [str(HERE), str(CLIENT_ROOT / "tools"), str(CLIENT_ROOT / "hexa_repo"), str(CLIENT_ROOT / "hexa_repo/src")]

import fake_btc  # noqa: E402
import jp_rules as jp  # noqa: E402

TEAM = "9999"  # must not collide with any recorded team id (VN and JP logs use small ids)


class Arena(fake_btc.Fake):
    def __init__(self, cfg: dict, env_kind: str, env: dict, scale: float, slack: float, sel_base: float):
        self.base_cfg = dict(cfg)
        day_base = float(cfg["daySeconds"][0])
        a = SimpleNamespace(days=len(cfg["daySteps"]), day_seconds=scale * day_base + slack,
                            select_seconds=scale * sel_base + slack, dummies=0,
                            config_players=int(cfg.get("players") or 1), practice=False)
        super().__init__(cfg, a, gid="arena")
        self.cfg["daySeconds"] = [scale * float(s) + slack for s in cfg["daySeconds"][:a.days]]
        self.jboard = jp.Board.from_config(cfg)
        self.env_kind, self.env = env_kind, env
        self.players = int(cfg.get("players") or 1)
        self.busy, self.jammed = int(cfg["busyThreshold"]), int(cfg["jammedThreshold"])
        self.our_stays: list[dict] = []
        self.days_out: list[dict] = []
        self.rejected: list[dict] = []
        self.statuses = self.status_for(0)

    # environment ---------------------------------------------------------------------------
    def env_day(self, d: int) -> dict:
        days = self.env["days"]
        return days[str(d)] if isinstance(days, dict) else days[d]

    def status_for(self, d: int) -> dict[int, int]:
        roads = self.jboard.roads
        if self.env_kind == "recorded":
            rec = {int(c): int(s) for c, s in self.env_day(d)["statuses"].items()}
            return {c: rec.get(c, 0) for c in roads}
        def total(k):
            if k < 0:
                return {}
            t = {int(c): v for c, v in self.env_day(k)["stays"].items()}
            for c, v in self.our_stays[k].items():
                t[c] = t.get(c, 0) + v
            return t
        return jp.statuses(self.jboard, total(d - 1), total(d - 2), self.players, self.busy, self.jammed)

    def others(self, d: int) -> list[dict]:
        return self.env_day(min(d, self.game.days - 1))["others"]

    # clock and day resolution -------------------------------------------------------------
    def sync(self) -> None:
        now = time.time()
        if self.status == "selecting_agents" and now >= self.sel_end:
            for t in self.teams.values():
                if t["types"] is None:
                    t["types"] = [0] * self.n          # A53: no selection -> all patrols
                    t["missed"] = True
            self.start_days(now)
        while self.status == "in_progress" and now >= self.day_end:
            self.resolve_day()

    def start_days(self, now: float) -> None:
        for t in self.teams.values():
            if t["types"] is None:
                t["types"] = [0] * self.n
        super().start_days(now)

    def resolve_day(self) -> None:
        d = self.day
        steps = self.game.day_steps[d]
        status = dict(self.statuses)
        for tid, t in self.teams.items():
            acts = self.plans.get(tid, {}).get(d)
            valid = acts is not None
            try:
                if acts is None:
                    raise jp.InvalidPlan("no_plan")
                r = jp.simulate_day(self.jboard, t["pos"], t["fuel"], t["types"], status, acts, steps)
            except jp.InvalidPlan as exc:
                self.log.append(f"day {d} team {tid}: {exc.reason}, waits all day")
                valid = False
                acts = [[-steps] for _ in range(self.n)]
                r = jp.simulate_day(self.jboard, t["pos"], t["fuel"], t["types"], status, acts, steps)
            t["pos"], t["fuel"] = list(r.positions), list(r.fuels)
            t["brands"] |= r.brands
            t["daily"] += len(r.brands)
            t["servings"] += r.servings
            self.our_stays.append(dict(r.stays))
            self.days_out.append({"day": d, "steps": steps, "valid_plan": valid, "types": len(r.brands),
                                  "servings": r.servings, "match_types": len(t["brands"]),
                                  "post_seconds": round(self.last_post.get(tid, {}).get(d, -1.0), 2),
                                  "jammed": sum(1 for s in status.values() if s == 2),
                                  "busy": sum(1 for s in status.values() if s == 1), "actions": acts})
            self.log.append(f"day {d} team {tid}: brands {len(r.brands)} servings {r.servings}")
        self.day += 1
        if self.day >= self.game.days:
            self.status, self.day_end = "finished", None
        else:
            self.statuses = self.status_for(self.day)
            self.day_start = self.day_end
            self.day_end = self.day_start + self.cfg["daySeconds"][self.day]

    def post_actions(self, tid: str, body: dict, practice: bool):
        if self.status != "in_progress":
            return 409, {"detail": f"game is {self.status}"}
        if body.get("day") != self.day:
            return 409, {"detail": f"day {body.get('day')} is not the current day {self.day}"}
        t = self.teams[tid]
        try:
            jp.simulate_day(self.jboard, t["pos"], t["fuel"], t["types"], self.statuses, body.get("actions"),
                            self.game.day_steps[self.day])
        except (jp.InvalidPlan, TypeError, ValueError, IndexError) as exc:
            self.rejected.append({"day": self.day, "reason": str(exc)[:200], "t": round(time.time() - self.day_start, 2)})
            return 422, {"detail": f"invalid plan: {exc}"}
        first = self.day not in self.plans.setdefault(tid, {})
        self.plans[tid][self.day] = body["actions"]
        self.last_post.setdefault(tid, {})[self.day] = time.time() - self.day_start
        if first:
            t["days_submitted"] += 1
        return 200, {"message": "Plan accepted", "day": body["day"]}

    # views ------------------------------------------------------------------------------------
    def day_view(self, tid: str):
        code, body = super().day_view(tid)
        if code == 200:
            body["others"] = self.others(self.day if self.status == "in_progress" else self.game.days - 1)
        return code, body

    def state_view(self) -> dict:
        v = super().state_view()
        for o in self.others(max(0, self.day)):
            if str(o["id"]) == TEAM:
                continue
            v["teams"][str(o["id"])] = {"types_selected": True, "missed_selection": False, "days_submitted": 0,
                                        "agents": []}
        return v


def run_dirs(runs: Path) -> set:
    """The client's per-game run folders (runs/arena-*)."""
    return set(runs.glob("arena-*")) if runs.exists() else set()


def collect_runs(runs: Path, before: set, dest: Path) -> list:
    """Move the run folders created by this game into dest; folders left by an earlier, killed game stay put."""
    new = sorted(run_dirs(runs) - before)
    if new:
        dest.mkdir(parents=True, exist_ok=True)
    for g in new:
        shutil.move(str(g), str(dest / g.name))
    for g in sorted(before):
        print(f"arena: {g} predates this game and was not collected", file=sys.stderr)
    return new


def token() -> str:
    b = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).decode().rstrip("=")
    return b({"alg": "HS256", "typ": "JWT"}) + "." + b({"id": int(TEAM), "name": "arena", "exp": 4102444800}) + ".x"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--map", type=Path, required=True)
    ap.add_argument("--env", required=True, help="recorded:FILE or ghost:FILE")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--scale", type=float, default=2.0)
    ap.add_argument("--slack", type=float, default=5.0)
    ap.add_argument("--threads", type=int, default=0)
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--seed", type=int, default=0, help="the client's solver seed (0: the client's default, 1)")
    a = ap.parse_args()
    cfg = json.loads(a.map.read_text())
    kind, path = a.env.split(":", 1)
    env = json.loads(Path(path).read_text())
    sel = float(cfg.get("agent_selection_time_limit") or 60.0)
    arena = Arena({k: v for k, v in cfg.items() if not k.startswith("_")}, kind, env, a.scale, a.slack, sel)
    port = a.port or (21000 + os.getpid() % 20000)
    srv = fake_btc.serve({"arena": arena}, arena, port)
    a.out.mkdir(parents=True, exist_ok=True)
    conf = {"base_url": f"http://127.0.0.1:{port}/api", "token": token(), "game_id": "arena", "mode": "live",
            "threads": a.threads, "players": 0, "m3": {"url": "", "key": "", "threads": 0}}
    if a.seed:
        conf["seed"] = a.seed
    (a.out / "client_config.json").write_text(json.dumps(conf))
    meta = {"map": str(a.map), "env": a.env, "scale": a.scale, "slack": a.slack, "threads": a.threads or os.cpu_count(),
            "day_seconds": arena.cfg["daySeconds"], "select_seconds": arena.cfg["agent_selection_time_limit"],
            "started": time.strftime("%Y-%m-%d %H:%M:%S")}
    runs_before = run_dirs(CLIENT_ROOT / "runs")
    t0 = time.time()
    with open(a.out / "client.log", "w") as log:
        proc = subprocess.Popen([sys.executable, str(CLIENT_ROOT / "client/hexclient.py"), "--config",
                                 str(a.out / "client_config.json")], stdout=log, stderr=subprocess.STDOUT,
                                cwd=CLIENT_ROOT, start_new_session=True)
        limit = arena.cfg["agent_selection_time_limit"] + sum(arena.cfg["daySeconds"]) + 120
        while proc.poll() is None and time.time() - t0 < limit:
            with arena.lock:
                arena.sync()
            time.sleep(0.2)
        if proc.poll() is None:
            os.killpg(proc.pid, 15)
    with arena.lock:
        arena.sync()
    t = arena.teams.get(TEAM)
    res = {"meta": meta, "wall_seconds": round(time.time() - t0, 1), "status": arena.status,
           "tc1": len(t["brands"]) if t else 0, "tc2": t["daily"] if t else 0, "tc3": t["servings"] if t else 0,
           "missed_selection": bool(t and t["missed"]), "types": t["types"] if t else None,
           "days": arena.days_out, "rejected_posts": arena.rejected, "log": arena.log}
    (a.out / "result.json").write_text(json.dumps(res, indent=1) + "\n")
    collect_runs(CLIENT_ROOT / "runs", runs_before, a.out / "client_runs")
    srv.shutdown()
    print(json.dumps({k: res[k] for k in ("status", "tc1", "tc2", "tc3", "missed_selection", "wall_seconds")}))
    return 0 if arena.status == "finished" else 1


if __name__ == "__main__":
    sys.exit(main())
