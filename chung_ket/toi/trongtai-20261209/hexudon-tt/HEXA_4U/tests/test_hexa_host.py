"""HEXA through the IUHEXUDON host client protocol (stdin/stdout), on a loopback fake host.

Synthetic maps only. The end-to-end test with the host's own client runs only
when HEXA_PVP_CLIENT points to `online_pvp_client.py`.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from fake_iuh_host import FakeHost, synthetic_config  # noqa: E402

from hexa import solver  # noqa: E402
from hexa.game import Game  # noqa: E402

SOLVER = [sys.executable, str(ROOT / "hexa" / "host_solver.py"), "--time", "1", "--types-time", "2", "--threads", "2"]


def run_solver(payload: dict, state_dir: Path, engine: str = "hexa", env: dict | None = None) -> dict:
    env = dict(os.environ, HEXA_HOST_STATE=str(state_dir), **(env or {}))
    p = subprocess.run(SOLVER + ["--engine", engine], input=json.dumps(payload), capture_output=True, text=True,
                       timeout=60, env=env)
    assert p.returncode == 0, p.stderr
    lines = [l for l in p.stdout.splitlines() if l.strip()]
    assert lines, p.stderr
    return json.loads(lines[-1])


def test_game_from_flat_host_config():
    cfg = synthetic_config()
    flat = {k: v for k, v in cfg.items() if k not in ("map", "busyThreshold", "jammedThreshold")}
    flat.update(width=12, height=12, cells=[v for row in cfg["map"]["cells"] for v in row],
                agents=[{"pos": p} for p in cfg["agents"]])
    g = Game.from_config(flat)
    assert g.cells == Game.from_config(cfg).cells and g.agents == cfg["agents"]
    assert (g.busy, g.jammed) == (2.0, 4.0) and set(g.defaults_used) == {"busyThreshold", "jammedThreshold"}


@pytest.mark.parametrize("engine", ["hexa", "hexa2", "hexa3", "hexa4"])
def test_full_match_against_fake_host(tmp_path, engine):
    solver.ensure_built(engine)
    cfg = synthetic_config()
    host = FakeHost(cfg, ["hexa", "idle"], game_id="pvp_unit", config_players=59)
    conf = {"status": 200, "data": host.config()}
    types = run_solver({"game_id": "pvp_unit", "responses": {"config": conf, "day": {"status": 200, "data": {}}},
                        "x_history": []}, tmp_path, engine)["types"]
    assert len(types) == len(cfg["agents"]) and set(types) <= {0, 1}
    assert host.agent_types({"team_id": "hexa", "types": types})[0] == 200
    assert host.agent_types({"team_id": "idle", "types": [0, 0, 1, 0]})[0] == 200
    history = []
    while host.status != "finished":
        day_data = host.day_info("hexa")
        out = run_solver({"game_id": "pvp_unit", "responses": {"config": conf, "day": {"status": 200, "data": day_data}},
                          "x_history": history}, tmp_path, engine)
        history.append({"day": day_data["day"], "actions": out["actions"], "day_data": day_data})
        code, resp = host.actions({"team_id": "hexa", "day": host.day, "actions": out["actions"]})
        assert code == 200, resp
        steps = host.game.day_steps[host.day]
        assert host.actions({"team_id": "idle", "day": host.day, "actions": [[-steps]] * 4})[0] == 200
    assert host.errors == []
    res = host.result()
    assert res["ranking"][0] == "hexa"
    assert res["detail"]["hexa"]["cumulative_daily_types"] > 0
    state = json.loads(next(tmp_path.glob("pvp_unit-*.json")).read_text(encoding="utf-8"))
    assert sorted(state["days"]) == [str(d) for d in range(host.game.days)]
    assert state["teams"] == 2  # traffic divisor: teams in the match, not the config's 59


def test_hexa4_host_answers_when_the_core_gives_no_plan(tmp_path):
    """A core that hangs before its first plan (HEXA4_TESTHANG=0, ended by its watchdog) still leaves the client an
    answer: every agent a patrol for the types, waiting all day for a day."""
    solver.ensure_built("hexa4")
    cfg = synthetic_config()
    n = len(cfg["agents"])
    host = FakeHost(cfg, ["hexa", "idle"], game_id="pvp_hang")
    conf = {"status": 200, "data": host.config()}
    hang = {"HEXA4_TESTHANG": "0"}
    types = run_solver({"game_id": "pvp_hang", "responses": {"config": conf, "day": {"status": 200, "data": {}}},
                        "x_history": []}, tmp_path, "hexa4", hang)["types"]
    assert types == [0] * n
    assert host.agent_types({"team_id": "hexa", "types": types})[0] == 200
    assert host.agent_types({"team_id": "idle", "types": [0, 0, 1, 0]})[0] == 200
    day_data = host.day_info("hexa")
    out = run_solver({"game_id": "pvp_hang", "responses": {"config": conf, "day": {"status": 200, "data": day_data}},
                      "x_history": []}, tmp_path, "hexa4", hang)
    steps = host.game.day_steps[host.day]
    assert out["actions"] == [[-steps]] * n
    assert host.actions({"team_id": "hexa", "day": host.day, "actions": out["actions"]})[0] == 200


def test_teams_in_match_counts_opponent_agents():
    from hexa.host_solver import teams_in_match
    assert teams_in_match({"others": [{"pos": 1, "kind": 0}] * 4}, 4) == 2
    assert teams_in_match({"others": [{"pos": 1, "kind": 0}] * 12}, 4) == 4
    assert teams_in_match({"others": []}, 4) == 1
    assert teams_in_match({}, 4) is None


@pytest.mark.skipif(not os.environ.get("HEXA_PVP_CLIENT"), reason="set HEXA_PVP_CLIENT to online_pvp_client.py")
@pytest.mark.parametrize("engine", ["hexa", "hexa2", "hexa3", "hexa4"])
def test_host_client_end_to_end(tmp_path, engine):
    solver.ensure_built(engine)
    host = FakeHost(synthetic_config(), ["hexa", "sample"], game_id="pvp_e2e")
    srv = host.serve(0)
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    client = os.environ["HEXA_PVP_CLIENT"]
    wrapper = ROOT / engine / (f"{engine}_host.cmd" if os.name == "nt" else f"{engine}_host.sh")
    env = dict(os.environ, HEXA_HOST_STATE=str(tmp_path), PYTHONIOENCODING="utf-8")
    common = ["--server", url, "--game", "pvp_e2e"]
    # output straight to files: a pipe nobody reads fills up and blocks that client (and the match) for good
    with open(tmp_path / "a.txt", "w", encoding="utf-8") as fa, open(tmp_path / "b.txt", "w", encoding="utf-8") as fb:
        a = subprocess.Popen([sys.executable, "-I", client, str(wrapper), "--time", "1", *common, "--team", "hexa"],
                             stdout=fa, stderr=subprocess.STDOUT, env=env, cwd=tmp_path)
        b = subprocess.Popen([sys.executable, "-I", client, "-s", "custom", *common, "--team", "sample"],
                             stdout=fb, stderr=subprocess.STDOUT, env=env, cwd=tmp_path)
        try:
            a.wait(timeout=300)
            b.wait(timeout=60)
        finally:
            for p in (a, b):
                if p.poll() is None:
                    p.kill()
            srv.shutdown()
    out_a = (tmp_path / "a.txt").read_text(encoding="utf-8", errors="replace")
    assert host.status == "finished", out_a[-2000:]
    assert host.errors == [], host.errors
    assert f"{engine.upper()} types" in out_a or "Solver đã chọn" in out_a, out_a[-2000:]
    assert host.result()["detail"]["hexa"]["cumulative_daily_types"] > 0


def _timed_solver(payload: dict, state_dir: Path, *args: str, engine: str = "hexa4u") -> tuple[dict, float]:
    """One solver call as the client makes it; the time includes the interpreter's start."""
    cmd = [sys.executable, str(ROOT / "hexa" / "host_solver.py"), "--engine", engine, "--threads", "2", *args]
    t0 = time.time()
    p = subprocess.run(cmd, input=json.dumps(payload), capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, HEXA_HOST_STATE=str(state_dir)))
    wall = time.time() - t0
    assert p.returncode == 0, p.stderr
    lines = [l for l in p.stdout.splitlines() if l.strip()]
    assert lines, p.stderr
    return json.loads(lines[-1]), wall


