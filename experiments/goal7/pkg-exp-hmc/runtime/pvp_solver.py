#!/usr/bin/env python3
"""W95-H3S PvP entry point (W95-H3 + fleet roles chosen by short rollouts, see H2S below). One JSON request and response per invocation.

H3 (17/11/2026, live maquy match): the server config said players=1 in a 4-team match, so H2 ran as a single team
(no top-up, tie rollout or multi-team handoff; traffic forecast from own traffic only). Team count now comes from, in
order: --players N; config players if > 1 or the observation's `others` fleet (1 + others/own cars); otherwise from
day 1 a lower bound implied by today's road states and our own last two days of traffic (a road that is clear or busy
caps total/n below the next threshold), kept as a running maximum in solver_state. The day's budget is counted from
process start, so start-up time is inside the daySeconds - 3 s margin.

H2S (18/11/2026, artifacts/live-maquy-20261117/DIAGNOSIS.md): at the role request two fleets are rolled out in
parallel from day 0, but only with at least 5 cars and when rho = fuel capacity / median spot-to-spot route fuel is below 1.6, with the planner at 0.1 search scale on roads from our own traffic: one refueler at the first
start (the H2 fleet) and two refuelers at the central starts. Each worker reports its cumulative (daily types,
servings) after every day. At SELECT_SECONDS after process start the fleets are compared over the days both have
finished; two refuelers are chosen only when strictly better, otherwise (or if no day finished) the H2 fleet.
With six or more cars below the gate two refuelers are chosen without a rollout (post-hoc rule, 7/7 runs won).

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
from dataclasses import replace
import json
import math
import signal
import sys
import time

PROCESS_START = time.monotonic()
SELECT_SECONDS = 10.0
REACH_GATE = 1.6  # pre-registered (DIAGNOSIS.md) before the held-out check

from hexudon.deadline import plan_before
from hexudon.greedy import Plan, select_kinds
from hexudon.models import Agent, Board, road_statuses
from hexudon.native_routes import use_native_routes
from hexudon.planning import plan, prepare_solver, seed_fingerprint
from hexudon.simulator import InvalidPlan, pad_day_actions, simulate_day
from solve import settings


def _fleet_worker(board, kinds, selected, queue):
    from hexudon.simulator import next_roads
    agents, history, brands, types, servings = board.initial_agents(kinds), [], set(), 0, 0
    with use_native_routes():
        for day, steps in enumerate(board.day_steps):
            result = plan(selected, board, agents, next_roads(board, history), steps, day=day,
                          collected_brands=brands, traffic_history=history).result
            history.append(result.traffic)
            agents, brands = result.agents, brands | result.brands
            types, servings = types + len(result.brands), servings + result.servings
            queue.put((day, types, servings))


def fuel_reach(board):
    """Fuel capacity over the median fuel cost of the shortest route between two spots (clear roads)."""
    from hexudon.routing import Router
    router, spots, costs = Router(board, {}), list(board.spots), []
    for i, a in enumerate(spots):
        for b in spots[i + 1:]:
            route = router.route(a, b)
            if route:
                costs.append(route.fuel)
    if not costs:
        return float('inf')
    costs.sort()
    return board.fuel_limit / max(1, costs[len(costs) // 2])


def choose_fleet(board, selected):
    """Role choice by short parallel rollouts; falls back to one refueler at the first start."""
    import multiprocessing as mp
    from hexudon.tie_rollout import reduced
    base = select_kinds(board, 1, 'first')
    if len(board.starts) < 5:  # post-hoc guard: both 4-car checks lost with two refuelers (two patrols left)
        return base, {'reason': 'fewer than 5 cars'}
    rho = fuel_reach(board)
    if rho >= REACH_GATE:
        return base, {'reason': 'fuel reach above gate', 'rho': round(rho, 3)}
    pair = select_kinds(board, 2, 'central')
    if len(board.starts) >= 6:  # post-hoc: 6-7 car low-reach maps won with two refuelers in 7/7 runs, never lost;
        return pair, {'reason': 'six or more cars below gate', 'rho': round(rho, 3)}  # 10 s rolls out ~1 day
    small = deepcopy(selected)
    small.planner['search'] = reduced(dict(small.planner['search'], tie_rollout=False), 0.1)
    ctx = mp.get_context('fork')
    queues, workers = [ctx.Queue(), ctx.Queue()], []
    for kinds, queue in zip((base, pair), queues):
        worker = ctx.Process(target=_fleet_worker, args=(board, kinds, small, queue), daemon=True)
        worker.start()
        workers.append(worker)
    done = [[], []]
    deadline = PROCESS_START + SELECT_SECONDS
    while time.monotonic() < deadline and not all(len(d) == len(board.day_steps) for d in done):
        for queue, rows in zip(queues, done):
            while not queue.empty():
                rows.append(queue.get_nowait())
        time.sleep(0.05)
    for worker in workers:
        worker.terminate()
    days = min(len(done[0]), len(done[1]))
    info = {'rho': round(rho, 3), 'days': days, 'one': done[0][days - 1][1:] if days else None,
            'two': done[1][days - 1][1:] if days else None, 'seconds': round(time.monotonic() - PROCESS_START, 2)}
    if days and done[1][days - 1][1:] > done[0][days - 1][1:]:
        return pair, dict(info, reason='two refuelers ahead')
    return base, dict(info, reason='one refueler kept')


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
    data['players'] = team_count(config, observation)
    return Board.from_json(data)


def team_count(config, observation, override=0):
    if override and override > 0:
        return int(override)
    declared = int(config.get('players') or 0)
    others, own = observation.get('others'), len(observation.get('agents') or [])
    seen = 1 + round(len(others) / own) if isinstance(others, list) and others and own else 0
    return max(declared, seen, 1)


def road_lower_bound(board, own, roads):
    """Smallest team count consistent with today's road states given only our own last two days of traffic."""
    if not own:
        return 1
    two = own[-1] + (own[-2] if len(own) > 1 else Counter())
    n = 1
    for pos, state in roads.items():
        cap = board.busy_threshold if state == 0 else board.jammed_threshold if state == 1 else None
        if cap and two[pos] > 0:
            n = max(n, math.floor(two[pos] / cap + 1e-9) + 1)
    return n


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
        budget = min(budget, seconds(values[day], 'daySeconds') - 3)
    if observation.get('endsAt') is not None:
        budget = min(budget, seconds(observation['endsAt'], 'endsAt') - time.time() - 1)
    for key in ('day_deadline_in', 'remaining_seconds', 'remainingSeconds'):
        if observation.get(key) is not None:
            budget = min(budget, seconds(observation[key], key) - 1)
    return max(0., budget)


