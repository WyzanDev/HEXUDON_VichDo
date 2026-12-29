#!/usr/bin/env python3
"""W95 PvP entry point. One JSON request and response per invocation."""
import argparse
from copy import deepcopy
import json
import math
import signal
import sys
import time

from hexudon.deadline import plan_before
from hexudon.greedy import Plan, select_kinds
from hexudon.models import Agent, Board, road_statuses
from hexudon.planning import plan, prepare_solver, seed_fingerprint
from hexudon.simulator import InvalidPlan, pad_day_actions, simulate_day
from solve import settings


def response_data(value):
    if not isinstance(value, dict):
        raise ValueError('Expected an API response object')
    data = value.get('data', value)
    if not isinstance(data, dict):
        raise ValueError('Expected API response data')
    return data


def normalize_board(config, observation):
    data = deepcopy(config)
    grid = data.get('map') or {k: data[k] for k in ('width', 'height', 'cells')}
    width, height = int(grid['width']), int(grid['height'])
    cells = grid['cells']
    if cells and not isinstance(cells[0], list):
        cells = [cells[i*width:(i+1)*width] for i in range(height)]
    data['map'] = dict(width=width, height=height, cells=cells)
    starts = data.get('agents', [])
    data['agents'] = [a.get('pos', a.get('cell')) if isinstance(a, dict) else a for a in starts]
    data['players'] = int(data.get('players') or (2 if observation.get('others') else 1))
    return Board.from_json(data)


def history_state(board, history, before_day):
    brands, counters = set(), []
    for entry in history:
        prior = entry.get('day_data', {})
        number = entry.get('day')
        if not isinstance(number, int) or not 0 <= number < before_day:
            continue
        try:
            cars = [Agent.from_json(a) for a in prior['agents']]
            result = simulate_day(board, cars, road_statuses(prior), entry['actions'], board.day_steps[number])
        except (KeyError, TypeError, InvalidPlan):
            continue
        brands.update(result.brands)
        counters.append((number, result.traffic))
    ordered = sorted(counters)
    # Only a contiguous actual history can support a future traffic prediction.
    complete = [day for day, _ in ordered] == list(range(before_day))
    return brands, [traffic for _, traffic in ordered] if complete and board.players == 1 else None


def available_seconds(config, observation, requested):
    def seconds(value, name):
        if isinstance(value, bool):
            raise ValueError(f'Invalid {name}')
        result = float(value)
        if not math.isfinite(result) or result < 0:
            raise ValueError(f'Invalid {name}')
        return result
    budget = seconds(requested, 'requested budget')
    day = observation['day']
    values = config.get('daySeconds')
    if isinstance(values, list) and 0 <= day < len(values):
        budget = min(budget, seconds(values[day], 'daySeconds') - 3)
    if observation.get('endsAt') is not None:
        budget = min(budget, seconds(observation['endsAt'], 'endsAt') - time.time() - 1)
    for key in ('day_deadline_in', 'remaining_seconds', 'remainingSeconds'):
        if observation.get(key) is not None:
            budget = min(budget, seconds(observation[key], key) - 1)
    return max(0., budget)


def solve_request(payload, requested, selected):
    responses = payload['responses']
    config = response_data(responses['config'])
    observation = response_data(responses['day'])
    board = normalize_board(config, observation)
    identity = seed_fingerprint(board)
    if not observation.get('agents') or observation.get('day', -1) < 0:
        kinds = select_kinds(board, 1, 'first')
        return {'types': list(map(int, kinds)), 'solver': 'W95'}
    day = observation['day']
    if type(day) is not int or not 0 <= day < len(board.day_steps):
        raise ValueError('Invalid day index')
    agents = [Agent.from_json(a) for a in observation['agents']]
    if len(agents) != len(board.starts):
        raise ValueError('Observed fleet size differs from the map')
    started = time.monotonic()
    seconds = available_seconds(config, observation, requested)
    if payload.get('planning_deadline_monotonic') is not None:
        deadline = float(payload['planning_deadline_monotonic'])
        if not math.isfinite(deadline):
            raise ValueError('Invalid planning deadline')
        seconds = min(seconds, max(0., deadline - time.monotonic()))
    roads = road_statuses(observation)
    steps = board.day_steps[day]
    collected, history = history_state(board, payload.get('x_history', []), day)
    team = observation.get('team', {})
    if isinstance(team, dict) and isinstance(team.get('distinct_types'), list):
        collected.update(team['distinct_types'])
    saved = payload.get('solver_state')
    continuation = None
    if isinstance(saved, dict) and saved.get('board') == identity and saved.get('day') == day:
        expected = saved.get('agents')
        if expected == [dict(kind=int(a.kind), pos=a.pos, fuel=a.fuel) for a in agents]:
            continuation = saved.get('continuation')
            collected.update(saved.get('brands', []))
    idle = [[] for _ in agents]
    fallback = Plan(idle, simulate_day(board, agents, roads, idle, steps), [])
    candidate = plan_before(plan, started + max(0, seconds - .35), fallback,
                            selected, board, agents, roads, steps, day=day,
                            collected_brands=collected, traffic_history=history,
                            continuation=continuation)
    actions = pad_day_actions(board, agents, roads, candidate.actions, steps)
    checked = simulate_day(board, agents, roads, actions, steps)
    record = dict(board=identity, day=day+1,
                  agents=[dict(kind=int(a.kind), pos=a.pos, fuel=a.fuel) for a in checked.agents],
                  brands=sorted(collected | checked.brands),
                  continuation=getattr(candidate, 'continuation', None))
    return dict(actions=actions, solver_state=record, solver='W95',
                diagnostics=dict(seconds=time.monotonic()-started,
                                 budget=seconds, live_budget=getattr(candidate, 'diagnostics', {}).get('live_budget')))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--time', type=float, default=27.)
    parser.add_argument('--seed', type=int, default=20261108)
    parser.add_argument('--prepare-only', action='store_true')
    args = parser.parse_args()
    if not math.isfinite(args.time) or args.time <= 0:
        parser.error('--time must be positive and finite')
    selected = settings(args.seed)
    def terminate(signum, frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, terminate)
    # Native helpers are warmed up before the client submits the fleet roles.
    prepare_solver(selected)
    if args.prepare_only:
        print(json.dumps(dict(solver='W95', ready=True)))
        return
    payload = json.load(sys.stdin)
    print(json.dumps(solve_request(payload, args.time, selected), separators=(',', ':')))


if __name__ == '__main__':
    main()
