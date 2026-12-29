import json
import shutil
import subprocess
from pathlib import Path

import pytest
from tools.fullgame import simulate_game

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("g++") is None, reason="g++ is not installed")


def test_synthetic_solver_plan_matches_reference(tmp_path):
    src = ROOT / "src/hexudon_solver/alns/hexplan.cpp"
    binary = tmp_path / "hexplan.exe"
    subprocess.run(["g++", "-O2", "-std=c++17", "-pthread", "-static-libgcc", "-static-libstdc++", str(src), "-o", str(binary)], check=True)
    q = {"daySteps": [20, 18, 16, 14], "map": {"height": 12, "width": 12, "cells": [[0]*12 for _ in range(12)]},
         "spots": [{"pos": p, "brand": b, "stocks": 2} for p,b in zip([13,25,37,49,61,73,85,97],[0,1,2,3,0,1,2,3])],
         "fuelLimits": 100, "busyThreshold": 5, "jammedThreshold": 9,
         "teams": [{"team_id":"synthetic", "agents":[0,1,2,3]}]}
    inp=tmp_path/"game.txt"
    with inp.open("w") as f:
        f.write("12 12 8 100 5 9 4 4\n"+" ".join(["0"]*144)+"\n")
        for s in q["spots"]: f.write(f"{s['pos']} {s['brand']} {s['stocks']}\n")
        f.write("20 18 16 14\n0 1 2 3\n")
    out=tmp_path/"plan.json"
    subprocess.run([str(binary),"--input",str(inp),"--out",str(out),"--time","3","--threads","2","--seed","12"],check=True)
    plan=json.loads(out.read_text())
    actual=simulate_game(q,plan["types"],plan["plan"])["totals"]
    assert actual == plan["score"]
