"""Print the deliverable-1 tables from artifacts/goal7/per_day.json and save artifacts/goal7/loss_table.json."""
from __future__ import annotations

import json

from common import MAPS, OUT

D = json.loads((OUT / 'per_day.json').read_text())['maps']
KEYS = ['servings', 'move', 'mid_wait', 'tail_wait', 'tail_move', 'sequence_slack', 'road_free', 'road_busy',
        'road_jam', 'jam_excess', 'refuel_meetings', 'fuel_received', 'roads_busy_cells', 'roads_jam_cells',
        'tanker_road_steps', 'tanker_wait_on_road']


def bucket(steps):
    return 'short<=105' if steps <= 105 else 'mid106-140' if steps <= 140 else 'long141-190' if steps <= 190 else 'vlong>190'


def main():
    summary = {'by_map': {}, 'by_bucket': {}, 'by_day_index': {}, 'by_half': {}}
    print('PER DAY  (L = live, O = offline best)')
    print('map day steps | serv L/O gap | move L/O | midwait L/O | tail idle L/O | slack L/O | busy+jam steps L/O | '
          'jam excess L/O | refuel L/O | busy/jam cells L, O | start fuel sum L/O | end fuel sum L/O')
    for q in MAPS:
        for l, o in zip(D[q]['live'], D[q]['offline']):
            gap = o['servings'] - l['servings']
            print(f"{q} {l['day']} {l['steps']:3d} | {l['servings']:3d}/{o['servings']:3d} {gap:+3d} | "
                  f"{l['move']:4d}/{o['move']:4d} | {l['mid_wait']:3d}/{o['mid_wait']:3d} | "
                  f"{l['tail_wait']:3d}/{o['tail_wait']:3d} | {l['sequence_slack']:3d}/{o['sequence_slack']:3d} | "
                  f"{l['road_busy'] + l['road_jam']:3d}/{o['road_busy'] + o['road_jam']:3d} | "
                  f"{l['jam_excess']:3d}/{o['jam_excess']:3d} | {l['refuel_meetings']}/{o['refuel_meetings']} | "
                  f"{l['roads_busy_cells']:2d}/{l['roads_jam_cells']:2d}, {o['roads_busy_cells']:2d}/{o['roads_jam_cells']:2d} | "
                  f"{sum(l['start_fuel'])}/{sum(o['start_fuel'])} | {sum(l['end_fuel'])}/{sum(o['end_fuel'])}")
            for name, key in (('by_map', q), ('by_bucket', bucket(l['steps'])), ('by_day_index', str(l['day'])),
                              ('by_half', 'days0-4' if l['day'] < 5 else 'days5-9')):
                row = summary[name].setdefault(key, {'days': 0, 'patrol_steps': 0, 'gap': 0,
                                                     'live': dict.fromkeys(KEYS, 0), 'offline': dict.fromkeys(KEYS, 0),
                                                     'live_wins': 0, 'offline_wins': 0, 'ties': 0})
                row['days'] += 1
                row['patrol_steps'] += l['patrol_steps']
                row['gap'] += gap
                row['live_wins' if gap < 0 else 'offline_wins' if gap > 0 else 'ties'] += 1
                for k in KEYS:
                    row['live'][k] += l[k]
                    row['offline'][k] += o[k]
    for name in summary:
        print('\n' + name.upper())
        print('key days patrol-steps | serv L/O gap (gap per 1000 patrol-steps) | days O>L / = / L>O | move | '
              'mid wait | tail idle | slack | busy+jam steps | jam excess | refuels | busy cells | jam cells')
        for key, r in summary[name].items():
            l, o = r['live'], r['offline']
            print(f"{key:12s} {r['days']:2d} {r['patrol_steps']:6d} | {l['servings']:4d}/{o['servings']:4d} {r['gap']:+4d} "
                  f"({1000 * r['gap'] / r['patrol_steps']:.1f}) | {r['offline_wins']}/{r['ties']}/{r['live_wins']} | "
                  f"{l['move']}/{o['move']} | {l['mid_wait']}/{o['mid_wait']} | {l['tail_wait']}/{o['tail_wait']} | "
                  f"{l['sequence_slack']}/{o['sequence_slack']} | {l['road_busy'] + l['road_jam']}/{o['road_busy'] + o['road_jam']} | "
                  f"{l['jam_excess']}/{o['jam_excess']} | {l['refuel_meetings']}/{o['refuel_meetings']} | "
                  f"{l['roads_busy_cells']}/{o['roads_busy_cells']} | {l['roads_jam_cells']}/{o['roads_jam_cells']}")
    (OUT / 'loss_table.json').write_text(json.dumps(summary, indent=1) + '\n')


if __name__ == '__main__':
    main()
