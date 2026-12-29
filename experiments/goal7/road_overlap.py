"""How the two plans spread road use over vehicles and days (light; writes artifacts/goal7/road_overlap.json).

MEASURED from the replays, per plan, summed over days 1..9 (day 0 has no history):
  repeat share   share of the day's road ENTRIES (traversals, not cell-steps) made on cells the fleet
                 already occupied during the previous two days (those are the cells that can be busy/jammed)
  entries by number of distinct vehicles using the cell that day (1, 2, 3+)
  window load    for each road cell-day, own occupancy over the two-day window relative to the thresholds
"""
from __future__ import annotations

from collections import Counter
import json

from common import MAPS, OUT, load_live, load_offline
from hexudon.core.models import Terrain
from hexudon.core.simulator import simulate_day


def analyse(board, days):
    out = Counter()
    entered_hist = []
    occupancy_hist = []
    for d in days:
        result = simulate_day(board, d['agents'], d['roads'], d['actions'], d['steps'], capture=True)
        entries = [Counter() for _ in d['agents']]
        for i in range(len(d['agents'])):
            previous = None
            for step in range(d['steps']):
                cell = result.frames[step]['agents'][i]['cell']
                if cell != previous and board.cells[cell] == Terrain.ROAD:
                    entries[i][cell] += 1
                previous = cell
        total = sum(entries, Counter())
        if d['day'] >= 1:
            recent = set().union(*(set(c) for c in occupancy_hist[-2:]))
            out['entries'] += sum(total.values())
            out['entries_on_recent'] += sum(v for p, v in total.items() if p in recent)
            out['entries_on_jam'] += sum(v for p, v in total.items() if d['roads'][p] == 2)
            out['entries_on_busy'] += sum(v for p, v in total.items() if d['roads'][p] == 1)
            for p in total:
                vehicles = sum(1 for c in entries if c[p])
                out[f'cells_{min(vehicles, 3)}veh'] += 1
            window = sum(occupancy_hist[-1:], Counter()) + result.traffic
            for p, v in window.items():
                out['window_cells'] += 1
                out['window_ge_busy'] += v >= board.busy_threshold
                out['window_ge_jam'] += v >= board.jammed_threshold
        occupancy_hist.append(result.traffic)
    return dict(out)


def main():
    table, total = {}, {'live': Counter(), 'offline': Counter()}
    for q in MAPS:
        table[q] = {}
        for name, loader in (('live', load_live), ('offline', load_offline)):
            board, days, _, _ = loader(q)
            table[q][name] = r = analyse(board, days)
            total[name].update(r)
    table['ALL'] = {k: dict(v) for k, v in total.items()}
    print('map plan | road entries | on cells occupied in previous 2 days | on busy | on jammed | '
          'cell-days by vehicles 1/2/3+ | 2-day window cell-days >= busy / >= jam')
    for q, row in table.items():
        for name, r in row.items():
            e = r['entries']
            print(f"{q:3s} {name:7s} | {e:5d} | {r['entries_on_recent'] / e:5.1%} | {r['entries_on_busy'] / e:5.1%} | "
                  f"{r['entries_on_jam'] / e:5.1%} | {r['cells_1veh']}/{r['cells_2veh']}/{r['cells_3veh']} | "
                  f"{r['window_ge_busy'] / r['window_cells']:5.1%} / {r['window_ge_jam'] / r['window_cells']:5.1%}")
    (OUT / 'road_overlap.json').write_text(json.dumps(table, indent=1) + '\n')


if __name__ == '__main__':
    main()
