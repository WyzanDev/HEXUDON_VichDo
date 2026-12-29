"""Same-day test of 'orienteering columns into the route master' on the live run's own day-start states.

Usage: .venv/bin/python experiments/goal7/joint_columns.py Q01 [Q03 ...]   (CPU-heavy, one process per call)
Writes artifacts/goal7/joint/<map>.json.

For every live day the saved plan is the incumbent and its tanker schedule is kept FIXED. Each patrol gets
single-patrol orienteering columns from the competition branch-and-bound (1.5M nodes, the live budget):
  held    best route to every end spot that fits the fuel the patrol holds (slack 2)
  free    the same on time only (usable only if the fixed tanker happens to refuel it)
  own     routes that keep the brands only this patrol brings today (what the live step already tries)
  take    days <= 140 steps: routes that cover the brands only ANOTHER patrol brings (frees that patrol)
  ils     days > 140 steps: heuristic routes (the branch-and-bound is far from finishing there)
hexudon.cover.route_master.recombine then picks one column per patrol (exact within the pool, brand coverage and
stock joint) and the full simulator checks the fleet. Unlike exact_routes.refine, which swaps one patrol at
a time under a must-keep-my-brands rule, patrols can exchange brand duties here.
The gain is MEASURED for the same day only; the effect on later days is not evaluated.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from types import SimpleNamespace

from common import OUT, instrument, load_live, patrol_ids
from routes import DayRoutes
from bounds import held_fuel
from hexudon.cover.route_master import recombine

NODES = 1_500_000


def columns(board, day, routes, info, patrols, i):
    agents, steps = day['agents'], day['steps']
    brands = {j: {board.spots[p].brand for p in info['agents'][j]['pickups']} for j in patrols}
    unique = {j: brands[j] - set().union(*(brands[k] for k in patrols if k != j)) for j in patrols}
    budget = held_fuel(board, agents, i)
    start = agents[i].pos
    found = []
    found += routes.bb(start, nodes_limit=NODES, slack=2, fuel=budget, all_ends=True)['routes']
    found += routes.bb(start, nodes_limit=NODES, slack=2, all_ends=True)['routes']
    if unique[i]:
        found += routes.bb(start, nodes_limit=NODES, slack=1, fuel=budget, required=frozenset(unique[i]),
                           all_ends=True)['routes']
    if steps <= 140:
        for j in patrols:
            if j != i and unique[j]:
                found += routes.bb(start, nodes_limit=NODES, slack=1, fuel=budget,
                                   required=frozenset(unique[j]), all_ends=True)['routes'][:8]
    else:
        found += routes.ils(start, fuel=budget, iterations=600)['routes']
        found += routes.ils(start, iterations=600)['routes']
    return [commands for _, commands in found]


def main(maps):
    (OUT / 'joint').mkdir(parents=True, exist_ok=True)
    for q in maps:
        board, days, _, _ = load_live(q)
        collected, rows = set(), []
        for day in days:
            started = time.perf_counter()
            agents, roads, steps = day['agents'], day['roads'], day['steps']
            patrols = patrol_ids(agents)
            info = instrument(board, agents, roads, day['actions'], steps)
            routes = DayRoutes(board, roads, steps)
            incumbent = SimpleNamespace(actions=day['actions'])
            plans, generated = [], 0
            for i in patrols:
                for commands in columns(board, day, routes, info, patrols, i):
                    actions = list(day['actions'])
                    actions[i] = list(commands)
                    plans.append(SimpleNamespace(actions=actions))
                    generated += 1
            row = {'day': day['day'], 'steps': steps, 'incumbent': info['servings'], 'columns': generated}
            try:
                combined, diagnostic = recombine(board, agents, roads, steps, incumbent, plans, set(collected),
                                                 max_columns=256, node_limit=8_000_000, work_limit=240_000_000)
            except subprocess.TimeoutExpired:
                combined, diagnostic = None, {'status': 'master timeout'}
            if combined is not None:
                _, checked, _ = combined
                kept = len(checked.brands) >= len(info['brands'])
                row.update(joint=checked.servings, types_kept=kept,
                           gain=checked.servings - info['servings'] if kept else 0,
                           invalid_columns=diagnostic.get('invalid_columns'),
                           optimal_in_pool=diagnostic.get('optimal_within_retained_pool'))
            else:
                row.update(joint=None, gain=0, status=diagnostic.get('status'))
            row['seconds'] = round(time.perf_counter() - started, 1)
            rows.append(row)
            print(q, json.dumps(row), flush=True)
            collected |= set(info['brands'])
        (OUT / 'joint' / f'{q}.json').write_text(json.dumps({'map': q, 'nodes': NODES, 'days': rows}, indent=1) + '\n')


if __name__ == '__main__':
    main(sys.argv[1:])