def test_host_type_choice_fits_the_clients_budget(tmp_path):
    """With `--time auto` the client passes its type budget as --time and kills the solver when it runs out: the type
    choice answers within --time even when --types-time asks for more."""
    solver.ensure_built("hexa4u")
    cfg = synthetic_config()
    host = FakeHost(cfg, ["hexa", "idle"], game_id="pvp_budget")
    conf = {"status": 200, "data": host.config()}
    out, wall = _timed_solver({"game_id": "pvp_budget", "responses": {"config": conf, "day": {"status": 200, "data": {}}},
                               "x_history": []}, tmp_path, "--time", "3", "--types-time", "10")
    assert len(out["types"]) == len(cfg["agents"]) and wall < 3.0, wall


def test_host_day_ends_before_the_clients_deadline(tmp_path):
    """The client puts its kill time in the day data (`deadline_epoch`): the day's plan is printed before it even when
    --time is longer, and the plan is valid."""
    solver.ensure_built("hexa4u")
    cfg = synthetic_config()
    host = FakeHost(cfg, ["hexa", "idle"], game_id="pvp_deadline")
    conf = {"status": 200, "data": host.config()}
    for team in ("hexa", "idle"):
        assert host.agent_types({"team_id": team, "types": [0, 0, 1, 0]})[0] == 200
    day_data = dict(host.day_info("hexa"), deadline_epoch=time.time() + 3.0)
    out, wall = _timed_solver({"game_id": "pvp_deadline", "responses": {"config": conf, "day": {"status": 200,
                               "data": day_data}}, "x_history": []}, tmp_path, "--time", "15")
    assert wall < 3.0, wall
    assert host.actions({"team_id": "hexa", "day": host.day, "actions": out["actions"]})[0] == 200
    assert host.errors == []


