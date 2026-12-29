"""Synthetic-only integration checks for the independent room coverage solver."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from hexudon_cli.core.day import Board, DayState, Spot, simulate_day


ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "room/solver/cover.py"
SOURCE = ROOT / "room/solver/cover/cover.cpp"


@pytest.fixture(scope="session")
def cover_exe(tmp_path_factory):
    cxx = shutil.which("g++")
    if cxx is None:
        pytest.skip("g++ is not available")
    output = tmp_path_factory.mktemp("cover-build") / "cover.exe"
    result = subprocess.run(
        [cxx, "-O2", "-std=c++17", "-static", "-pthread", str(SOURCE), "-o", str(output)],
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    return output


def question(*, fuel=100, steps=(40, 40, 40), roads=False, duplicate=False):
    cells = [[1 if roads else 0 for _ in range(10)] for _ in range(10)]
    return {
        "map": {"height": 10, "width": 10, "cells": cells},
        "spots": [{"pos": p, "brand": (i % 2 if duplicate else i), "stocks": 3}
                  for i, p in enumerate((44, 45, 54, 55, 46, 56))],
        "agents": [{"pos": p} for p in (44, 55, 45)],
        "fuelLimits": fuel, "daySteps": list(steps),
        "busyThreshold": 1, "jammedThreshold": 3,
        "teams": 1,
    }


def board_for(q):
    return Board(
        q["map"]["height"], q["map"]["width"],
        tuple(cell for row in q["map"]["cells"] for cell in row),
        tuple(Spot(s["brand"], s["pos"], s["stocks"]) for s in q["spots"]),
        q["fuelLimits"], tuple(q["daySteps"]),
    )


def snapshot(q, state, gid="synthetic-cover"):
    statuses = {"smooth": 0, "congested": 1, "jammed": 2}
    return {
        "game_id": gid,
        "responses": {"config": {"data": q}, "day": {"data": {
            "day": state.day,
            "agents": [{"kind": kind, "pos": pos, "fuel": fuel}
                       for kind, pos, fuel in zip(state.types, state.positions, state.fuels)],
            "traffics": [{"pos": pos, "status": statuses[status]}
                         for pos, status in state.road_state.items()],
        }}},
    }


def run_day(exe, q, state, memory, *, gid="synthetic-cover", extra=()):
    result = subprocess.run(
        [sys.executable, str(WRAPPER), "day", "--seconds", "1", "--threads", "2",
         "--exe", str(exe), "--memory", str(memory), *extra],
        input=json.dumps(snapshot(q, state, gid)), capture_output=True, text=True, timeout=12,
    )
    assert result.returncode == 0, result.stderr
    lines = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
    assert lines, result.stderr
    board = board_for(q)
    replays = []
    for line in lines:
        assert set(line) == {"game_id", "day", "actions"}
        assert line["game_id"] == gid and line["day"] == state.day
        replays.append(simulate_day(board, state, line["actions"]))
    return replays[-1], lines, result.stderr


def chain(exe, q, memory, *, types=(0, 0, 1), initial_fuels=None, gid="synthetic-cover"):
    board = board_for(q)
    positions = tuple(agent["pos"] for agent in q["agents"])
    fuels = tuple(initial_fuels or [q["fuelLimits"]] * len(types))
    stays = []
    results = []
    traffic_seen = []
    collected = set()
    memory.mkdir(parents=True, exist_ok=True)
    journal = {"version": 1, "game_id": gid, "days": {}}
    digest = hashlib.sha256(gid.encode()).hexdigest()[:16]
    for day, limit in enumerate(q["daySteps"]):
        road_state = {}
        for pos, terrain in enumerate(board.cells):
            if terrain == 1:
                total = sum(stay.get(pos, 0) for stay in stays[-2:])
                road_state[pos] = ("jammed" if total >= q["jammedThreshold"] else
                                   "congested" if total >= q["busyThreshold"] else "smooth")
        state = DayState(day, limit, positions, fuels, tuple(types), road_state)
        result, _, _ = run_day(exe, q, state, memory, gid=gid)
        results.append(result)
        traffic_seen.append(road_state)
        positions, fuels = tuple(result["positions"]), tuple(result["fuels"])
        stays.append(result["road_stay"])
        collected.update(result["brands"])
        journal["days"][str(day)] = {"brands": result["brands"]}
        (memory / f"game-{digest}.json").write_text(json.dumps(journal), encoding="utf-8")
    return results, traffic_seen


def test_easy_three_days_all_brands(cover_exe, tmp_path):
    q = question()
    results, _ = chain(cover_exe, q, tmp_path)
    assert [len(result["brands"]) for result in results] == [6, 6, 6]


def test_tight_fuel_refuels(cover_exe, tmp_path):
    q = question(fuel=3)
    results, _ = chain(cover_exe, q, tmp_path, initial_fuels=(1, 1, 3))
    assert sum(result["refuel_events"] for result in results) > 0
    assert len(set().union(*(set(result["brands"]) for result in results))) >= 4


def test_duplicated_brands(cover_exe, tmp_path):
    q = question(duplicate=True, steps=(24,))
    results, _ = chain(cover_exe, q, tmp_path)
    assert results[0]["brands"] == [0, 1]


def test_zero_refuelers(cover_exe, tmp_path):
    q = question(fuel=10000, steps=(30,))
    selected = subprocess.run([sys.executable, str(WRAPPER), "types"],
                              input=json.dumps({"game_id": "s", "responses": {"config": {"data": q}}}),
                              capture_output=True, text=True, timeout=5)
    assert selected.returncode == 0, selected.stderr
    assert json.loads(selected.stdout)["types"] == [0, 0, 0]
    results, _ = chain(cover_exe, q, tmp_path, types=(0, 0, 0))
    assert len(results[0]["brands"]) == 6


def test_empty_stock_ignored(cover_exe, tmp_path):
    q = question(steps=(30,))
    q["spots"].append({"pos": 0, "brand": 999, "stocks": 0})
    results, _ = chain(cover_exe, q, tmp_path)
    assert results[0]["brands"] == list(range(6))
    assert results[0]["stock_left"][0] == 0


def test_roads_recomputed_after_day_zero(cover_exe, tmp_path):
    q = question(roads=True, steps=(30, 30, 30))
    results, traffic = chain(cover_exe, q, tmp_path)
    assert any(status != "smooth" for day in traffic[1:] for status in day.values())
    assert any(status == "jammed" for day in traffic[1:] for status in day.values())
    assert all(result["brands"] for result in results)


@pytest.mark.parametrize("warm", ["not a warm plan\n", "COVER_WARM1 200 1 2\n"])
def test_wrong_warm_and_game_journal_ignored(cover_exe, tmp_path, warm):
    q = question(steps=(24,))
    gid = "synthetic-warm-isolation"
    digest = hashlib.sha256(gid.encode()).hexdigest()[:16]
    (tmp_path / f"cover-{digest}.txt").write_text(warm, encoding="utf-8")
    (tmp_path / f"game-{digest}.json").write_text(json.dumps({
        "version": 1, "game_id": "a-different-game", "days": {"0": {"brands": list(range(6))}},
    }), encoding="utf-8")
    state = DayState(0, 24, (44, 55, 45), (100, 100, 100), (0, 0, 1), {})
    result, _, _ = run_day(cover_exe, q, state, tmp_path, gid=gid)
    assert len(result["brands"]) == 6


def test_complete_warm_from_wrong_day_ignored(cover_exe, tmp_path):
    q = question(steps=(24, 24))
    gid = "synthetic-valid-warm-wrong-day"
    digest = hashlib.sha256(gid.encode()).hexdigest()[:16]
    first = DayState(0, 24, (44, 55, 45), (100, 100, 100), (0, 0, 1), {})
    result, _, _ = run_day(cover_exe, q, first, tmp_path, gid=gid)
    warm = tmp_path / f"cover-{digest}.txt"
    data = warm.read_text(encoding="utf-8").splitlines()
    # Preserve a complete solver-written plan and map signature; change only
    # the header's source day so rejection exercises the day check.
    header = data[0].split()
    header[1] = "200"
    data[0] = " ".join(header)
    warm.write_text("\n".join(data) + "\n", encoding="utf-8")
    second = DayState(1, 24, tuple(result["positions"]), tuple(result["fuels"]), (0, 0, 1), {})
    result, _, _ = run_day(cover_exe, q, second, tmp_path, gid=gid)
    assert len(result["brands"]) == 6


@pytest.mark.parametrize("positions,fuel,steps,expected", [
    ([0], 1, [20], [0]),
    ([0, 1], 39, [20], [1, 0]),
    ([0, 1], 40, [20], [0, 0]),
    ([0, 1, 2], 10, [20, 20], [0, 1, 0]),
    ([0, 10, 11], 10, [20], [1, 0, 0]),
])
def test_types_rule(positions, fuel, steps, expected):
    q = question(fuel=fuel, steps=steps)
    q["agents"] = [{"pos": p} for p in positions]
    result = subprocess.run([sys.executable, str(WRAPPER), "types"],
                            input=json.dumps({"game_id": "types-only", "responses": {"config": {"data": q}}}),
                            capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"game_id": "types-only", "types": expected}


def test_missing_executable_reports_error(tmp_path):
    q = question(steps=(10,))
    state = DayState(0, 10, (44, 55, 45), (100, 100, 100), (0, 0, 1), {})
    result = subprocess.run(
        [sys.executable, str(WRAPPER), "day", "--exe", str(tmp_path / "missing.exe"),
         "--memory", str(tmp_path / "memory")],
        input=json.dumps(snapshot(q, state)), capture_output=True, text=True, timeout=5,
    )
    assert result.returncode == 1
    assert result.stderr and not result.stdout


def test_hardmaps_synthetic_transform(tmp_path):
    q = question(steps=(21, 40, 75))
    original, output = tmp_path / "in.json", tmp_path / "out.json"
    original.write_text(json.dumps(q), encoding="utf-8")
    cmd = [sys.executable, str(ROOT / "tools/hardmaps.py"), "--in", str(original),
           "--out", str(output), "--steps-scale", "0.5", "--fuel", "7", "--brands", "2", "--seed", "9"]
    subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=5)
    changed = json.loads(output.read_text(encoding="utf-8"))
    assert changed["daySteps"] == [10, 20, 38]
    assert changed["fuelLimits"] == 7
    assert len({spot["brand"] for spot in changed["spots"]}) == 2
    assert changed["map"] == q["map"] and changed["agents"] == q["agents"]
    first = output.read_bytes()
    subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=5)
    assert output.read_bytes() == first


def load_wrapper():
    spec = importlib.util.spec_from_file_location("cover_adapter_under_test", WRAPPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("value,expected", [
    ("12", 12), ("1", 1), (" 7 ", 7), (None, 3), ("", 3), ("0", 3),
    ("-2", 3), ("1.5", 3), ("invalid", 3), ("true", 3),
])
def test_thread_environment_overrides_argument_only_when_positive(monkeypatch, value, expected):
    module = load_wrapper()
    if value is None:
        monkeypatch.delenv("HEX_COVER_THREADS", raising=False)
    else:
        monkeypatch.setenv("HEX_COVER_THREADS", value)
    assert module.parse_args(["day", "--threads", "3"]).threads == expected


def test_thread_environment_overrides_default(monkeypatch):
    module = load_wrapper()
    monkeypatch.setattr(module.os, "cpu_count", lambda: 16)
    monkeypatch.setenv("HEX_COVER_THREADS", "12")
    assert module.parse_args(["day"]).threads == 12
    monkeypatch.setenv("HEX_COVER_THREADS", "0")
    assert module.parse_args(["day"]).threads == 8


def test_history_uses_only_past_days(tmp_path):
    module = load_wrapper()
    gid = "synthetic-past-only"
    digest = hashlib.sha256(gid.encode()).hexdigest()[:16]
    path = tmp_path / f"game-{digest}.json"
    path.write_text(json.dumps({"version": 1, "game_id": gid, "days": {
        "0": {"brands": [10, 11]}, "1": {"brands": [11, 12]},
        "2": {"brands": [99]}, "3": {"brands": [100]},
    }}), encoding="utf-8")
    assert module.collected_before(tmp_path, gid, 2) == [10, 11, 12]
    path.write_text(json.dumps({"version": 1, "game_id": "different-game", "days": {
        "0": {"brands": [10, 11]},
    }}), encoding="utf-8")
    assert module.collected_before(tmp_path, gid, 2) == []
    path.write_text("{bad-json", encoding="utf-8")
    assert module.collected_before(tmp_path, gid, 2) == []


def test_rejected_history_is_missing_but_legacy_history_is_used(tmp_path):
    module = load_wrapper()
    gid = "synthetic-rejected-history"
    digest = hashlib.sha256(gid.encode()).hexdigest()[:16]
    (tmp_path / f"game-{digest}.json").write_text(json.dumps({
        "version": 1, "game_id": gid, "days": {
            "0": {"brands": [1]}, "1": {"brands": "ignored", "sent": "rejected"},
            "2": {"brands": [3], "sent": "unknown"},
        },
    }), encoding="utf-8")
    assert module.collected_before(tmp_path, gid, 3) == [1, 3]


def test_memory_environment_resolves_against_room_and_override_against_cwd(monkeypatch, tmp_path):
    module = load_wrapper()
    room = tmp_path / "room"
    monkeypatch.setattr(module, "SOLVER_DIR", room / "solver")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HEX_ROOM_MEMORY", "shared-history")
    assert module.memory_directory() == (room / "shared-history").resolve()
    assert module.memory_directory("override") == (tmp_path / "override").resolve()
    assert module.memory_directory(str(tmp_path / "absolute")) == (tmp_path / "absolute").resolve()
    monkeypatch.delenv("HEX_ROOM_MEMORY")
    assert module.memory_directory() == module.DEFAULT_MEMORY.resolve()


@pytest.mark.parametrize("platform", ["nt", "posix"])
def test_cover_subprocess_runs_at_lower_priority(monkeypatch, tmp_path, platform):
    module = load_wrapper()
    executable = tmp_path / "synthetic.exe"
    executable.touch()
    captured = {}

    def start(*args, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(stdin=io.StringIO(), stdout=io.StringIO(),
                               wait=lambda: 0, poll=lambda: 0)

    nice_calls = []
    monkeypatch.setattr(module, "os", SimpleNamespace(name=platform, nice=nice_calls.append))
    monkeypatch.setattr(module, "subprocess", SimpleNamespace(
        Popen=start, PIPE=subprocess.PIPE, BELOW_NORMAL_PRIORITY_CLASS=0x4000))
    monkeypatch.setattr(module, "text_input", lambda state, args: ("synthetic\n", "synthetic", 0))
    assert module.run_day({}, SimpleNamespace(exe=executable)) == 0
    if platform == "nt":
        assert captured["creationflags"] == 0x4000
        assert "preexec_fn" not in captured
    else:
        assert "creationflags" not in captured
        captured["preexec_fn"]()
        assert nice_calls == [5]

        def denied(_):
            raise OSError("synthetic permission failure")

        module.os.nice = denied
        captured["preexec_fn"]()  # Priority failure must not prevent the solver starting.


def test_mixed_terrain_and_agent_type_alias(cover_exe, tmp_path):
    q = question(fuel=18, steps=(32,))
    q["map"]["cells"][4][6] = 2
    q["map"]["cells"][5][4] = 1
    q["map"]["cells"][3][5] = 3
    state = DayState(0, 32, (44, 55, 45), (18, 18, 18), (0, 0, 1), {54: "jammed"})
    # roads omitted from traffics intentionally default to smooth in the adapter.
    data = snapshot(q, state)
    for agent in data["responses"]["day"]["data"]["agents"]:
        agent["type"] = agent.pop("kind")
    data["responses"]["day"]["data"]["traffics"] = []
    memory = tmp_path / "bộ nhớ có khoảng trắng"
    result = subprocess.run(
        [sys.executable, str(WRAPPER), "day", "--seconds", "1", "--threads", "2",
         "--exe", str(cover_exe), "--memory", str(memory)],
        input=json.dumps(data), capture_output=True, text=True, timeout=12,
    )
    assert result.returncode == 0, result.stderr
    assert list(memory.glob("cover-*.txt"))
    assert not list(memory.glob("*.tmp"))
    smooth = DayState(0, 32, state.positions, state.fuels, state.types, {54: "smooth"})
    plans = [json.loads(line) for line in result.stdout.splitlines()]
    assert plans
    for plan in plans:
        simulate_day(board_for(q), smooth, plan["actions"])


def benchmark_question():
    """Public synthetic workload: 32x32, 32 brands/spots, L=3."""
    width = 32
    positions = [row * width + col for row in (3, 11, 19, 27) for col in (2, 6, 10, 14, 18, 22, 26, 30)]
    return {
        "map": {"height": width, "width": width,
                "cells": [[1 if c % 7 == 0 else (2 if (r + c) % 13 == 0 else 0)
                           for c in range(width)] for r in range(width)]},
        "spots": [{"pos": pos, "brand": i, "stocks": 5} for i, pos in enumerate(positions)],
        "agents": [{"pos": pos} for pos in (99, 121, 771, 793, 495, 496)],
        "fuelLimits": 80, "daySteps": [96, 96, 96],
        "busyThreshold": 8, "jammedThreshold": 16, "teams": 1,
    }


def test_raw_metadata_and_32x32_benchmark(cover_exe, tmp_path):
    q = benchmark_question()
    board = board_for(q)
    roads = {pos: "smooth" for pos, cell in enumerate(board.cells) if cell == 1}
    state = DayState(0, 96, tuple(a["pos"] for a in q["agents"]), (80,) * 6, (0,) * 5 + (1,), roads)
    args = SimpleNamespace(memory=str(tmp_path), seconds=1, threads=2, horizon=3, seed=1, look_floor=1)
    payload, _, _ = load_wrapper().text_input(snapshot(q, state), args)
    result = subprocess.run([str(cover_exe)], input=payload, capture_output=True, text=True, timeout=12)
    assert result.returncode == 0, result.stderr
    lines = [json.loads(line) for line in result.stdout.splitlines()]
    assert lines and lines[-1]["final"] is True
    assert lines[0]["t"] < 0.5
    assert lines[-1]["t"] < 2
    keys = [(line["new"], line["brands"], line["score"]) for line in lines]
    assert keys == sorted(keys)
    for line in lines:
        replay = simulate_day(board, state, line["actions"])
        assert line["brands"] == len(replay["brands"])
        assert line["new"] == line["brands"]
        assert len(line["horizon"]) == 3 and line["horizon"][0] == line["brands"]
    print("synthetic 32x32/32 spots, threads=2, L=3:", result.stderr.strip(),
          f"first={lines[0]['t']:.4f}s final={lines[-1]['t']:.4f}s")


def test_cpp_output_incumbent_is_coverage_first_and_warm_is_score_first(tmp_path):
    cxx = shutil.which("g++")
    if cxx is None:
        pytest.skip("g++ is not available")
    source = tmp_path / "incumbent.cpp"
    executable = tmp_path / "incumbent.exe"
    source.write_text(
        '#define main cover_program_main\n'
        f'#include "{SOURCE.as_posix()}"\n'
        '#undef main\n#include <cassert>\n'
        r'''
int main(int argc,char **argv) {
    Solver s;s.H=1;s.W=3;s.N=3;s.F=10;s.D=1;s.d=0;s.L=1;s.P=1;s.A=1;
    s.blocks=1;s.collected={1};s.terrain={0,0,0};s.steps={6};
    s.spots={{0,0,1},{1,1,1},{2,2,1}};s.warm=argv[1];
    auto plan=[&](uint64_t brands,double score,int target){
        Solution sol;sol.days={s.blank()};sol.days[0].route[0]={target};
        sol.cache.resize(1);sol.cache[0].brands={brands};sol.score=score;return sol;
    };
    s.best=plan(1,1000,0);s.considerOutput(s.best);
    s.considerOutput(plan(3,100,1));assert(s.output.score==100);
    s.considerOutput(plan(6,10,2));assert(s.output.score==10); // More new brands wins.
    s.considerOutput(plan(3,10000,1));assert(s.output.score==10); // Horizon score loses.
    s.considerOutput(plan(7,1,2));assert(s.output.score==1); // Total day brands breaks tie.
    s.considerOutput(plan(7,2,2));assert(s.output.score==2); // Score is the last key.
    s.considerOutput(plan(7,1,1));assert(s.output.score==2);
    vector<thread> pool;
    for(int i=0;i<8;i++)pool.emplace_back([&,i]{
        for(int j=0;j<1000;j++)s.considerOutput(plan(i%2?7:3,i+3,i%3));
    });
    for(auto &t:pool)t.join();assert(s.output.score==10);assert(s.output.cache[0].brands[0]==7);
    assert(s.best.score==1000);s.saveWarm(s.best);
}
''', encoding="utf-8")
    compiled = subprocess.run([cxx, "-O2", "-std=c++17", "-static", "-pthread",
                               str(source), "-o", str(executable)],
                              capture_output=True, text=True, timeout=120)
    assert compiled.returncode == 0, compiled.stderr
    warm = tmp_path / "synthetic-warm.txt"
    result = subprocess.run([str(executable), str(warm)], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert warm.read_text(encoding="utf-8").splitlines()[1] == "0 1 0"
