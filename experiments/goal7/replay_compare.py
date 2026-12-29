"""Deliverable 1: per map and per day, live vs offline-best servings and where patrol time goes.

Usage: .venv/bin/python experiments/goal7/replay_compare.py
Writes artifacts/goal7/per_day.json (every measured field) and prints the aggregate tables.
Stops with a non-zero exit if either replay does not reproduce its saved score.
All numbers here are MEASURED by replaying saved actions in hexudon.core.simulator.
"""
from __future__ import annotations

import json

from common import LIVE_TOTALS, MAPS, OUT, instrument, load_live, load_offline, patrol_ids, times_from
from hexudon.core.models import Terrain


def chain_time(board, roads, start, pickups, cache):
    """Shortest travel time through the pickup sequence in order, on the day's roads (no fuel, no waits)."""
    total, here = 0, start
    for p in pickups:
        if here not in cache:
            cache[here] = times_from(board, roads, here)
        total += cache[here][p]
        here = p
    return total


def day_metrics(board, day):
    info = instrument(board, day['agents'], day['roads'], day['actions'], day['steps'])
    patrols = patrol_ids(day['agents'])
    tankers = [i for i in range(len(day['agents'])) if i not in patrols]
    cache = {}
    rows = []
    for i in patrols:
        a = info['agents'][i]
        a['chain_time'] = chain_time(board, day['roads'], a['start_pos'], a['pickups'], cache)
        # Time before the last pickup that the shortest chain through the same pickups would not need:
        # refuel waits, rendezvous detours and fuel-saving paths all land here.
        a['sequence_slack'] = a['last_pickup_step'] - a['chain_time']
        rows.append(a)
    P = len(patrols)
    agg = lambda key, ids=patrols: sum(info['agents'][i][key] for i in ids)
    status = list(day['roads'].values())
    return {
        'day': day['day'], 'steps': day['steps'], 'servings': info['servings'], 'types': len(info['brands']),
        'patrols': P, 'patrol_steps': P * day['steps'],
        'move': agg('move'), 'wait': agg('wait'), 'mid_wait': agg('mid_wait'), 'tail_wait': agg('tail_wait'),
        'tail_move': agg('tail_move'), 'sequence_slack': agg('sequence_slack'),
        'road_free': agg('road_free'), 'road_busy': agg('road_busy'), 'road_jam': agg('road_jam'),
        'plain': agg('plain'), 'mountain': agg('mountain'), 'jam_excess': agg('jam_excess'),
        'wait_on_road': agg('wait_on_road'),
        'refuel_meetings': agg('refuel_meetings'), 'fuel_received': agg('fuel_received'),
        'fuel_used': agg('fuel_used'),
        'start_fuel': [info['agents'][i]['start_fuel'] for i in patrols],
        'end_fuel': [info['agents'][i]['end_fuel'] for i in patrols],
        'servings_per_patrol': [info['agents'][i]['servings'] for i in patrols],
        'start_pos': [a.pos for a in day['agents']], 'end_pos': [a.pos for a in info['end_agents']],
        'tanker_move': agg('move', tankers), 'tanker_road_steps': sum(
            info['agents'][i][k] for i in tankers for k in ('road_free', 'road_busy', 'road_jam')),
        'tanker_wait_on_road': agg('wait_on_road', tankers),
        'roads_busy_cells': status.count(1), 'roads_jam_cells': status.count(2),
        'traffic_cell_steps': sum(info['traffic'].values()),
        'agents': rows,
    }


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    out, verify = {}, []
    for q in MAPS:
        board, live, live_score, live_path = load_live(q)
        _, off, off_score, off_path = load_offline(q)
        for name, days, score in (('live', live, live_score), ('offline', off, off_score)):
            total = sum(d['servings'] for d in days)
            types = sum(len(d['brands']) for d in days)
            distinct = len({b for d in days for b in d['brands']})
            per_day_ok = all(d['servings'] == d['saved_parts'] and d['brands'] == sorted(d['saved_brands'])
                             for d in days)
            ok = (distinct, types, total) == tuple(score) and per_day_ok
            if name == 'live':
                ok = ok and total == LIVE_TOTALS[q]
            verify.append({'map': q, 'plan': name, 'replayed': [distinct, types, total], 'saved': list(score),
                           'per_day_match': per_day_ok, 'ok': ok})
            if not ok:
                print(json.dumps(verify[-1]))
                raise SystemExit(f'{q} {name}: replay does not reproduce the saved score')
        out[q] = {'fuel_limit': board.fuel_limit, 'busy': board.busy_threshold, 'jam': board.jammed_threshold,
                  'spots': len(board.spots), 'road_cells': sum(1 for t in board.cells if t == Terrain.ROAD),
                  'live_path': live_path, 'offline_path': off_path,
                  'live': [day_metrics(board, d) for d in live],
                  'offline': [day_metrics(board, d) for d in off]}
        print(q, 'verified live', live_score, 'offline', off_score, flush=True)
    (OUT / 'per_day.json').write_text(json.dumps({'verification': verify, 'maps': out}, indent=1) + '\n')
    print('all 16 replays reproduce their saved scores; wrote', OUT / 'per_day.json')


if __name__ == '__main__':
    main()