def test_host_fixed_time_caps_both_calls(tmp_path):
    """With a fixed --time the client still puts its (later) kill time in the day data: --time caps the day. The type
    call ends before 0.9 x the config's selection limit even when --time and --types-time ask for more."""
    solver.ensure_built("hexa4u")
    cfg = dict(synthetic_config(), agent_selection_time_limit=3.0)
    host = FakeHost(cfg, ["hexa", "idle"], game_id="pvp_fixed")
    conf = {"status": 200, "data": host.config()}
    out, wall = _timed_solver({"game_id": "pvp_fixed", "responses": {"config": conf, "day": {"status": 200, "data": {}}},
                               "x_history": []}, tmp_path, "--time", "15", "--types-time", "10")
    assert len(out["types"]) == len(cfg["agents"]) and wall < 2.7, wall
    for team in ("hexa", "idle"):
        assert host.agent_types({"team_id": team, "types": [0, 0, 1, 0]})[0] == 200
    day_data = dict(host.day_info("hexa"), deadline_epoch=time.time() + 30.0)
    out, wall = _timed_solver({"game_id": "pvp_fixed", "responses": {"config": conf, "day": {"status": 200,
                               "data": day_data}}, "x_history": []}, tmp_path, "--time", "1")
    assert wall < 6.0, wall
    assert host.actions({"team_id": "hexa", "day": host.day, "actions": out["actions"]})[0] == 200


