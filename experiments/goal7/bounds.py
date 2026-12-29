"""Deliverable 2: orienteering relaxations from the day-start states of the live run and the offline best.

Usage: .venv/bin/python experiments/goal7/bounds.py Q01 [Q03 ...]     (one process per call; CPU-heavy)
Writes artifacts/goal7/bounds/<map>.json.

Per day and per patrol, for state X in {L = live, O = offline best}:
  T_XX   time-only value from X's positions on X's roads           (fuel, tanker, brand coverage relaxed)
  F_XX   same, but the route must fit the fuel the patrol holds     (no refuel at all: a RESTRICTION on fuel)
  T_X0   time-only on clear roads from X's positions               (also relaxes all congestion)
  T_XY   time-only from X's positions on the OTHER plan's roads    (separates roads from positions)
Days <= 140 steps use the branch-and-bound with NODES_SHORT nodes and slack 0 ('exact' says whether it
finished); longer days use NODES_LONG nodes plus an ILS, so their values are found routes, not optima.
T_XX is floored at the pickups the plan really made (they are a feasible route of the relaxation) and
T_X0 at T_XX (clearing roads never lengthens a path).

Simulator-checked same-day improvements of each saved plan (cross-day effects NOT evaluated):
  swap    one patrol at a time takes a route that fits its held fuel (no tanker needed), keeps today's
          brand set, everything else unchanged; accepted only if simulate_day confirms more servings.
  refine  hexudon.cover.exact_routes.refine (tanker re-planned by TankerScheduler), with the competition
          parameters on every day, i.e. also on days > 140 steps where the live config skips it.
"""
from __future__ import annotations

import json
import os
import sys
import time

from common import OUT, instrument, load_live, load_offline, patrol_ids
from routes import DayRoutes
from hexudon.cover.exact_routes import refine as exact_refine
from hexudon.solvers.hybrid import HybridPlan
from hexudon.core.models import Kind
from hexudon.cover.route_master import observed_rendezvous
from hexudon.core.simulator import InvalidPlan, simulate_day
from hexudon.cover.terminal_access import AccessDecoder

NODES_SHORT, NODES_LONG, ILS_ITER = 4_000_000, 1_000_000, 600
# GOAL7_LIGHT=1 skips the reference-only work on the OFFLINE side (fuel-held values, swap, refine): those
# fields are then null. Used for the maps computed after Q03, Q06 and Q07 to stay inside the CPU budget.
LIGHT = os.environ.get('GOAL7_LIGHT') == '1'


def time_value(routes, start, steps, floor=0):
    bb = routes.bb(start, nodes_limit=NODES_SHORT if steps <= 140 else NODES_LONG)
    value, exact, source = bb['value'], bb['exact'], 'bb'
    if steps > 140 and not exact:
        ils = routes.ils(start, iterations=ILS_ITER)
        if ils['value'] > value:
            value, source = ils['value'], 'ils'
    if value >= len(routes.spots):
        exact = True  # every stocked spot is visited: nothing more to gain
    if floor > value:
        value, source = floor, 'plan'
    return {'value': value, 'exact': bool(exact), 'source': source}


def fuel_value(routes, agent, steps, budget):
    bb = routes.bb(agent.pos, nodes_limit=NODES_SHORT if steps <= 140 else NODES_LONG, fuel=budget)
    value, exact = bb['value'], bb['exact']
    if steps > 140 and not exact:
        value = max(value, routes.ils(agent.pos, fuel=budget, iterations=ILS_ITER)['value'])
    return {'value': value, 'exact': bool(exact)}


def held_fuel(board, agents, i):
    tankers = {a.pos for a in agents if a.kind == Kind.REFUEL}
    return board.fuel_limit if agents[i].pos in tankers else agents[i].fuel


def brands_by_patrol(board, info, patrols):
    return {i: {board.spots[p].brand for p in info['agents'][i]['pickups']} for i in patrols}


def swap(board, day, routes):
    """Greedy tanker-free single-patrol swaps, each confirmed by the simulator."""
    agents, roads, steps = day['agents'], day['roads'], day['steps']
    patrols = patrol_ids(agents)
    actions = [list(r) for r in day['actions']]
    info = instrument(board, agents, roads, actions, steps)
    start_servings, types = info['servings'], len(info['brands'])
    accepted = []
    for i in sorted(patrols, key=lambda i: info['agents'][i]['servings']):
        info = instrument(board, agents, roads, actions, steps)
        current = info['agents'][i]['servings']
        mine = brands_by_patrol(board, info, patrols)
        others = set().union(*(mine[j] for j in patrols if j != i)) if len(patrols) > 1 else set()
        budget = held_fuel(board, agents, i)
        found = routes.bb(agents[i].pos, nodes_limit=NODES_SHORT if steps <= 140 else NODES_LONG, slack=1,
                          fuel=budget, required=frozenset(mine[i] - others), all_ends=True)['routes']
        if steps > 140:
            found = routes.ils(agents[i].pos, fuel=budget, iterations=ILS_ITER)['routes'] + found
        found.sort(key=lambda x: -x[0])
        for count, commands in found[:4]:
            if count <= current:
                break
            trial = [list(r) for r in actions]
            trial[i] = list(commands)
            try:
                result = simulate_day(board, agents, roads, trial, steps)
            except InvalidPlan:
                continue
            if len(result.brands) >= types and result.servings > sum(a['servings'] for a in info['agents']):
                accepted.append({'patrol': i, 'from': current, 'to': current + result.servings - info['servings']})
                actions = trial
                break
    final = simulate_day(board, agents, roads, actions, steps)
    assert len(final.brands) >= types
    return {'gain': final.servings - start_servings, 'accepted': accepted}


