"""Time the planner's stages on saved day-start states (not a quality benchmark).

Usage: .venv/bin/python experiments/goal5/stage_times.py <run-dir> <day> [<day> ...] [key=value ...]
Search overrides such as final_restarts=0 are applied on top of the run's planner settings.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from hexudon.core.models import Agent, Board, road_statuses  # noqa: E402
from hexudon.solvers.planning import day_seed  # noqa: E402
from hexudon.solvers.research_v3 import plan_day  # noqa: E402


def main(argv):
    run = Path(argv[0])
    days = [int(a) for a in argv[1:] if '=' not in a]
    overrides = {k: json.loads(v) for k, v in (a.split('=', 1) for a in argv[1:] if '=' in a)}
    data = json.loads((run / 'result.json').read_text())
    board = Board.from_json(data['config'])
    search = {**data['planner']['search'], **overrides}
    history = []
    for row in data['rows']:
        day = row['day']
        observation = json.loads((run / row['directory'] / 'observation.json').read_text())
        if day in days:
            agents = [Agent.from_json(a) for a in observation['agents']]
            brands = {x for r in data['rows'][:day] for x in r['result']['daily_brands']}
            marks, started = [], time.perf_counter()
            plan = plan_day(board, agents, road_statuses(observation), board.day_steps[day],
                            collected_brands=brands, seed=day_seed(data['seed'], board, day),
                            refuel_threshold=data['planner'].get('refuel_threshold', .25), search=search,
                            day=day, traffic_history=list(history),
                            checkpoint=lambda p, stage: marks.append((stage, time.perf_counter() - started)))
            total = time.perf_counter() - started
            stages, previous = [], 0.0
            for stage, at in marks:
                stages.append(f'{stage}+{at - previous:.1f}')
                previous = at
            print(f'day {day} steps {board.day_steps[day]} total {total:.1f}s score '
                  f'{(len(plan.result.brands), plan.result.servings)} saved '
                  f'{(row["result"]["daily_types"], row["result"]["parts_today"])} | ' + ' '.join(stages)
                  + f' tail+{total - previous:.1f}', flush=True)
            for name in ('team_cover', 'cover_handoff'):
                info = dict(plan.diagnostics.get(name, {}))
                info.pop('patrols', None)
                print('   ', name, json.dumps(info), flush=True)
        history.append(__import__('collections').Counter({int(k): v for k, v in row['result']['traffic_counts'].items()})
                       if isinstance(row['result'].get('traffic_counts'), dict) else row['result'].get('traffic_counts'))


if __name__ == '__main__':
    main(sys.argv[1:])
