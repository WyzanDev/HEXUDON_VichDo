#!/usr/bin/env python3
"""W95-H3S-ML PvP entry point (H3S + seed+1 candidate chosen by a reduced rollout on ML-forecast roads). Based on: W95-H3S PvP entry point (W95-H3 + fleet roles chosen by short rollouts, see H2S below). One JSON request and response per invocation.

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
import os
from collections import Counter
from copy import deepcopy
from dataclasses import replace
import json
import math
import signal
import sys
import time

PROCESS_START = time.monotonic()
if os.environ.get('HEXUDON_P3T_PDEATH') == '1':
    # P3-HT: every forked planner worker dies with its parent (PR_SET_PDEATHSIG = SIGKILL); inherited across fork only via this hook
    import ctypes as _ct
    _libc = _ct.CDLL(None)
    os.register_at_fork(after_in_child=lambda: _libc.prctl(1, 9, 0, 0, 0))
    import subprocess as _sp
    _popen_init = _sp.Popen.__init__

    def _popen_pdeath(self, *a, **k):  # fork+exec helpers (the forked fork() child clears the signal) die with the worker too
        if os.name == 'posix' and k.get('preexec_fn') is None and not k.get('start_new_session'):
            k['preexec_fn'] = lambda: _libc.prctl(1, 9, 0, 0, 0)
        _popen_init(self, *a, **k)
    _sp.Popen.__init__ = _popen_pdeath
SELECT_SECONDS = 10.0
# Fixed-work evaluation (experiments/goal7/pkg-det, 25/11/2026): with HEXUDON_FIXED_WORK=1 no decision depends on wall
# time. Planner calls run to completion (plan_before with no deadline), native helpers have no subprocess timeouts,
# the tie rollout runs unguarded and the R5 penultimate-day selector always plans seed+1 and rolls out both common
# seeds. The day may then overrun daySeconds; this mode is for offline replay only. Unset = R9 behaviour.
FIXED_WORK = os.environ.get('HEXUDON_FIXED_WORK') == '1'
# Deterministic work budget (experiments/goal7/pkg-wb, step 4, 25/11/2026): with HEXUDON_WORK_BUDGET=1 every guard
# that R9 bases on wall time compares deterministic work units instead (hexudon/workclock.py). The day's budget comes
# from the payload only: seconds = min(--time, daySeconds[day] - 3), units = U x seconds with U = units_per_second in
# hexudon/work_constant.json (measured once per machine by build/calibrate_wb.py). Knobs (defaults in WB_KNOBS):
#   scale         multiplies U for all limits (1.0 = calibrated; > 1 = larger budget, for the 'does not fit' study)
#   wb_tie_depth  cap on nested tie rollouts inside rollouts (default 99 = no cap: the work-unit guards alone bound
#                 the recursion; 0 = only the day's own tie rollout). Step-4 scores: no cap >= cap 1 = cap 0.
# R9's time rules, in work units (U x seconds): tie rollout start guard 0.5 s (penultimate multi-team day 0.25 s),
# candidate rollout only if units + 1.3 x the incumbent rollout's units <= s - 3.35 (penultimate 0.45 s);
# second_candidate: R9's no-time / rollout-time rules with hard = s - 0.35, seed+1 plan and rollouts cut
# deterministically at their work limits. The day's own plan has no work cut (fixed iteration limits).
# With HEXUDON_FIXED_WORK=1 as well (offline evaluator) there is no wall-clock cutoff at all; the diagnostics report
# whether the last-resort wall guard of live play would have fired. Without HEXUDON_FIXED_WORK (live play) the R9
# wall cutoffs stay as a last-resort safety guard (planner deadline daySeconds - 3.35 s, native helper timeouts).
WORK_BUDGET = os.environ.get('HEXUDON_WORK_BUDGET') == '1'
WB_KNOBS = {'wb_tie_depth': int(os.environ.get('HEXUDON_WB_TIE_DEPTH', '99')),
            'scale': float(os.environ.get('HEXUDON_WB_SCALE', '1.0'))}
STAGES = {}
REACH_GATE = 1.6  # pre-registered (DIAGNOSIS.md) before the held-out check

from hexudon.deadline import plan_before
from hexudon.greedy import Plan, select_kinds
from hexudon.models import Agent, Board, road_statuses
from hexudon.native_routes import use_native_routes
from hexudon.planning import plan, prepare_solver, seed_fingerprint
from hexudon.simulator import InvalidPlan, pad_day_actions, simulate_day
from solve import settings
from hexudon import native_inproc  # step 3 (pkg-cpp2, 25/11/2026): C++ helpers in-process, same outputs
native_inproc.install()
from hexudon import workclock
if os.environ.get('HEXUDON_GC', '0') != '0':  # S0 (pkg-cur-x6): interpreter knob, no effect on decisions
    import gc as _gc
    _gc.freeze()
    _t = os.environ.get('HEXUDON_GC_THRESHOLD', '50000')
    if _t != '0':
        _gc.set_threshold(int(_t), 20, 100)


def env_fingerprint():
    """Current values of the environment-derived module constants (HEXUDON_ZYGOTE_VERIFY=1 prints them to stderr)."""
    from hexudon import (buildprof, coordinated, hybrid, native_inproc, patrol_beam, patrol_local, simulator,
                         tanker_timeline, terminal_access)
    return json.dumps({
        'pvp': [FIXED_WORK, WORK_BUDGET, WB_KNOBS], 'wc': [workclock.ENABLED, workclock.TRACE],
        'ta': [terminal_access._P2, terminal_access._FAST_KEY], 'hy': hybrid.MEET_EXTRA,
        'co': [coordinated._NATIVE_SEED, coordinated._NATIVE_BEAM], 'pl': patrol_local.FAST,
        'pb': patrol_beam._EDGE_CACHE_ON, 'tt': [tanker_timeline._GRID_MEMO_ON, tanker_timeline._VERIFY],
        'sim': [simulator._SIM_NATIVE, simulator._SIM_VERIFY, simulator._SIM_RECORD, simulator._RECORD_EVERY],
        'ni': [native_inproc.ENABLED, native_inproc._MEMO_ON, native_inproc._MEMO_VERIFY, native_inproc._MEMO_CAP,
               native_inproc._MEMO_SHARED_CAP, native_inproc._MEMO_PROFILE, native_inproc._HLOG],
        'bp': buildprof.PROFILE,
        'env': {k: os.environ.get(k) for k in ('HEXUDON_P2_KEY', 'HEXUDON_ECO_SLACK', 'HEXUDON_RES_REALL', 'HEXUDON_WB_SCALE')}},
        sort_keys=True)


def reconfigure_for_task():
    """x8 S3 (HEXUDON_ZYGOTE): a task forked from the preloaded zygote re-derives every import-time global that depends on the
    environment and resets the per-process state, so it starts like a fresh interpreter running this file."""
    global PROCESS_START, FIXED_WORK, WORK_BUDGET, WB_KNOBS
    PROCESS_START = time.monotonic()
    FIXED_WORK = os.environ.get('HEXUDON_FIXED_WORK') == '1'
    WORK_BUDGET = os.environ.get('HEXUDON_WORK_BUDGET') == '1'
    WB_KNOBS = {'wb_tie_depth': int(os.environ.get('HEXUDON_WB_TIE_DEPTH', '99')),
                'scale': float(os.environ.get('HEXUDON_WB_SCALE', '1.0'))}
    STAGES.clear()
    TRACE_ROWS.clear()
    from hexudon import deadline, terminal_access
    terminal_access._P2 = os.environ.get('HEXUDON_P2_KEY', '0')
    workclock.ENABLED = os.environ.get('HEXUDON_WORK_BUDGET') == '1'
    workclock.TRACE = os.environ.get('HEXUDON_WB_TRACE') == '1'
    workclock.COUNTS.clear()
    workclock.TRACE_ROWS.clear()
    workclock.LIMITS.clear()
    deadline.LAST_WB['data'] = None


def wb_seconds(config, observation, requested):
    """Payload-only day budget for the work budget: min(--time, daySeconds[day] - 3); no wall clock, no endsAt."""
    budget = float(requested)
    values = config.get('daySeconds')
    day = observation['day']
    if isinstance(values, list) and 0 <= day < len(values):
        budget = min(budget, float(values[day]) - 3)
    return max(0., budget)


TRACE_ROWS = []


def trace_take(result, stage):
    """HEXUDON_WB_TRACE=1: keep the plan_day records of the last forked planner (diagnostics only)."""
    from hexudon.deadline import LAST_WB
    if workclock.TRACE and LAST_WB['data']:
        for row in LAST_WB['data']['trace']:
            TRACE_ROWS.append({**row, 'stage': stage})


def wb_rate():
    return workclock.constant()['units_per_second'] * WB_KNOBS['scale']


def wb_sync(result, limit):
    """Continue the parent's work count from a forked planner: its final counts, or the limit it was cut at."""
    from hexudon.deadline import LAST_WB
    diag = getattr(result, 'diagnostics', None) or {}
    status = (diag.get('live_budget') or {}).get('status', 'complete')
    if LAST_WB['data'] is None:  # worker killed by the live wall cutoff: count the day as spent up to the limit
        spent = max(workclock.units(), limit - workclock.day_units() + workclock.units())
        workclock.COUNTS.clear()
        workclock.COUNTS['wb_cut'] = spent
        return 'no counts (' + status + ')'
    workclock.COUNTS.clear()
    workclock.COUNTS.update(LAST_WB['data']['counts'])
    return status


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


