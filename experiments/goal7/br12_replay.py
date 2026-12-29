"""Rebuild our live actions from a server replay and re-run a packaged solver on any recorded day.

Usage:
  python experiments/goal7/br12_replay.py <map label> check            # rebuild actions, verify every day
  python experiments/goal7/br12_replay.py <map label> solve <day> [bin] [--time 27]
The map label is the prefix used in artifacts/br12-20261116 (e.g. m12_nightmare_pond_labyrinth_rare_brand_s2).
`solve` builds the exact client payload for that day (config, observation with road_condition, x_history from
rebuilt actions) and prints the solver's plan simulated on the recorded roads next to what happened live.
"""
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments/goal7/pvp-workspace'))
from hexudon.models import Agent, Board, Kind, road_statuses  # noqa: E402
from hexudon.simulator import simulate_day  # noqa: E402

DATA = ROOT / 'artifacts/br12-20261116'
PACKAGE = Path.home() / 'Downloads/claudesolution/bin/c8_cluster_auto'


def load(label, team='huy'):
    config = json.loads((DATA / f'{label}-config.json').read_text())
    config = config.get('data', config)
    days = json.loads((DATA / f'{label}-replay.json').read_text())['data']['replay']['days']
    data = dict(config)
    data['agents'] = list(config['agents'])
    board = Board.from_json(data)
    rows = [next(t for t in day['teams'] if t['team_id'] == team) for day in days]
    return config, board, days, rows


def observation(day, row):
    agents = [{'kind': 0 if a['type'] == 'patrol' else 1, 'pos': a['cell'], 'fuel': a['fuel']}
              for a in row['frames'][0]['agents']]
    return {'day': day['day'], 'agents': agents, 'road_condition': day['road_condition']}


def rebuild(board, day, row):
    """Directions and waits that reproduce the recorded cells of every car."""
    roads = {int(k): v for k, v in day['road_condition'].items()}
    frames = row['frames']
    actions = []
    for i in range(len(frames[0]['agents'])):
        cells = [f['agents'][i]['cell'] for f in frames]
        commands, free = [], 0
        t = 1
        while t < len(cells):
            if cells[t] == cells[t - 1]:
                t += 1
                continue
            source, target = cells[t - 1], cells[t]
            direction = next(d for d in range(6) if board.neighbor(source, d) == target)
            duration = board.costs(source, roads)[0]
            start = t - 1 - (duration - 1) if False else None
            # Position updates on arrival; find the step the move began from the duration.
            arrival = t
            begin = arrival - duration
            if begin > free:
                commands.append(-(begin - free))
            commands.append(direction)
            free = arrival
            t += 1
        actions.append(commands)
    return actions


def check(label):
    config, board, days, rows = load(label)
    for day, row in zip(days, rows):
        obs = observation(day, row)
        cars = [Agent.from_json(a) for a in obs['agents']]
        actions = rebuild(board, day, row)
        result = simulate_day(board, cars, road_statuses(obs), actions, day['steps'], capture=True)
        live = [(a['cell'], a['fuel']) for a in row['frames'][-1]['agents']]
        got = [(a.pos, a.fuel if a.kind == Kind.PATROL else 0) for a in result.agents]
        live = [(c, f if f is not None else 0) for c, f in live]
        print(day['day'], 'ok' if got == live and len(result.brands) == row['types'] else 'MISMATCH',
              len(result.brands), row['types'], result.servings, row['servings'])


def solve(label, number, binary, seconds):
    config, board, days, rows = load(label)
    history = []
    for day, row in zip(days[:number], rows[:number]):
        history.append({'day': day['day'], 'actions': rebuild(board, day, row), 'day_data': observation(day, row)})
    day, row = days[number], rows[number]
    obs = observation(day, row)
    if os.environ.get('FULL'):
        # Same positions and roads, every patrol refuelled: separates the fuel handoff from in-day planning.
        for agent in obs['agents']:
            if agent['kind'] == 0:
                agent['fuel'] = board.fuel_limit
    payload = {'game_id': label, 'responses': {'config': {'status': 200, 'data': config},
                                               'day': {'status': 200, 'data': obs}},
               'x_history': history, 'solver_state': None}
    done = subprocess.run([str(binary), '--time', str(seconds)], input=json.dumps(payload), text=True,
                          capture_output=True, timeout=seconds + 30)
    data = json.loads(done.stdout.strip().splitlines()[-1])
    cars = [Agent.from_json(a) for a in obs['agents']]
    result = simulate_day(board, cars, road_statuses(obs), data['actions'], day['steps'])
    print('start', [(a.pos, a.fuel) for a in cars])
    print('solver end', [(a.pos, a.fuel) for a in result.agents], 'types', len(result.brands),
          'servings', result.servings, 'seconds', round(data['diagnostics']['seconds'], 1))
    print('live end  ', [(a['cell'], a['fuel']) for a in row['frames'][-1]['agents']], 'types', row['types'],
          'servings', row['servings'])
    print('actions lengths', [len(a) for a in data['actions']])
    return data


if __name__ == '__main__':
    label, mode = sys.argv[1], sys.argv[2]
    if mode == 'check':
        check(label)
    else:
        rest = sys.argv[4:]
        binary = Path(rest[0]) if rest and not rest[0].startswith('--') else PACKAGE
        seconds = float(rest[rest.index('--time') + 1]) if '--time' in rest else 27.
        solve(label, int(sys.argv[3]), binary, seconds)
