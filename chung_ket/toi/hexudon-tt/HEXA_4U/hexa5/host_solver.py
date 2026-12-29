"""HEXA5 as an external solver for the IUHEXUDON host client (see hexa/host_solver.py).

`HEXA5_DAY=m2` (HEXA5de2): HEXA5's agent types, every day planned by M2 (hexa5/m2day.py).
`HEXA5_DAY=duo` (HEXA5duo): HEXA5's agent types, every day HEXA4U and M2 in turn, a two-day judge keeps one
plan (hexa5/duo.py).

State and logs: .local/hexa5/host/ (not committed).
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hexa.host_solver import main  # noqa: E402

if __name__ == "__main__":
    if os.environ.get("HEXA5_DAY", "").lower() == "m2":
        from hexa5 import m2day
        m2day.ensure_built()
        sys.exit(main(default_engine="hexa5", day_planner=m2day.plan_day))
    if os.environ.get("HEXA5_DAY", "").lower() == "duo":
        from hexa5 import duo
        duo.ensure_built()
        sys.exit(main(default_engine="hexa5", day_planner=duo.plan_day))
    sys.exit(main(default_engine="hexa5"))
