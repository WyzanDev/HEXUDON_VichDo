#!/usr/bin/env python3
"""W95-H2 PvP entry point (W95-H1 + H-TB tie rollout with time guard). One JSON request and response per invocation.

H2 (BR12_DIAGNOSIS.md 23.12-23.13, 17/11/2026): in multi-team matches, after the H1 pipeline the planner looks at
pool plans that tie today's chosen plan exactly (match types, day types, servings) but hand over a different end
state; up to two of them (highest patrol end fuel, topped up like the incumbent) are scored by one reduced next-day
rollout each and replace the incumbent only if strictly better. The incumbent is published first. Time guard: no
rollout once planning has run for half of the day's budget, and no further rollout if elapsed + 1.3 x one rollout
would pass the day's budget minus 3 s. The rest of the 27 s budget is therefore used for the rollouts.

H1 (goal7, 16/11/2026): for matches with more than one team, the planner adds the end-of-day tanker top-up with a
per-patrol fuel floor, the multiplayer two-day handoff, and a traffic history whose opponent part is inferred from
today's served road states. Routes use the native Dijkstra kernel. Single-team matches keep the W95 behaviour
apart from the faster router.
"""
import argparse
from collections import Counter
from copy import deepcopy
import json
import math
import signal
import sys
import time

from hexudon.deadline import plan_before
from hexudon.greedy import Plan, select_kinds
from hexudon.models import Agent, Board, road_statuses
from hexudon.native_routes import use_native_routes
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
    own = [traffic for _, traffic in ordered] if complete else None
    return brands, own if board.players == 1 else None, own


def inferred_history(board, own, roads):
    """Own past traffic plus opponent load inferred from today's served road states (H1 harness rule).

    Today's state of a road cell bounds the two-day total of every team's occupancy. Subtract our own last two days
    and attribute the rest to opponents, assumed to repeat: the newest history entry carries own(d-1) plus two days
    of inferred opponent load. Returns None on day 0 or without a contiguous own history.
    """
    if not own:
        return None
    n, cuts = board.players, (0, board.busy_threshold, board.jammed_threshold)
    estimate = Counter()
    for pos, state in roads.items():
        two_own = own[-1][pos] + (own[-2][pos] if len(own) > 1 else 0)
        opponents = max(0., cuts[state] * n + (n / 2 if state else 0) - two_own)
        estimate[pos] = opponents / (2 if len(own) > 1 else 1)
    return [*own[:-1], own[-1] + Counter({pos: round(2 * value) for pos, value in estimate.items()})]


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
        if not __import__('os').environ.get('NO_DAY_CAP'):  # research only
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
        return {'types': list(map(int, kinds)), 'solver': 'W95-H2'}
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
    collected, history, own = history_state(board, payload.get('x_history', []), day)
    if board.players > 1 and day > 0:
        history = inferred_history(board, [Counter(t) for t in own] if own else None, roads)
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
    search = selected.planner['search']
    if search.get('tie_rollout'):
        # H2 time guard, relative to this day's budget (27 s -> start guard 13.5 s, rollouts end before 23.65 s).
        search['tie_guard_start'] = round(0.5 * seconds, 3)
        search['tie_budget'] = round(max(0., seconds - 3.35), 3)
    idle = [[] for _ in agents]
    fallback = Plan(idle, simulate_day(board, agents, roads, idle, steps), [])
    with use_native_routes():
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
    return dict(actions=actions, solver_state=record, solver='W95-H2',
                diagnostics=dict(seconds=time.monotonic()-started,
                                 budget=seconds, live_budget=getattr(candidate, 'diagnostics', {}).get('live_budget')))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--time', type=float, default=27.)
    parser.add_argument('--seed', type=int, default=20261108)
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--scale', type=float, default=1.0, help='research only: multiply search work budgets')
    parser.add_argument('--set', action='append', default=[], help='research only: search key=value (JSON value); refuel_threshold goes to planner')
    args = parser.parse_args()
    if not math.isfinite(args.time) or args.time <= 0:
        parser.error('--time must be positive and finite')
    selected = settings(args.seed)
    search = selected.planner['search']
    # H1 multiplayer options (each acts only when the board has more than one team) and the harness defaults
    # under which they were evaluated.
    search.update(multiplayer_topup=True, topup_floor=0.5, handoff_single_player=False,
                  coverage_repair_rounds=0, refuel_start_cover_steps=0,
                  tie_rollout=True, tie_guard=True)
    if args.scale != 1.0:
        from hexudon.lambda_rollout import WORK_KEYS
        for key in WORK_KEYS:
            if key in search and type(search[key]) is int:
                search[key] = int(search[key] * args.scale)
    for item in args.set:
        key, _, value = item.partition('=')
        target = selected.planner if key == 'refuel_threshold' else search
        target[key] = json.loads(value)
    def terminate(signum, frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, terminate)
    # Native helpers are warmed up before the client submits the fleet roles.
    prepare_solver(selected)
    if args.prepare_only:
        print(json.dumps(dict(solver='W95-H2', ready=True)))
        return
    payload = json.load(sys.stdin)
    print(json.dumps(solve_request(payload, args.time, selected), separators=(',', ':')))


if __name__ == '__main__':
    main()