def time_bounded_mc(board, agents, roads, steps, day, collected, history, continuation, selected, incumbent,
                    fallback, started, seconds):
    """Research (H-MC cut to the day's spare time): extra full candidates while time remains, each scored with
    one reduced next-day rollout; the incumbent is replaced only when strictly better."""
    from hexudon.hybrid import Decoder
    from hexudon.simulator import next_roads
    end = started + seconds - 3.0
    plan_time = time.monotonic() - started
    small = deepcopy(selected)
    for key in ('alns_iterations', 'coverage_seeds', 'master_work', 'master_nodes', 'patrol_beam_work',
                'patrol_ils_iterations', 'patrol_ils_final_iterations', 'exact_route_nodes', 'team_cover_states',
                'team_cover_nodes', 'short_route_work', 'patrol_dp_work', 'cover_handoff_rollout', 'handoff_work',
                'master_columns'):
        if key in small.planner['search']:
            small.planner['search'][key] = int(small.planner['search'][key] * 0.25)
    small.planner['search'].update(tie_rollout=False)
    nsteps = board.day_steps[day + 1]

    def rollout(result):
        nroads = next_roads(board, [*(history or []), result.traffic])
        idle = [[] for _ in result.agents]
        nfall = Plan(idle, simulate_day(board, result.agents, nroads, idle, nsteps), [])
        nxt = plan_before(plan, min(end, time.monotonic() + 60), nfall, small, board, result.agents, nroads, nsteps,
                          day=day + 1, collected_brands=collected | result.brands, traffic_history=None,
                          continuation=None).result
        return (len(collected | result.brands | nxt.brands), len(result.brands) + len(nxt.brands),
                result.servings + nxt.servings)

    if time.monotonic() + 0.5 * plan_time > end:
        return incumbent, {'status': 'no time'}
    t0 = time.monotonic()
    base = rollout(incumbent.result)
    rollout_time = time.monotonic() - t0
    best, best_score, tried = incumbent, base, []
    for seed, weight, floor in ((selected.seed, 1.0, 0.5), (selected.seed + 1, 0.0, 0.5), (selected.seed, 0.0, 0.8)):
        if time.monotonic() + 1.2 * plan_time + 1.3 * rollout_time > end:
            break
        sel = deepcopy(selected)
        sel.seed = seed
        sel.planner['search'].update(topup_floor=floor, tie_rollout=False)
        Decoder.station_weight = weight
        try:
            cand = plan_before(plan, end, fallback, sel, board, agents, roads, steps, day=day,
                               collected_brands=collected, traffic_history=history, continuation=continuation)
        finally:
            Decoder.station_weight = 0.0
        if time.monotonic() + 1.3 * rollout_time > end:
            break
        score = rollout(cand.result)
        tried.append(list(score))
        if score > best_score:
            best, best_score = cand, score
    return best, {'base': list(base), 'tried': tried, 'switched': best is not incumbent,
                  'rollout_seconds': round(rollout_time, 2)}


