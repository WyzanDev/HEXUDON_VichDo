"""practice_trajectory.candidate_states plus exact single-patrol orienteering columns.

For days with at most EXACT_MAX_STEPS steps, every patrol also receives the best route found for each
end spot by native/orienteer_paths (branch-and-bound on the shortest-time metric of the day's roads).
Columns are verified like every other column: the team is simulated before a state is kept.
Settings come from the environment so the rollout driver can stay a thin copy:
EXACT_MAX_STEPS (default 140), EXACT_SLACK (default 1), EXACT_NODES (default 3000000).
"""
from __future__ import annotations

import inspect
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments'))
import practice_trajectory as pt  # noqa: E402

BIN = ROOT / 'experiments/goal3/native/orienteer_paths'
MAX_STEPS = int(os.environ.get('EXACT_MAX_STEPS', '140'))
SLACK = int(os.environ.get('EXACT_SLACK', '1'))
NODES = int(os.environ.get('EXACT_NODES', '3000000'))
_CACHE: dict = {}


def exact_routes(board, roads, agent, steps):
    key = agent.pos, steps, tuple(sorted(roads.items()))
    if key in _CACHE:
        return _CACHE[key]
    metric = pt.Metric(board, roads, {})
    spots = [p for p, s in board.spots.items() if s.stocks > 0 and p != agent.pos]
    nodes = [agent.pos] + spots
    big = steps + 1
    rows = []
    for a in nodes:
        row = []
        for b in nodes:
            route = metric.route(a, b) if a != b else None
            row.append(0 if a == b else (route.time if route is not None else big))
        rows.append(row)
    payload = (f"{len(nodes)} {steps} {1 if agent.pos in board.spots else 0} {SLACK} {NODES}\n" +
               "\n".join(" ".join(map(str, r)) for r in rows) + "\n")
    out = subprocess.run([str(BIN)], input=payload, text=True, capture_output=True, check=True, timeout=60).stdout
    routes = []
    for line in out.splitlines():
        end, count, size, *path = map(int, line.split())
        if not path:
            continue
        commands, cur = [], agent.pos
        for index in path:
            target = nodes[index]
            commands.extend(metric.route(cur, target).directions)
            cur = target
        routes.append(commands)
    _CACHE[key] = routes
    return routes


_source = inspect.getsource(pt.candidate_states)
_marker = "    for j, pool in enumerate(pools):\n        pool = list({tuple(c.commands):c for c in pool}.values())"
assert _source.count(_marker) == 1
_injection = """    if steps <= EXACT_MAX_STEPS:
        for j, i in enumerate(patrols):
            for commands in exact_routes(board, roads, state.agents[i], steps):
                try:
                    pools[j].append(column(board, roads, state.agents[i], commands, steps))
                except Exception:
                    pass
"""
_namespace = dict(vars(pt))
_namespace.update(exact_routes=exact_routes, EXACT_MAX_STEPS=MAX_STEPS)
exec(compile(_source.replace(_marker, _injection + _marker), pt.__file__, 'exec'), _namespace)
candidate_states = _namespace['candidate_states']