def refine_gain(board, day, collected, history, next_steps):
    agents, roads, steps = day['agents'], day['roads'], day['steps']
    result = simulate_day(board, agents, roads, day['actions'], steps, capture=True)
    incumbent = HybridPlan(day['actions'], result, observed_rendezvous(result, agents))
    result.frames.clear()
    decoder = AccessDecoder(board, agents, roads, steps, collected, 0.25, refuel_points=6)
    started = time.perf_counter()
    best, diagnostic = exact_refine(board, agents, roads, steps, incumbent, decoder, nodes=1_500_000, slack=1,
                                    top=3, next_steps=next_steps, history=history)
    check = simulate_day(board, agents, roads, best.actions, steps)
    return {'gain': check.servings - result.servings, 'types_kept': len(check.brands) >= len(result.brands),
            'seconds': round(time.perf_counter() - started, 2),
            **{k: diagnostic.get(k) for k in ('status', 'route_upper', 'tries', 'accepted')}}


def side(board, day, other_roads, cache, collected, history, next_steps, reference=False):
    agents, roads, steps = day['agents'], day['roads'], day['steps']
    patrols = patrol_ids(agents)
    info = instrument(board, agents, roads, day['actions'], steps)
    own, clear, cross = (DayRoutes(board, roads, steps), DayRoutes(board, {p: 0 for p in roads}, steps),
                         DayRoutes(board, other_roads, steps))
    rows = []
    for i in patrols:
        actual = info['agents'][i]['servings']
        budget = held_fuel(board, agents, i)

        def cached(name, routes, floor=0):
            key = (name, agents[i].pos, tuple(sorted(routes.roads.items())), steps)
            if key not in cache:
                cache[key] = time_value(routes, agents[i].pos, steps)
            entry = dict(cache[key])
            if floor > entry['value']:
                entry.update(value=floor, source='floor')
            return entry
        t_own = cached('t', own, actual)
        t_clear = cached('t', clear, t_own['value'])
        t_cross = cached('t', cross)
        rows.append({'patrol': i, 'actual': actual, 'start_fuel': agents[i].fuel, 'fuel_budget': budget,
                     'T_own': t_own, 'T_clear': t_clear, 'T_cross': t_cross,
                     'F_own': None if reference and LIGHT else fuel_value(own, agents[i], steps, budget),
                     'knapsack_upper': own.knapsack_upper(agents[i].pos)})
    if reference and LIGHT:
        return {'servings': info['servings'], 'patrols': rows, 'swap': None, 'refine': None}
    return {'servings': info['servings'], 'patrols': rows, 'swap': swap(board, day, own),
            'refine': refine_gain(board, day, collected, history, next_steps)}


def main(maps):
    (OUT / 'bounds').mkdir(parents=True, exist_ok=True)
    for q in maps:
        board, live, _, _ = load_live(q)
        _, off, _, _ = load_offline(q)
        cache, days = {}, []
        collected = {'live': set(), 'offline': set()}
        history = {'live': [], 'offline': []}
        for l, o in zip(live, off):
            started = time.perf_counter()
            next_steps = board.day_steps[l['day'] + 1] if l['day'] + 1 < len(board.day_steps) else 0
            entry = {'day': l['day'], 'steps': l['steps'],
                     'live': side(board, l, o['roads'], cache, collected['live'], history['live'], next_steps),
                     'offline': side(board, o, l['roads'], cache, collected['offline'], history['offline'],
                                     next_steps, reference=True)}
            for name, d in (('live', l), ('offline', o)):
                result = simulate_day(board, d['agents'], d['roads'], d['actions'], d['steps'])
                collected[name] |= result.brands
                history[name].append(result.traffic)
            entry['seconds'] = round(time.perf_counter() - started, 1)
            days.append(entry)
            s = lambda side_, key: sum(p[key]['value'] for p in entry[side_]['patrols'] if p[key])
            g = lambda side_, key: (entry[side_][key] or {}).get('gain')
            print(q, l['day'], l['steps'], 'L', entry['live']['servings'], 'T_LL', s('live', 'T_own'),
                  'F_LL', s('live', 'F_own'), 'T_L0', s('live', 'T_clear'), 'T_LO', s('live', 'T_cross'),
                  '| O', entry['offline']['servings'], 'T_OO', s('offline', 'T_own'), 'F_OO', s('offline', 'F_own'),
                  'T_O0', s('offline', 'T_clear'), 'T_OL', s('offline', 'T_cross'),
                  '| swap', g('live', 'swap'), g('offline', 'swap'), 'refine', g('live', 'refine'),
                  g('offline', 'refine'),
                  f"{entry['seconds']}s", flush=True)
        (OUT / 'bounds' / f'{q}.json').write_text(json.dumps(
            {'map': q, 'nodes_short': NODES_SHORT, 'nodes_long': NODES_LONG, 'ils_iterations': ILS_ITER,
             'light': LIGHT,
             'days': days}, indent=1) + '\n')


if __name__ == '__main__':
    main(sys.argv[1:])
