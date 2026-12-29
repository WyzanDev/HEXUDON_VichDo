"""How much of each plan's road congestion is made by its own tanker?

Usage: .venv/bin/python experiments/goal7/tanker_traffic.py
Writes artifacts/goal7/tanker_traffic.json.

MEASURED, per plan (live, offline best) and day:
  tanker share of road occupancy (cell-steps), and the part where the tanker stands still on a road cell;
  roads_noT = the day's road statuses if the tanker's occupancy of the previous two days is not counted
  (patrol occupancy unchanged), and how many road cells drop from jammed/busy;
  static saving = patrol-steps the plan's own patrol moves would take less on roads_noT (routes fixed).
COUNTERFACTUAL REPLAY ('ghost tanker'): the same saved commands for the whole match, but the tanker never
adds traffic. Statuses can only fall, so every move is at least as fast; the replay is reported as valid
only if the simulator accepts all ten days (a patrol may now pass a meeting cell before the tanker arrives).
Servings are unchanged by construction; the result is the patrol time freed, a knock-on-inclusive measure.
"""
from __future__ import annotations

from collections import Counter
import json

from common import MAPS, OUT, load_live, load_offline, patrol_ids
from hexudon.core.models import Kind, Terrain
from hexudon.core.simulator import InvalidPlan, next_roads, simulate_day

DURATION = (1, 2, 4)


def agent_traffic(board, result, steps):
    """Road occupancy per agent from captured frames (cell at the start of each step)."""
    out = [Counter() for _ in result.frames[0]['agents']]
    parked = [0] * len(out)
    for step in range(steps):
        for i, agent in enumerate(result.frames[step]['agents']):
            cell = agent['cell']
            if board.cells[cell] == Terrain.ROAD:
                out[i][cell] += 1
    return out


def move_times(board, agent, commands, roads):
    """(finish time of the last move, [(road cell, duration)] for every road move)."""
    pos, time, finish, moves = agent.pos, 0, 0, []
    for command in commands:
        if command < 0:
            time -= command
            continue
        duration = board.costs(pos, roads)[0]
        if board.cells[pos] == Terrain.ROAD:
            moves.append((pos, duration))
        time += duration
        finish = time
        pos = board.neighbor(pos, command)
    return finish, moves


def analyse(board, days):
    tankers = [i for i, a in enumerate(days[0]['agents']) if a.kind == Kind.REFUEL]
    patrols = patrol_ids(days[0]['agents'])
    hist_all, hist_patrol, rows = [], [], []
    for d in days:
        roads = d['roads']
        roads_noT = next_roads(board, hist_patrol)
        assert all(roads_noT[p] <= s for p, s in roads.items())
        result = simulate_day(board, d['agents'], roads, d['actions'], d['steps'], capture=True)
        per_agent = agent_traffic(board, result, d['steps'])
        saving = 0
        for i in patrols:
            _, moves = move_times(board, d['agents'][i], d['actions'][i], roads)
            saving += sum(duration - DURATION[roads_noT[cell]] for cell, duration in moves)
        tanker = sum((per_agent[i] for i in tankers), Counter())
        patrol = sum((per_agent[i] for i in patrols), Counter())
        rows.append({'day': d['day'], 'steps': d['steps'],
                     'tanker_cell_steps': sum(tanker.values()), 'patrol_cell_steps': sum(patrol.values()),
                     'tanker_max_on_one_cell': max(tanker.values(), default=0),
                     'tanker_cells_at_or_over_jam': sum(1 for v in tanker.values() if v >= board.jammed_threshold),
                     'tanker_cells_at_or_over_busy': sum(1 for v in tanker.values() if v >= board.busy_threshold),
                     'busy_cells': sum(1 for s in roads.values() if s == 1),
                     'jam_cells': sum(1 for s in roads.values() if s == 2),
                     'busy_cells_noT': sum(1 for s in roads_noT.values() if s == 1),
                     'jam_cells_noT': sum(1 for s in roads_noT.values() if s == 2),
                     'cells_relieved': sum(1 for p, s in roads.items() if roads_noT[p] < s),
                     'static_patrol_steps_saved': saving})
        hist_all.append(result.traffic)
        hist_patrol.append(patrol)
    return rows


def ghost(board, days):
    """Replay the same commands while the tanker adds no traffic."""
    agents = [a.copy() for a in days[0]['agents']]
    patrols = patrol_ids(agents)
    history, freed, servings = [], [], 0
    for d in days:
        roads = next_roads(board, history)
        try:
            result = simulate_day(board, agents, roads, d['actions'], d['steps'], capture=True)
        except InvalidPlan as error:
            return {'valid': False, 'failed_day': d['day'], 'reason': str(error), 'freed_before_failure': freed}
        if result.servings != d['servings']:
            return {'valid': False, 'failed_day': d['day'], 'reason': 'servings changed',
                    'freed_before_failure': freed}
        actual = sum(move_times(board, d['agents'][i], d['actions'][i], d['roads'])[0] for i in patrols)
        now = sum(move_times(board, agents[i], d['actions'][i], roads)[0] for i in patrols)
        freed.append(actual - now)
        servings += result.servings
        per_agent = agent_traffic(board, result, d['steps'])
        history.append(sum((per_agent[i] for i in patrols), Counter()))
        agents = result.agents
    return {'valid': True, 'freed_patrol_steps_by_day': freed, 'freed_total': sum(freed), 'servings': servings}


def main():
    out = {}
    print('map plan | tanker road cell-steps (share of all) | cells relieved (cell-days) | busy/jam cell-days -> noT | '
          'static patrol-steps saved | ghost replay')
    for q in MAPS:
        out[q] = {}
        for name, loader in (('live', load_live), ('offline', load_offline)):
            board, days, _, _ = loader(q)
            rows = analyse(board, days)
            g = ghost(board, days)
            out[q][name] = {'days': rows, 'ghost': g}
            t = sum(r['tanker_cell_steps'] for r in rows)
            p = sum(r['patrol_cell_steps'] for r in rows)
            print(q, name, '|', t, f'({t / (t + p):.1%})', '|', sum(r['cells_relieved'] for r in rows), '|',
                  sum(r['busy_cells'] for r in rows), sum(r['jam_cells'] for r in rows), '->',
                  sum(r['busy_cells_noT'] for r in rows), sum(r['jam_cells_noT'] for r in rows), '|',
                  sum(r['static_patrol_steps_saved'] for r in rows), '|',
                  g.get('freed_total') if g['valid'] else f"invalid at day {g['failed_day']}: {g['reason']}")
    (OUT / 'tanker_traffic.json').write_text(json.dumps(out, indent=1) + '\n')


if __name__ == '__main__':
    main()
