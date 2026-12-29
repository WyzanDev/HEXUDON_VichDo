import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from tools.fullgame import simulate_game

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("g++") is None, reason="g++ is not installed")


def test_rendezvous_plan_matches_reference(tmp_path):
    src = ROOT / "src/hexudon_solver/alns/hexplan.cpp"
    binary = tmp_path / "hexplan.exe"
    subprocess.run(
        ["g++", "-O2", "-std=c++17", "-pthread", "-static-libgcc", "-static-libstdc++",
         str(src), "-o", str(binary)],
        check=True,
    )
    cells = [[0] * 12 for _ in range(12)]
    cells[6] = [1] * 12
    q = {
        "daySteps": [40, 40, 36, 30],
        "map": {"height": 12, "width": 12, "cells": cells},
        "spots": [
            {"pos": p, "brand": b, "stocks": 2}
            for p, b in zip([13, 25, 37, 49, 61, 73, 85, 97], [0, 1, 2, 3, 0, 1, 2, 3])
        ],
        "fuelLimits": 6,
        "busyThreshold": 5,
        "jammedThreshold": 9,
        "teams": [{"team_id": "synthetic", "agents": [0, 1, 2, 3]}],
    }
    inp = tmp_path / "fuel.txt"
    with inp.open("w") as f:
        f.write("12 12 8 6 5 9 4 4\n")
        f.write(" ".join(str(c) for row in cells for c in row) + "\n")
        for spot in q["spots"]:
            f.write(f"{spot['pos']} {spot['brand']} {spot['stocks']}\n")
        f.write("40 40 36 30\n0 1 2 3\n")
    out = tmp_path / "plan.json"
    env = {k: v for k, v in os.environ.items() if not k.startswith("HEX_")}
    env.update(HEX_CHASE="1", HEX_TEAM="1", HEX_TDP="2", HEX_RDV="1")
    result = subprocess.run(
        [str(binary), "--input", str(inp), "--out", str(out), "--time", "3",
         "--threads", "2", "--seed", "12", "--verbose"],
        check=True, capture_output=True, text=True, env=env,
    )
    plan = json.loads(out.read_text())
    assert simulate_game(q, plan["types"], plan["plan"])["totals"] == plan["score"]
    rdv = re.search(r"rdv days=(\d+) meets=(\d+)", result.stderr)
    assert rdv is not None, result.stderr
    assert int(rdv.group(1)) > 0, result.stderr
    assert int(rdv.group(2)) > 0, result.stderr
