"""Per-day coverage diagnosis on saved offline runs.

Usage: .venv/bin/python experiments/goal5/cover_diag.py <run-dir> [<run-dir> ...]

For each day of a run, rebuild the day-start state and compare:
  incumbent   distinct types the saved plan collected
  time bound  most brands a fleet can cover on time alone (fuel and tanker relaxed); exact when flagged
  realised    types after the cover step re-plans the tanker and the fleet is replayed in the simulator
This separates days lost to the handoff (no cover exists from the day-start state) from days lost to the
in-day search or to fuel.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from hexudon.solvers.hybrid import HybridPlan  # noqa: E402
from hexudon.core.models import Agent, Board, road_statuses  # noqa: E402
from hexudon.cover.route_master import observed_rendezvous  # noqa: E402
from hexudon.core.simulator import simulate_day  # noqa: E402
from hexudon.cover.team_cover import refine, solve  # noqa: E402
from hexudon.cover.terminal_access import AccessDecoder  # noqa: E402


def main(run_dirs):
    rows = []
    for run_dir in map(Path, run_dirs):
        data = json.loads((run_dir / 'result.json').read_text())
        board = Board.from_json(data['config'])
        total = len({spot.brand for spot in board.spots.values()})
        collected = set()
        for row in data['rows']:
            day = row['day']
            folder = run_dir / row['directory']
            observation = json.loads((folder / 'observation.json').read_text())
            agents = [Agent.from_json(a) for a in observation['agents']]
            roads, steps = road_statuses(observation), board.day_steps[day]
            actions = json.loads((folder / 'plan.json').read_text())['actions']
            result = simulate_day(board, agents, roads, actions, steps, capture=True)
            incumbent = HybridPlan(actions, result, observed_rendezvous(result, agents))
            result.frames.clear()
            decoder = AccessDecoder(board, agents, roads, steps, collected, 0.25, refuel_points=6)
            if len(incumbent.result.brands) == total:
                collected |= set(row['result']['daily_brands'])
                continue
            started = time.perf_counter()
            fleets, bound = solve(board, decoder.router, agents, list(decoder.patrols), list(decoder.tankers),
                                  steps, states=3_000_000, nodes=2_000_000, solutions=4, max_drop=8,
                                  levels=1, timeout=120)
            entry = {'run': run_dir.parent.name[:8], 'day': day, 'steps': steps,
                     'incumbent': len(incumbent.result.brands),
                     'time_bound': total - bound['missing'] if bound.get('missing') is not None else None,
                     'no_refuel': (total - bound['missing_without_refuel']
                                   if bound.get('missing_without_refuel') is not None else None),
                     'one_refuel': total - min((f['missing'] for f in fleets if f['refuels'] == 1), default=total),
                     'enumeration_complete': all(p['complete'] for p in bound.get('patrols', [])),
                     'seconds': round(time.perf_counter() - started, 2),
                     'fuel': [agents[i].fuel for i in decoder.patrols],
                     'missing': sorted(set(range(total)) - set(row['result']['daily_brands']))}
            rows.append(entry)
            print(json.dumps(entry), flush=True)
            collected |= set(row['result']['daily_brands'])
    return rows


if __name__ == '__main__':
    main(sys.argv[1:])