def solve_request(payload, requested, selected, players=0):
    responses = payload['responses']
    config = response_data(responses['config'])
    observation = response_data(responses['day'])
    board = normalize_board(config, observation)
    identity = seed_fingerprint(replace(board, players=1))
    if players:
        board = replace(board, players=int(players))
    if not observation.get('agents') or observation.get('day', -1) < 0:
        kinds, info = choose_fleet(board, selected)
        return {'types': list(map(int, kinds)), 'solver': 'W95-H3S', 'selection': info}
    day = observation['day']
    if type(day) is not int or not 0 <= day < len(board.day_steps):
        raise ValueError('Invalid day index')
    agents = [Agent.from_json(a) for a in observation['agents']]
    if len(agents) != len(board.starts):
        raise ValueError('Observed fleet size differs from the map')
    started = PROCESS_START
    seconds = available_seconds(config, observation, requested)
    if payload.get('planning_deadline_monotonic') is not None:
        deadline = float(payload['planning_deadline_monotonic'])
        if not math.isfinite(deadline):
            raise ValueError('Invalid planning deadline')
        seconds = min(seconds, max(0., deadline - started))
    roads = road_statuses(observation)
    steps = board.day_steps[day]
    collected, history, own = history_state(board, payload.get('x_history', []), day)
    saved = payload.get('solver_state')
    players_seen = int(saved.get('players') or 1) if isinstance(saved, dict) and saved.get('board') == identity else 1
    if not players and board.players == 1 and day > 0:
        inferred = max(players_seen, road_lower_bound(board, [Counter(t) for t in own] if own else None, roads))
        if inferred > 1:
            board = replace(board, players=inferred)
            history = None
    if board.players > 1 and day > 0:
        history = inferred_history(board, [Counter(t) for t in own] if own else None, roads)
    team = observation.get('team', {})
    if isinstance(team, dict) and isinstance(team.get('distinct_types'), list):
        collected.update(team['distinct_types'])
    continuation = None
    if isinstance(saved, dict) and saved.get('board') == identity and saved.get('day') == day:
        expected = saved.get('agents')
        if expected == [dict(kind=int(a.kind), pos=a.pos, fuel=a.fuel) for a in agents]:
            continuation = saved.get('continuation')
            collected.update(saved.get('brands', []))
    search = selected.planner['search']
    if search.get('tie_rollout'):
        # H2 time guard, relative to this day's budget (27 s -> start guard 13.5 s, rollouts end before 23.65 s).
        # plan_day measures from its own start, so take off the time already spent since process start.
        spent = time.monotonic() - started
        search['tie_guard_start'] = round(max(0., 0.5 * seconds - spent), 3)
        search['tie_budget'] = round(max(0., seconds - 3.35 - spent), 3)
    idle = [[] for _ in agents]
    fallback = Plan(idle, simulate_day(board, agents, roads, idle, steps), [])
    with use_native_routes():
        candidate = plan_before(plan, started + max(0, seconds - .35), fallback,
                                selected, board, agents, roads, steps, day=day,
                                collected_brands=collected, traffic_history=history,
                                continuation=continuation)
    hmc = None
    if __import__('os').environ.get('HMC') and day + 1 < len(board.day_steps):
        with use_native_routes():
            candidate, hmc = time_bounded_mc(board, agents, roads, steps, day, collected, history, continuation,
                                             selected, candidate, fallback, started, seconds)
    actions = pad_day_actions(board, agents, roads, candidate.actions, steps)
    checked = simulate_day(board, agents, roads, actions, steps)
    record = dict(board=identity, day=day+1,
                  agents=[dict(kind=int(a.kind), pos=a.pos, fuel=a.fuel) for a in checked.agents],
                  brands=sorted(collected | checked.brands), players=board.players,
                  continuation=getattr(candidate, 'continuation', None))
    return dict(actions=actions, solver_state=record, solver='W95-H3S',
                diagnostics=dict(seconds=time.monotonic()-started,
                                 budget=seconds, players=board.players, hmc=hmc, live_budget=getattr(candidate, 'diagnostics', {}).get('live_budget')))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--time', type=float, default=27.)
    parser.add_argument('--seed', type=int, default=20261108)
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--players', type=int, default=0, help='team count override when the config is wrong')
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
    def terminate(signum, frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, terminate)
    # Native helpers are warmed up before the client submits the fleet roles.
    prepare_solver(selected)
    if args.prepare_only:
        print(json.dumps(dict(solver='W95-H3S', ready=True)))
        return
    payload = json.load(sys.stdin)
    print(json.dumps(solve_request(payload, args.time, selected, args.players), separators=(',', ':')))


if __name__ == '__main__':
    main()