@pytest.mark.skipif(not os.environ.get("HEXA_PVP_CLIENT"), reason="set HEXA_PVP_CLIENT to online_pvp_client.py")
def test_host_client_time_auto_end_to_end(tmp_path):
    """`online_pvp_client.py <hexa4u/host_solver.py> --time auto` with short day and type limits: the client takes
    HEXA4U's types and every day's plan from the solver (no fallback), and the match finishes."""
    solver.ensure_built("hexa4u")
    cfg = dict(synthetic_config(), daySeconds=[3.0] * 4, agent_selection_time_limit=5.0)
    host = FakeHost(cfg, ["hexa", "sample"], game_id="pvp_auto")
    srv = host.serve(0)
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    client = os.environ["HEXA_PVP_CLIENT"]
    env = dict(os.environ, HEXA_HOST_STATE=str(tmp_path), PYTHONIOENCODING="utf-8",
               HEXUDON_CLIENT_LOG_DIR=str(tmp_path / "client_logs"))
    common = ["--server", url, "--game", "pvp_auto"]
    with open(tmp_path / "a.txt", "w", encoding="utf-8") as fa, open(tmp_path / "b.txt", "w", encoding="utf-8") as fb:
        a = subprocess.Popen([sys.executable, "-I", client, str(ROOT / "hexa4u" / "host_solver.py"), "--time", "auto",
                              *common, "--team", "hexa"], stdout=fa, stderr=subprocess.STDOUT, env=env, cwd=tmp_path)
        b = subprocess.Popen([sys.executable, "-I", client, "-s", "custom", *common, "--team", "sample"],
                             stdout=fb, stderr=subprocess.STDOUT, env=env, cwd=tmp_path)
        try:
            a.wait(timeout=300)
            b.wait(timeout=60)
        finally:
            for p in (a, b):
                if p.poll() is None:
                    p.kill()
            srv.shutdown()
    out_a = (tmp_path / "a.txt").read_text(encoding="utf-8", errors="replace")
    assert host.status == "finished", out_a[-2000:]
    assert host.errors == [], host.errors
    assert "Solver đã chọn" in out_a, out_a[-2000:]
    assert out_a.count("HEXA4U day ") == host.game.days, out_a[-2000:]
    assert "Solver không trả về actions" not in out_a and "fallback" not in out_a, out_a[-2000:]


def test_hexa5de2_full_match_against_fake_host(tmp_path):
    """HEXA5de2 (`HEXA5_DAY=m2`): HEXA5 chooses the types, M2 plans every day. Each day M2 gets the match history the
    host scored so far and the teams in the match, answers before the client's kill time, and its plan is valid."""
    from hexa5 import m2day
    solver.ensure_built("hexa5")
    m2day.ensure_built()
    cfg = synthetic_config()
    host = FakeHost(cfg, ["hexa", "idle"], game_id="pvp_de2", config_players=59)
    conf = {"status": 200, "data": host.config()}
    cmd = [sys.executable, str(ROOT / "hexa5" / "host_solver.py"), "--threads", "2"]
    env = dict(os.environ, HEXA_HOST_STATE=str(tmp_path), HEXA5_DAY="m2")

    def call(payload: dict, *args: str) -> tuple[dict, float, str]:
        t0 = time.time()
        p = subprocess.run(cmd + list(args), input=json.dumps(payload), capture_output=True, text=True, timeout=60,
                           env=env)
        assert p.returncode == 0, p.stderr
        lines = [l for l in p.stdout.splitlines() if l.strip()]
        assert lines, p.stderr
        return json.loads(lines[-1]), time.time() - t0, p.stderr

    out, _, err = call({"game_id": "pvp_de2", "responses": {"config": conf, "day": {"status": 200, "data": {}}},
                        "x_history": []}, "--time", "3")
    assert "HEXA5 types" in err, err
    assert host.agent_types({"team_id": "hexa", "types": out["types"]})[0] == 200
    assert host.agent_types({"team_id": "idle", "types": [0, 0, 1, 0]})[0] == 200
    history = []
    while host.status != "finished":
        sc = host.score["hexa"]
        expect = {"match_brands": sorted(sc["brands"]), "daily_sum": sc["daily"], "servings": sc["servings"]}
        day_data = dict(host.day_info("hexa"), deadline_epoch=time.time() + 3.0)
        out, wall, err = call({"game_id": "pvp_de2", "responses": {"config": conf, "day": {"status": 200,
                               "data": day_data}}, "x_history": history}, "--time", "15")
        assert wall < 3.0, wall
        assert f"HEXA5de2 day {host.day}: brands" in err, err
        m2 = json.loads(next(tmp_path.glob("pvp_de2-*.m2")).joinpath("in.json").read_text(encoding="utf-8"))
        assert m2["history"] == expect and m2["config"]["players"] == 2
        history.append({"day": day_data["day"], "actions": out["actions"], "day_data": day_data})
        assert host.actions({"team_id": "hexa", "day": host.day, "actions": out["actions"]})[0] == 200
        steps = host.game.day_steps[host.day]
        assert host.actions({"team_id": "idle", "day": host.day, "actions": [[-steps]] * 4})[0] == 200
    assert host.errors == []
    assert host.result()["detail"]["hexa"]["cumulative_daily_types"] > 0
    state = json.loads(next(tmp_path.glob("pvp_de2-*.json")).read_text(encoding="utf-8"))
    assert sorted(state["days"]) == [str(d) for d in range(host.game.days)] and state["teams"] == 2
    assert (next(tmp_path.glob("pvp_de2-*.m2")) / "alpha_plan.txt").exists()   # M2's own warm plan between days