START_FAR_GATE = 0.45


def start_spot_reach(board):
    """Mean clear-road fuel from each start to each spot, over the fuel capacity."""
    from hexudon.routing import Router
    router, costs = Router(board, {}), []
    for s in board.starts:
        for p in board.spots:
            route = router.route(s, p)
            if route:
                costs.append(route.fuel)
    return sum(costs) / len(costs) / board.fuel_limit if costs else 0.0


def choose_fleet(board, selected):
    """Role choice by short parallel rollouts; falls back to one refueler at the first start."""
    import multiprocessing as mp
    from hexudon.tie_rollout import reduced
    base = select_kinds(board, 1, 'first')
    if len(board.starts) < 5:  # post-hoc guard: both 4-car checks lost with two refuelers (two patrols left)
        return base, {'reason': 'fewer than 5 cars'}
    rho = fuel_reach(board)
    rules = os.environ.get('HEXUDON_FLEET_RULES', 'off') != 'off'  # kill switch for the R8/R9 single-map rules
    if rho >= REACH_GATE:
        far = start_spot_reach(board)
        if len(board.starts) >= 6 and far >= START_FAR_GATE:  # R8 kept (ho_142: 2 refuelers TC2 +3.3, 30/11); only R9 off
            # R8 (19/11): starts far from the spots (y07 corner_start: 0.51; every other 6+ car map 0.08-0.35).
            # Replays: two refuelers (first two cars) TC2 +4 / +3 on y07 (TC3 lower; TC2 ranks higher).
            return select_kinds(board, 2, 'first'), {'reason': 'starts far from spots', 'rho': round(rho, 3),
                                                     'start_far': round(far, 3)}
        return base, {'reason': 'fuel reach above gate', 'rho': round(rho, 3)}
    if rules and len(board.starts) >= 7:
        far = start_spot_reach(board)
        if far >= 0.7:
            # R9 (19/11): 7+ cars, low reach, starts far from the spots (y01: 0.87; y02 0.54 keeps two, where three
            # refuelers lost 113 servings). y01 pinned replays: three central refuelers TC2 320/319 vs 317/308.
            return select_kinds(board, 3, 'central'), {'reason': 'many cars, starts far', 'rho': round(rho, 3),
                                                       'start_far': round(far, 3)}
    pair = select_kinds(board, 2, 'central')
    if len(board.starts) >= 5:  # R2 (19/11): five cars too, see the H3S-R2 package
        return pair, {'reason': 'five or more cars below gate', 'rho': round(rho, 3)}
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
    real_limit = os.environ.get('HEXUDON_RES_REALL')  # RES reserve candidates: past days were played with the real tank
    if real_limit:
        board = replace(board, fuel_limit=int(real_limit))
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


