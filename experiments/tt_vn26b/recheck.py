"""Replay stored two-day alternatives from the same state, using realized simulated loads."""
import argparse
from collections import Counter
import json
from pathlib import Path

from handoffs import lines, loads, traffic
from bench import DayState, load_case, require, simulate_day
from core.simulator import _move_costs, SimulationError


def fit(game, sim, state, actions):
    plans = []
    for pos, commands in zip(state.positions, actions, strict=True):
        route = list(commands)
        while route and route[-1] < 0:
            route.pop()
        left = state.step_limit
        for cmd in route:
            if cmd < 0:
                left += cmd
            else:
                left -= _move_costs(sim, state.road_state, pos, state.day)[0]
                pos = game.neighbor(pos, cmd)
        if left < 0:
            return 'overrun', None
        plans.append(route + ([-left] if left else []))
    try:
        result = simulate_day(sim, state, plans, mode='server', record_frames=True)
    except SimulationError:
        return 'invalid', None
    return [len(result['brands']), result['servings']], result


def empty_patrols(state, replay):
    result = []
    frames = replay['frames']
    for i, (kind, fuel) in enumerate(zip(state.types, state.fuels, strict=True)):
        if kind or fuel:
            continue
        refilled = next((r['step'] for r in frames if r['agents'][i]['fuel'] > 0), None)
        moved = sum(a['agents'][i]['cell'] != b['agents'][i]['cell'] for a,b in zip(frames, frames[1:]))
        result.append(dict(car=i+1, cell=state.positions[i], first_refill=refilled, moves=moved))
    return result


def verify(run, record):
    name, d = record['map'], record['day'] - 2
    _, game, sim, roles, ghosts = load_case(name)
    path = run / name / 'new'
    rows = lines(path / 'replay.jsonl')
    log = lines(path / 'diagnostics.jsonl')[d]
    day, tomorrow = rows[d:d+2]
    seen = {brand for row in rows[:d] for brand in row['brands']}
    pick = record['pick']
    agents = day['dawn']['agents']
    saved = traffic(day)
    state = DayState(d, day['steps'], tuple(a['pos'] for a in agents), tuple(a['fuel'] for a in agents),
                     tuple(roles), {c: saved.get(c, 0) for c in game.roads})
    prev = loads(rows[d-1]['own_stays']) + loads(ghosts[d-1]['stays']) if d else Counter()
    actual = [len(seen.union(day['brands'], tomorrow['brands'])),
              len(day['brands']) + len(tomorrow['brands']), day['servings'] + tomorrow['servings']]
    report = dict(map=name, days=[d+1, d+2], prefix_tc1=len(seen), pick=pick, actual=actual,
                  daily=[len(day['brands']), len(tomorrow['brands'])], options={}, improves=[])
    for key, item in record['alternatives'].items():
        plan = log[key]['actions']
        today = simulate_day(sim, state, plan, mode='server')
        own = Counter(game.server_stays(state.positions, plan, state.road_state, state.step_limit))
        roads = game.statuses_from_stays(own + loads(ghosts[d]['stays']), prev)
        start = DayState(d+1, tomorrow['steps'], tuple(today['positions']), tuple(today['fuels']),
                         tuple(roles), roads)
        if key == pick:
            observed = simulate_day(sim, start, tomorrow['actions'], mode='server', record_frames=True)
            require(plan == day['actions'] and set(observed['brands']) == set(tomorrow['brands']) and
                    observed['servings'] == tomorrow['servings'], (name, d, 'chosen replay'))
            report['empty_patrols'] = empty_patrols(start, observed)
        option = dict(today=len(today['brands']), predicted=log[key]['v'], upper=item['upper'],
                      start_fuel=list(start.fuels), start_cells=list(start.positions), routes={})
        report['options'][key] = option
        for engine, commands in log['raw_next'][key].items():
            score, result = fit(game, sim, start, commands)
            require(score == item['carried'][engine], (name, d, key, engine, score))
            if result is None:
                option['routes'][engine] = score
                continue
            points = [len(seen.union(today['brands'], result['brands'])),
                      len(today['brands']) + score[0], today['servings'] + score[1]]
            option['routes'][engine] = dict(score=points, next_tc2=score[0],
                                            empty_patrols=empty_patrols(start, result))
            if points[0] >= actual[0] and points[1] > actual[1]:
                report['improves'].append([key, engine, points])
    return report


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('run', type=Path)
    p.add_argument('handoffs', type=Path)
    args = p.parse_args()
    for row in lines(args.handoffs):
        if row['arm'] == 'new' and row['alternatives']:
            print(json.dumps(verify(args.run, row), separators=(',', ':')))
