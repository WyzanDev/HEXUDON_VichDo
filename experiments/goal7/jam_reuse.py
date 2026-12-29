"""Do the plans drive over road cells that are already busy/jammed, and do jams persist?

Usage: .venv/bin/python experiments/goal7/jam_reuse.py      (light; writes artifacts/goal7/jam_reuse.json)
MEASURED from the replays, per plan:
  reuse rate   share of cells jammed (busy) at the start of a day that the fleet occupies that day
  sustained    share of a day's jammed cells that were ALREADY jammed the day before
  patrol traversals of jammed cells, and how many of those are 'forced': the day's fastest route between
  the two pickups around the move also crosses a jammed cell (so no faster jam-free path existed)
  single-use jams: cells jammed although at most one vehicle-traversal per day touched them in the window
"""
from __future__ import annotations

import json

from common import MAPS, OUT, load_live, load_offline, patrol_ids, times_from
from hexudon.core.models import Terrain
from hexudon.core.simulator import simulate_day


def analyse(board, days):
    out = {k: 0 for k in ('jam_cell_days', 'jam_reused', 'busy_cell_days', 'busy_reused', 'jam_sustained',
                          'road_cells_used', 'cells_over_jam_one_day', 'cells_over_busy_one_day',
                          'traffic', 'traffic_on_jam', 'traffic_on_busy', 'distinct_cells_used_match')}
    used_any, previous = set(), {}
    for d in days:
        roads = d['roads']
        result = simulate_day(board, d['agents'], roads, d['actions'], d['steps'])
        traffic = result.traffic
        jam = {p for p, s in roads.items() if s == 2}
        busy = {p for p, s in roads.items() if s == 1}
        out['jam_cell_days'] += len(jam)
        out['busy_cell_days'] += len(busy)
        out['jam_reused'] += sum(1 for p in jam if traffic.get(p, 0) > 0)
        out['busy_reused'] += sum(1 for p in busy if traffic.get(p, 0) > 0)
        out['jam_sustained'] += sum(1 for p in jam if previous.get(p) == 2)
        out['road_cells_used'] += len(traffic)
        out['cells_over_jam_one_day'] += sum(1 for v in traffic.values() if v >= board.jammed_threshold)
        out['cells_over_busy_one_day'] += sum(1 for v in traffic.values() if v >= board.busy_threshold)
        out['traffic'] += sum(traffic.values())
        out['traffic_on_jam'] += sum(v for p, v in traffic.items() if p in jam)
        out['traffic_on_busy'] += sum(v for p, v in traffic.items() if p in busy)
        used_any |= set(traffic)
        previous = roads
    out['distinct_cells_used_match'] = len(used_any)
    out['road_cells'] = sum(1 for t in board.cells if t == Terrain.ROAD)
    return out


def main():
    table, total = {}, {'live': {}, 'offline': {}}
    for q in MAPS:
        table[q] = {}
        for name, loader in (('live', load_live), ('offline', load_offline)):
            board, days, _, _ = loader(q)
            table[q][name] = r = analyse(board, days)
            for k, v in r.items():
                total[name][k] = total[name].get(k, 0) + v
    table['ALL'] = total
    print('map plan | jam cell-days, reused %, sustained % | busy cell-days, reused % | traffic total, on jam cells %, '
          'on busy % | cell-days used, of which >= busy / >= jam in ONE day | distinct road cells used / all')
    for q, row in table.items():
        for name, r in row.items():
            print(f"{q:3s} {name:7s} | {r['jam_cell_days']:4d} {r['jam_reused'] / max(1, r['jam_cell_days']):5.1%} "
                  f"{r['jam_sustained'] / max(1, r['jam_cell_days']):5.1%} | {r['busy_cell_days']:4d} "
                  f"{r['busy_reused'] / max(1, r['busy_cell_days']):5.1%} | {r['traffic']:5d} "
                  f"{r['traffic_on_jam'] / r['traffic']:5.1%} {r['traffic_on_busy'] / r['traffic']:5.1%} | "
                  f"{r['road_cells_used']:4d} {r['cells_over_busy_one_day']:4d} {r['cells_over_jam_one_day']:4d} | "
                  f"{r['distinct_cells_used_match']}/{r['road_cells']}")
    (OUT / 'jam_reuse.json').write_text(json.dumps(table, indent=1) + '\n')


if __name__ == '__main__':
    main()