def _rollout_planner(small, board, agents, roads, steps, *, day, collected_brands, traffic_history):
    return plan(small, board, agents, roads, steps, day=day, collected_brands=collected_brands,
                traffic_history=traffic_history)


def second_candidate(incumbent, selected, board, agents, roads, steps, day, collected, history, continuation,
                     started, seconds, served=None, own=None):
    """ML-MC: if the day budget has room, plan the day again with seed+1. Each candidate is scored by a reduced
    (scale 0.25) next-day rollout on 1-2 common seeds (v2 time model); tomorrow's roads come from the ML-B forecast (ml_forecast.py)
    instead of the rule forecast. Switch when the mean (match types, today+next types, today+next servings) is
    lexicographically higher (offline 29-state test: +0.53 types/state vs +0.42 with the rule forecast).
    Final day: strictly better today key. Every planner call runs under plan_before with a hard deadline."""
    from hexudon.lambda_rollout import reduced
    from hexudon.simulator import next_roads
    hard = started + seconds - 0.35
    now = time.monotonic()
    fixed = FIXED_WORK
    t_plan = max(0.5, now - started)
    final = day + 1 >= len(board.day_steps)
    # v2 time model (18/11 evening, from the br18 2-map timing): one rollout ~0.15-0.2 x the base plan time; one
    # common rollout seed is required (2 rollouts), a second one only if time is left; the alternative plan is
    # stopped early by plan_before and its last checkpoint is still a valid candidate.
    r_est = 0.0 if final else max(0.8, 0.35 * t_plan)  # R5: scale-0.5 rollout
    info = {'t_plan': round(t_plan, 2), 'left': round(hard - now, 2)}
    if not fixed and now + max(3.0, 0.5 * t_plan) + 2 * r_est + 0.8 > hard:
        return incumbent, {**info, 'status': 'no time'}
    alt_settings = deepcopy(selected)
    alt_settings.seed = selected.seed + 1
    search = alt_settings.planner['search']
    if search.get('tie_rollout') and not fixed:
        room = max(0., hard - 2 * r_est - 0.8 - now)
        search['tie_guard_start'] = round(0.5 * room, 3)
        search['tie_budget'] = round(max(0., room - 3.0), 3)
    stop = None if fixed else hard - 2 * r_est - 0.6
    with use_native_routes():
        alt = plan_before(plan, stop, incumbent, alt_settings, board, agents, roads, steps, day=day,
                          collected_brands=collected, traffic_history=history, continuation=continuation)
    info['t_alt'] = round(time.monotonic() - now, 2)
    trace_take(alt, 'sc_alt')
    if alt is incumbent or not hasattr(alt, 'result'):
        return incumbent, {**info, 'status': 'alt missing'}
    info['alt_cut'] = bool(getattr(alt, 'diagnostics', {}).get('live_budget'))
    before = set(collected)
    def today(p):
        return (len(before | p.result.brands), len(p.result.brands), p.result.servings)
    info['today'] = [list(today(incumbent)), list(today(alt))]
    if final:
        better = today(alt) > today(incumbent)
        return (alt if better else incumbent), {**info, 'status': 'final day', 'switched': better}
    if (tuple(a.pos for a in alt.result.agents), tuple(a.fuel for a in alt.result.agents), today(alt)) == (
            tuple(a.pos for a in incumbent.result.agents), tuple(a.fuel for a in incumbent.result.agents), today(incumbent)):
        return incumbent, {**info, 'status': 'same end state'}
    small = deepcopy(selected)
    small.planner['search'] = reduced(selected.planner['search'], 0.5)  # R5: 0.25 misjudged m1 (cf)
    next_day, next_steps = day + 1, board.day_steps[day + 1]
    per_seed = []
    for k, rseed in enumerate((selected.seed + 101, selected.seed + 202)):
        if k and not fixed and time.monotonic() + 2 * r_est + 0.3 > hard:
            break  # the second common seed only when time is left
        pair = []
        for p in (incumbent, alt):
            t0 = time.monotonic()
            if not fixed and t0 + r_est + 0.3 > hard:
                return incumbent, {**info, 'status': 'rollout time', 'seeds_done': len(per_seed)}
            hist = [*history, p.result.traffic] if history is not None else None
            if served is not None and own is not None and len(served) == day + 1 and len(own) == day:
                from hexudon.ml_forecast import forecast
                nroads = forecast(board, board.players, served, [*own, Counter(p.result.traffic)], day,
                                  inferred_history)
            else:
                nroads = next_roads(board, hist) if hist is not None else roads
            small.seed = rseed
            fallback = Plan([[] for _ in agents], simulate_day(board, p.result.agents, nroads,
                            [[] for _ in agents], next_steps), [])
            with use_native_routes():
                got = plan_before(_rollout_planner, None if fixed else hard - 0.3, fallback, small, board, p.result.agents, nroads,
                                  next_steps, day=next_day, collected_brands=before | p.result.brands,
                                  traffic_history=hist)
            trace_take(got, 'sc_rollout')
            nxt = got.result
            r_est = max(r_est, time.monotonic() - t0)
            pair.append((len(before | p.result.brands | nxt.brands), len(p.result.brands) + len(nxt.brands),
                         p.result.servings + nxt.servings))
        per_seed.append(pair)
    mean = lambda k: tuple(sum(pair[k][i] for pair in per_seed) / len(per_seed) for i in range(3))
    better = mean(1) > mean(0)
    return (alt if better else incumbent), {**info, 'status': 'checked', 'scores': per_seed, 'switched': better,
                                            'r_est': round(r_est, 2)}


