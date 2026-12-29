"""Offline tools run only synthetic questions and solver subprocesses."""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import room_bench, room_e2e


def question(days=(4, 4, 4), road=True):
    cells = [[0] * 8 for _ in range(8)]
    if road:
        cells[0][1] = 1
    return {"map": {"height": 8, "width": 8, "cells": cells},
            "spots": [{"pos": 2 if road else 1, "brand": 7, "stocks": 3}],
            "teams": [{"agents": [0, 8, 16]}], "daySteps": list(days),
            "fuelLimits": 12, "busyThreshold": 2, "jammedThreshold": 4}


def write_question(tmp_path, value):
    path = tmp_path / "synthetic.json"
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def test_e2e_replays_positions_fuel_and_two_days_traffic(tmp_path):
    path = write_question(tmp_path, question())
    solver = tmp_path / "fake.py"
    solver.write_text('''import json, sys
s=json.load(sys.stdin)
assert s['game_id'].startswith('e2e-synthetic-')
c=s['responses']['config']['data']
assert 'teams' not in c
assert s['responses']['board']['data']['is_practice'] is True
if sys.argv[1]=='types':
 print(json.dumps({'game_id':s['game_id'],'types':[0,0,0]}))
else:
 d=s['responses']['day']['data']; n=d['day']; a=d['agents'][0]
 assert d['traffics']==[{'pos':1,'status':n}]
 assert a['pos']==[0,1,2][n] and a['fuel']==[12,11,9][n]
 print(json.dumps({'game_id':s['game_id'],'day':n,'actions':[[2,-2] if n<2 else [-4],[-4],[-4]]}))
''', encoding="utf-8")
    result = room_e2e.run_game(path, 1.0, [sys.executable, str(solver), "day"], [],
                               ["python", "solver/fallback.py", "day"], "auto", 12)
    assert result["totals"] == {"distinct": 1, "daily_sum": 2, "servings": 2}
    assert result["chosen"] == {"main": 3, "cover": 0, "backup": 0}
    assert result["types"] == [0, 0, 0]
    assert [row["day"] for row in result["log"]] == [0, 1, 2]
    assert all("main" in row["stdout"] for row in result["log"])


def test_e2e_concurrent_cover_reports_replayed_candidate_scores(tmp_path):
    path = write_question(tmp_path, question(days=(4,), road=False))
    solver = tmp_path / "cover_fake.py"
    solver.write_text('''import json,sys
s=json.load(sys.stdin)
assert '--seed' in sys.argv and sys.argv[sys.argv.index('--seed')+1]=='9'
print(json.dumps({'game_id':s['game_id'],'day':0,'actions':[[2,-2],[-4],[-4]]}))
''', encoding="utf-8")
    result = room_e2e.run_game(path, 1.0, ["python", "solver/fallback.py", "day"],
                               [sys.executable, str(solver), "day"],
                               ["python", "solver/fallback.py", "day"], "[0,0,0]", 9)
    assert result["chosen"] == {"main": 0, "cover": 1, "backup": 0}
    assert result["totals"] == {"distinct": 1, "daily_sum": 1, "servings": 1}
    row = result["log"][0]
    assert row["main_brands"] == 0 and row["cover_brands"] == 1
    assert row["source"] == "cover" and row["file"] == "answer"


def test_benchmark_cli_runs_bounded_subprocess_jobs(tmp_path):
    value = question(days=(2,), road=False)
    value["spots"][0]["pos"] = 8
    path = write_question(tmp_path, value)
    second = tmp_path / "synthetic-two.json"
    second.write_text(json.dumps(value), encoding="utf-8")
    output = tmp_path / "bench"
    run = subprocess.run([sys.executable, str(ROOT / "tools/room_bench.py"),
                          "--questions", str(path), str(second), "--config", "fallback", "none", "none",
                          "--config", "main", '["python","solver/fallback.py","day"]', "none",
                          "--seeds", "2", "--parallel", "2", "--seconds", "1",
                          "--outdir", str(output)], cwd=ROOT, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    summary = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    assert len(summary["configs"]) == 2
    assert len(list(output.glob("config-*.json"))) == 8
    assert (output / "config-0-question-0-seed-1.json").is_file()
    assert (output / "config-0-question-0-seed-2.json").is_file()
    assert not (output / "config-0-question-0-seed-0.json").exists()
    assert summary["configs"][0]["totals"] == {
        "daily_sum": 2, "distinct": 2, "servings": 2, "cover_chosen_days": 0}
    assert "fallback | synthetic.json" in run.stdout
    assert '"cells"' not in run.stdout and '"cells"' not in run.stderr


def test_benchmark_counts_all_cover_days_and_sums_question_means():
    results = {(question, seed): {"totals": {"daily_sum": seed, "distinct": 1, "servings": seed + 2},
                                  "chosen": {"cover": 1}}
               for question in range(2) for seed in (1, 2)}
    summary = room_bench.summarize("duo", [Path("one.json"), Path("two.json")], results, 2)
    assert summary["totals"] == {"daily_sum": 3, "distinct": 2, "servings": 7, "cover_chosen_days": 4}


def test_day_zero_traffic_is_smooth_with_zero_thresholds(tmp_path, monkeypatch):
    value = question(days=(2,))
    value.update(busyThreshold=0, jammedThreshold=0)
    path = write_question(tmp_path, value)
    original = room_e2e.run_phase

    def check(cfg, state, directory, memory, seconds):
        assert state["responses"]["day"]["data"]["traffics"] == [{"pos": 1, "status": 0}]
        return original(cfg, state, directory, memory, seconds)

    monkeypatch.setattr(room_e2e, "run_phase", check)
    result = room_e2e.run_game(path, 1, [], [], ["python", "solver/fallback.py", "day"], "auto", 1)
    assert result["log"][0]["file"] == "backup"


def test_explicit_types_allow_multiple_refuelers(tmp_path):
    path = write_question(tmp_path, question(days=(2,), road=False))
    result = room_e2e.run_game(path, 1, [], [], ["python", "solver/fallback.py", "day"], "[1,1,0]", 1)
    assert result["types"] == [1, 1, 0]
    assert result["chosen"]["backup"] == 1


def test_adapter_phase_options_and_memory_are_isolated(tmp_path):
    command = ["python", "solver/tiepsuc.py", "day", "--tiers", "quick3", "--package", "custom"]
    assert room_e2e.types_command(command) == ["python", "solver/tiepsuc.py", "types", "--package", "custom"]
    isolated = room_e2e.isolated_command(command, tmp_path)
    assert isolated[-2:] == ["--memory", str(tmp_path)]
    assert room_e2e.isolated_command(isolated, tmp_path).count("--memory") == 1
    assert room_e2e.types_command(["python", "solver/cover.py", "day", "--look-floor", "2",
                                   "--exe=synthetic.exe", "--seconds", "1"]) == [
                                       "python", "solver/cover.py", "types"]