def test_hexa5duo_full_match_against_fake_host(tmp_path):
    """HEXA5duo (`HEXA5_DAY=duo`): HEXA5 chooses the types; every day HEXA4U and M2 plan the day, the two-day judge
    keeps one valid plan before the client's kill time, and M2's road file follows the submitted plan."""
    from hexa.host_solver import statuses_of
    from hexa5 import duo
    solver.ensure_built("hexa5")
    duo.ensure_built()
    cfg = synthetic_config()
    game = Game.from_config(cfg)
    host = FakeHost(cfg, ["hexa", "idle"], game_id="pvp_duo", config_players=59)
    conf = {"status": 200, "data": host.config()}
    cmd = [sys.executable, str(ROOT / "hexa5" / "host_solver.py"), "--threads", "2"]
    env = dict(os.environ, HEXA_HOST_STATE=str(tmp_path), HEXA5_DAY="duo")

    def call(payload: dict, *args: str) -> tuple[dict, float, str]:
        t0 = time.time()
        p = subprocess.run(cmd + list(args), input=json.dumps(payload), capture_output=True, text=True, timeout=60,
                           env=env)
        assert p.returncode == 0, p.stderr
        lines = [l for l in p.stdout.splitlines() if l.strip()]
        assert lines, p.stderr
        return json.loads(lines[-1]), time.time() - t0, p.stderr

    out, _, err = call({"game_id": "pvp_duo", "responses": {"config": conf, "day": {"status": 200, "data": {}}},
                        "x_history": []}, "--time", "3")
    assert "HEXA5 types" in err, err
    assert host.agent_types({"team_id": "hexa", "types": out["types"]})[0] == 200
    assert host.agent_types({"team_id": "idle", "types": [0, 0, 1, 0]})[0] == 200
    history = []
    while host.status != "finished":
        day = host.day
        day_data = dict(host.day_info("hexa"), deadline_epoch=time.time() + 4.0)
        out, wall, err = call({"game_id": "pvp_duo", "responses": {"config": conf, "day": {"status": 200,
                               "data": day_data}}, "x_history": history}, "--time", "15")
        assert wall < 4.0, wall
        info = json.loads(err.split(f"HEXA5duo day {day}: ", 1)[1].split(" players ", 1)[0])
        assert info["pick"] in ("A", "B") and "A" in info and "B" in info, info
        mdir = next(tmp_path.glob("pvp_duo-*.m2"))
        road = (mdir / "alpha_road.txt").read_text(encoding="utf-8").split("\n")
        assert road[0].split()[:2] == ["day", str(day)]
        ticks = duo.m2_road_count(game, [a["pos"] for a in day_data["agents"]], out["actions"],
                                  statuses_of(day_data), game.day_steps[day])
        rows = [tuple(map(int, l.split())) for l in road[1:] if l.strip()]
        assert {c: t for c, t, _ in rows if t} == {c: v for c, v in enumerate(ticks) if v}
        if info["pick"] == "A":
            assert not (mdir / "alpha_plan.txt").exists()   # M2's warm plan came from B's end state
        history.append({"day": day_data["day"], "actions": out["actions"], "day_data": day_data})
        assert host.actions({"team_id": "hexa", "day": day, "actions": out["actions"]})[0] == 200
        steps = host.game.day_steps[day]
        assert host.actions({"team_id": "idle", "day": day, "actions": [[-steps]] * 4})[0] == 200
    assert host.errors == []
    assert host.result()["detail"]["hexa"]["cumulative_daily_types"] > 0
    state = json.loads(next(tmp_path.glob("pvp_duo-*.json")).read_text(encoding="utf-8"))
    assert sorted(state["duo"]) == [str(d) for d in range(host.game.days)] and state["teams"] == 2