def second_candidate_wb(incumbent, selected, board, agents, roads, steps, day, collected, history, continuation,
                        started, seconds, budget_seconds):
    """second_candidate with every R9 time rule written in work units (U = calibrated units per second). Same
    candidates, rollouts and selection rule; the plan for seed+1 and each rollout are cut deterministically at their
    work limit (planner checkpoint). Live play keeps the wall cutoff at daySeconds - 3.35 s as a last resort."""
    from hexudon.lambda_rollout import reduced
    from hexudon.simulator import next_roads
    U = wb_rate()
    wall = None if FIXED_WORK else started + seconds - 0.35
    hard = U * (budget_seconds - 0.35)
    now = workclock.day_units()
    t_plan = max(0.5 * U, now)
    final = day + 1 >= len(board.day_steps)
    r_est = 0.0 if final else max(0.8 * U, 0.35 * t_plan)
    info = {'wb': True, 't_plan_u': round(t_plan), 'left_u': round(hard - now)}
    if now + max(3.0 * U, 0.5 * t_plan) + 2 * r_est + 0.8 * U > hard:
        return incumbent, {**info, 'status': 'no time'}
    alt_settings = deepcopy(selected)
    alt_settings.seed = selected.seed + 1
    room = max(0., hard - 2 * r_est - 0.8 * U - now)
    stop = hard - 2 * r_est - 0.6 * U
    workclock.LIMITS.update(tie_start=now + 0.5 * room, tie_end=now + max(0., room - 3.0 * U), hard=stop)
    with use_native_routes():
        alt = plan_before(plan, wall, incumbent, alt_settings, board, agents, roads, steps, day=day,
                          collected_brands=collected, traffic_history=history, continuation=continuation)
    info['alt'] = wb_sync(alt, stop)
    trace_take(alt, 'sc_alt')
    if alt is incumbent or not hasattr(alt, 'result'):
        return incumbent, {**info, 'status': 'alt missing'}
    info['alt_cut'] = bool(getattr(alt, 'diagnostics', {}).get('live_budget'))
    before = set(collected)
    def today(p):
        return (len(before | p.result.brands), len(p.result.brands), p.result.servings)
    info['today'] = [list(today(incumbent)), list(today(alt))]
    if final:
        better = today(alt) > today(incumbent)
        return (alt if better else incumbent), {**info, 'status': 'final day', 'switched': better}
    if (tuple(a.pos for a in alt.result.agents), tuple(a.fuel for a in alt.result.agents), today(alt)) == (
            tuple(a.pos for a in incumbent.result.agents), tuple(a.fuel for a in incumbent.result.agents), today(incumbent)):
        return incumbent, {**info, 'status': 'same end state'}
    small = deepcopy(selected)
    small.planner['search'] = reduced(selected.planner['search'], 0.5)
    small.planner['search']['wb_depth'] = 1
    next_day, next_steps = day + 1, board.day_steps[day + 1]
    per_seed = []
    for k, rseed in enumerate((selected.seed + 101, selected.seed + 202)):
        if k and workclock.day_units() + 2 * r_est + 0.3 * U > hard:
            break
        pair = []
        for p in (incumbent, alt):
            u0 = workclock.day_units()
            if u0 + r_est + 0.3 * U > hard:
                return incumbent, {**info, 'status': 'rollout time', 'seeds_done': len(per_seed)}
            hist = [*history, p.result.traffic] if history is not None else None
            nroads = next_roads(board, hist) if hist is not None else roads
            small.seed = rseed
            fallback = Plan([[] for _ in agents], simulate_day(board, p.result.agents, nroads,
                            [[] for _ in agents], next_steps), [])
            limit = hard - 0.3 * U
            workclock.LIMITS.update(tie_start=limit, tie_end=limit, hard=limit)
            with use_native_routes():
                got = plan_before(_rollout_planner, wall, fallback, small, board, p.result.agents, nroads,
                                  next_steps, day=next_day, collected_brands=before | p.result.brands,
                                  traffic_history=hist)
            wb_sync(got, limit)
            trace_take(got, 'sc_rollout')
            nxt = got.result
            r_est = max(r_est, workclock.day_units() - u0)
            pair.append((len(before | p.result.brands | nxt.brands), len(p.result.brands) + len(nxt.brands),
                         p.result.servings + nxt.servings))
        per_seed.append(pair)
    mean = lambda k: tuple(sum(pair[k][i] for pair in per_seed) / len(per_seed) for i in range(3))
    better = mean(1) > mean(0)
    return (alt if better else incumbent), {**info, 'status': 'checked', 'scores': per_seed, 'switched': better,
                                            'r_est_u': round(r_est)}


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
        return {'types': list(map(int, kinds)), 'solver': 'W95-H3S-R9', 'selection': info}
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
    STAGES['prepare'] = round(time.monotonic() - started, 3)
    wb = None
    if WORK_BUDGET:
        budget_seconds = wb_seconds(config, observation, requested)
        U = wb_rate()
        penult = board.players > 1 and day == len(board.day_steps) - 2
        workclock.LIMITS.clear()
        workclock.LIMITS.update(tie_start=U * (0.25 if penult else 0.5) * budget_seconds,
                                tie_end=U * (0.45 * budget_seconds if penult else budget_seconds - 3.35))
        # no work cut on the day's own plan: its stages have fixed work limits (solo max 10 s); the seed+1 plan and
        # the rollouts of second_candidate are cut at their work limits (planner checkpoints), as R9 stops them.
        wb = {'seconds': budget_seconds, 'units_per_second': U, 'knobs': dict(WB_KNOBS),
              'limits': {k: round(v) for k, v in workclock.LIMITS.items()}}
        search['wb_tie_depth'] = WB_KNOBS['wb_tie_depth']
    if search.get('tie_rollout') and not FIXED_WORK and not WORK_BUDGET:
        # H2 time guard, relative to this day's budget (27 s -> start guard 13.5 s, rollouts end before 23.65 s).
        # plan_day measures from its own start, so take off the time already spent since process start.
        spent = time.monotonic() - started
        search['tie_guard_start'] = round(max(0., 0.5 * seconds - spent), 3)
        search['tie_budget'] = round(max(0., seconds - 3.35 - spent), 3)
        if board.players > 1 and day == len(board.day_steps) - 2:  # R5: leave the second half for the selector
            search['tie_guard_start'] = round(max(0., 0.25 * seconds - spent), 3)
            search['tie_budget'] = round(max(0., 0.45 * seconds - spent), 3)
    idle = [[] for _ in agents]
    fallback = Plan(idle, simulate_day(board, agents, roads, idle, steps), [])
    stage = time.monotonic()
    with use_native_routes():
        candidate = plan_before(plan, None if FIXED_WORK else started + max(0, seconds - .35), fallback,
                                selected, board, agents, roads, steps, day=day,
                                collected_brands=collected, traffic_history=history,
                                continuation=continuation)
    STAGES['plan'] = round(time.monotonic() - stage, 3)
    trace_take(candidate, 'plan')
    if wb is not None:
        wb['plan'] = wb_sync(candidate, wb_rate() * (wb['seconds'] - 0.35))
        wb['units_plan'] = round(workclock.day_units())
        wb['wall_guard_plan'] = time.monotonic() > started + seconds - .35  # would the live cutoff have fired?
    stage = time.monotonic()
    mc_info = {'status': 'off'}
    if board.players > 1 and day == len(board.day_steps) - 2:  # R5: penultimate day only, rule forecast
        served = {}
        for entry in payload.get('x_history', []) or []:
            if isinstance(entry, dict) and isinstance(entry.get('day'), int) and 0 <= entry['day'] < day:
                try:
                    served[entry['day']] = road_statuses(entry.get('day_data', {}))
                except (TypeError, ValueError):
                    pass
        served_list = [served[k] for k in range(day) if k in served] + [roads]
        own_list = [Counter(t) for t in own] if own else []
        try:
            if wb is not None:
                candidate, mc_info = second_candidate_wb(candidate, selected, board, agents, roads, steps, day,
                                                         collected, history, continuation, started, seconds,
                                                         wb['seconds'])
            else:
                candidate, mc_info = second_candidate(candidate, selected, board, agents, roads, steps, day, collected,
                                                      history, continuation, started, seconds,
                                                      served=None, own=None)
        except Exception as error:  # keep the H3S plan on any problem
            mc_info = {'status': 'error', 'error': repr(error)[:200]}
    STAGES['second_candidate'] = round(time.monotonic() - stage, 3)
    if wb is not None:
        wb['units_end'] = round(workclock.day_units())
        wb['wall_guard'] = time.monotonic() > started + seconds - .35
        wb['tie'] = (getattr(candidate, 'diagnostics', {}).get('tie_rollout') or {}).get('status')
    actions = pad_day_actions(board, agents, roads, candidate.actions, steps)
    checked = simulate_day(board, agents, roads, actions, steps)
    record = dict(board=identity, day=day+1,
                  agents=[dict(kind=int(a.kind), pos=a.pos, fuel=a.fuel) for a in checked.agents],
                  brands=sorted(collected | checked.brands), players=board.players,
                  continuation=getattr(candidate, 'continuation', None))
    return dict(actions=actions, solver_state=record, solver='W95-H3S-R9',
                diagnostics=dict(seconds=time.monotonic()-started,
                                 budget=seconds, players=board.players, mc=mc_info, live_budget=getattr(candidate, 'diagnostics', {}).get('live_budget'),
                                 **({'fixed_work': True, 'stages': dict(STAGES),
                                     'tie_rollout': getattr(candidate, 'diagnostics', {}).get('tie_rollout')}
                                    if FIXED_WORK else {}),
                                 **({'wb': wb} if wb is not None else {}),
                                 **({'wb_trace': TRACE_ROWS} if workclock.TRACE else {})))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--time', type=float, default=27.)
    parser.add_argument('--seed', type=int, default=20261108)
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--players', type=int, default=0, help='team count override when the config is wrong')
    args = parser.parse_args()
    if os.environ.get('HEXUDON_ZYGOTE_VERIFY') == '1':
        sys.stderr.write('ZYGOTE_FP ' + env_fingerprint() + '\n')
    if not math.isfinite(args.time) or args.time <= 0:
        parser.error('--time must be positive and finite')
    selected = settings(args.seed)
    search = selected.planner['search']
    # H1 multiplayer options (each acts only when the board has more than one team) and the harness defaults
    # under which they were evaluated.
    search.update(multiplayer_topup=True, topup_floor=0.5, handoff_single_player=False,
                  coverage_repair_rounds=0, refuel_start_cover_steps=0,
                  tie_rollout=True, tie_guard=not FIXED_WORK and not WORK_BUDGET)
    def terminate(signum, frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, terminate)
    if FIXED_WORK:
        from solve import helper_policy
        STAGES['import'] = round(time.monotonic() - PROCESS_START, 3)
        with helper_policy(False):  # no native helper subprocess timeouts for the whole day
            prepare_solver(selected)
            if args.prepare_only:
                print(json.dumps(dict(solver='W95-H3S-R9', ready=True, fixed_work=True)))
                return
            payload = json.load(sys.stdin)
            print(json.dumps(solve_request(payload, args.time, selected, args.players), separators=(',', ':')))
        return
    # Native helpers are warmed up before the client submits the fleet roles.
    prepare_solver(selected)
    if args.prepare_only:
        print(json.dumps(dict(solver='W95-H3S-R9', ready=True)))
        return
    payload = json.load(sys.stdin)
    print(json.dumps(solve_request(payload, args.time, selected, args.players), separators=(',', ':')))


if __name__ == '__main__':
    main()
