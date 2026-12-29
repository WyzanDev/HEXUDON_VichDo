"""Probe: can a different end position the evening before lift the next day's brand cover?

Usage: .venv/bin/python experiments/goal5/reposition_probe.py <run-dir> <gap-day> [<gap-day> ...]

For the day before each gap day, every patrol may cut its saved route after the last pickup that today's
types need and drive to another spot within the time and fuel it has left. Each single change, then the best
pair, is scored on the forecast roads of the gap day by the cover evaluation with generous limits:
  time   brands missed when every patrol starts with a full tank (positions only)
  plain  brands missed on the fuel the patrols would hold
  helped brands missed when one patrol gets a refuel
The probe only measures potential. It ignores the tanker and the traffic the changed route would add.
"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from hexudon.solvers.hybrid import CachedRouter  # noqa: E402
from hexudon.core.models import Agent, Board, Kind, road_statuses  # noqa: E402
from hexudon.patrol.patrol_dp import command_boundaries  # noqa: E402
from hexudon.core.simulator import next_roads, simulate_day  # noqa: E402
from hexudon.cover.team_cover import evaluate  # noqa: E402


def options_for(board, router, agent, roads, commands, steps, trace, index, essential):
    """(cell, fuel, parts kept) end states: the saved end, and other spots after a cut."""
    boundaries = command_boundaries(board, agent, roads, commands, steps)
    picked = {}  # step -> cell this patrol collected
    for frame in trace.frames[1:]:
        cell = frame['agents'][index]['cell']
        if cell in frame['collected'] and cell not in picked.values():
            picked[frame['step']] = cell
    needed = max((step for step, cell in picked.items() if board.spots[cell].brand in essential), default=0)
    found = {}
    for cut, elapsed, source in boundaries:
        if elapsed < needed or elapsed > steps:
            continue
        fuel = trace.frames[elapsed]['agents'][index]['fuel']
        parts = sum(step <= elapsed for step in picked)
        for target in board.spots:
            route = router.route(source, target) if target != source else None
            time = route.time if route else 0
            cost = route.fuel if route else 0
            if (target != source and route is None) or time > steps - elapsed or cost > fuel:
                continue
            state = (target, fuel - cost)
            if state not in found or parts > found[state]:
                found[state] = parts
    return found


def main(argv):
    run = Path(argv[0])
    data = json.loads((run / 'result.json').read_text())
    board = Board.from_json(data['config'])
    history = [Counter({int(k): v for k, v in row['result']['traffic_counts'].items()}) for row in data['rows']]
    for gap in map(int, argv[1:]):
        day = gap - 1
        row = data['rows'][day]
        observation = json.loads((run / row['directory'] / 'observation.json').read_text())
        agents = [Agent.from_json(a) for a in observation['agents']]
        roads, steps = road_statuses(observation), board.day_steps[day]
        actions = json.loads((run / row['directory'] / 'plan.json').read_text())['actions']
        trace = simulate_day(board, agents, roads, actions, steps, capture=True)
        patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
        brands_of = {i: set() for i in patrols}
        for frame in trace.frames[1:]:
            for i in patrols:
                cell = frame['agents'][i]['cell']
                if cell in frame['collected']:
                    brands_of[i].add(board.spots[cell].brand)
        router = CachedRouter(board, roads)
        forecast = next_roads(board, history[:day + 1])
        future = CachedRouter(board, forecast)
        base = [(trace.agents[i].pos, trace.agents[i].fuel) for i in patrols]
        choices = []
        for i in patrols:
            others = set().union(*(brands_of[j] for j in patrols if j != i))
            choices.append(options_for(board, router, agents[i], roads, actions[i], steps, trace, i,
                                       brands_of[i] - others))

        def score(fleets):
            full = [[(cell, board.fuel_limit) for cell, _ in fleet] for fleet in fleets]
            held = evaluate(board, future, board.day_steps[gap], fleets, states=3_000_000, nodes=200_000,
                            max_drop=12, timeout=300)
            timed = evaluate(board, future, board.day_steps[gap], full, states=3_000_000, nodes=200_000,
                             max_drop=12, timeout=300)
            return [(t[0], h[0], h[1]) for t, h in zip(timed, held)]

        current = list(base)
        print(f'gap day {gap} ({board.day_steps[gap]} steps), day before {steps} steps, saved types '
              f'{data["rows"][gap]["result"]["daily_types"]}; options per patrol {[len(c) for c in choices]}')
        value = score([current])[0]
        print('  saved end state (time, plain, helped) missed:', value, base)
        for round_index in range(2):
            trials = [(k, state, parts) for k, found in enumerate(choices) for state, parts in found.items()
                      if state != current[k]]
            fleets = [[state if j == k else current[j] for j in range(len(current))] for k, state, _ in trials]
            if not fleets:
                break
            values = score(fleets)
            order = sorted(range(len(trials)), key=lambda t: (values[t][2], values[t][1], values[t][0],
                                                              -trials[t][2]))
            best = order[0]
            print(f'  round {round_index + 1}: {len(trials)} single changes; best', values[best],
                  'patrol', trials[best][0], 'to', trials[best][1], 'keeps', trials[best][2], 'parts;',
                  'time-only best', min(v[0] for v in values))
            if (values[best][2], values[best][1], values[best][0]) >= (value[2], value[1], value[0]):
                break
            value = values[best]
            current[trials[best][0]] = trials[best][1]


if __name__ == '__main__':
    main(sys.argv[1:])
