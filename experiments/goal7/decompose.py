"""Deliverable 2 tables: split the live-vs-offline serving gap by cause from artifacts/goal7/bounds/*.json.

Identity used per day (all terms in servings, T = time-only orienteering value summed over patrols):
    O - L  =  (T_LL - L)            live's same-day shortfall against its own relaxation
            - (T_OO - O)            the offline plan's same-day shortfall
            + (T_OO - T_LL)         value of the day-start state (positions + road statuses)
and T_OO - T_LL is split into roads and positions by averaging both swap orders (Shapley, two factors).
T relaxes fuel, tanker meetings and brand coverage, and ignores what today's route does to tomorrow.
It is exact only where 'exact' is true (mostly days <= 140 steps); elsewhere it is the best route found.
"""
from __future__ import annotations

import json

from common import MAPS, OUT


def bucket(steps):
    return '<=105' if steps <= 105 else '106-140' if steps <= 140 else '141-190' if steps <= 190 else '>190'


def day_terms(entry):
    l, o = entry['live'], entry['offline']
    s = lambda side, key: sum(p[key]['value'] for p in side['patrols'])
    L, O = l['servings'], o['servings']
    T_LL, T_OO, T_LO, T_OL = s(l, 'T_own'), s(o, 'T_own'), s(l, 'T_cross'), s(o, 'T_cross')
    roads = ((T_LO - T_LL) + (T_OO - T_OL)) / 2
    positions = ((T_OO - T_LO) + (T_OL - T_LL)) / 2
    out = {'gap': O - L, 'L': L, 'O': O, 'T_LL': T_LL, 'T_OO': T_OO,
           'live_short': T_LL - L, 'off_short': T_OO - O, 'state': T_OO - T_LL, 'roads': roads,
           'positions': positions, 'clear_L': s(l, 'T_clear') - T_LL, 'clear_O': s(o, 'T_clear') - T_OO,
           'exact_L': all(p['T_own']['exact'] for p in l['patrols']),
           'exact_O': all(p['T_own']['exact'] for p in o['patrols'])}
    for name, side in (('L', l), ('O', o)):
        # Part of the per-patrol shortfall a route needing NO tanker would already close, and the rest.
        no_tanker = sum(max(0, min(p['F_own']['value'], p['T_own']['value']) - p['actual']) for p in side['patrols'])
        out[f'short_no_tanker_{name}'] = no_tanker
        out[f'short_needs_tanker_{name}'] = (sum(p['T_own']['value'] - p['actual'] for p in side['patrols'])
                                             - no_tanker)
        out[f'swap_{name}'] = side['swap']['gain']
        out[f'refine_{name}'] = side['refine']['gain']
        out[f'fuel_bound_below_actual_{name}'] = sum(1 for p in side['patrols'] if p['F_own']['value'] < p['actual'])
        out[f'patrol_days_{name}'] = len(side['patrols'])
    return out


def main():
    keys = ['gap', 'live_short', 'off_short', 'state', 'roads', 'positions', 'clear_L', 'clear_O',
            'short_no_tanker_L', 'short_needs_tanker_L', 'short_no_tanker_O', 'short_needs_tanker_O',
            'swap_L', 'refine_L', 'swap_O', 'refine_O', 'fuel_bound_below_actual_L', 'fuel_bound_below_actual_O',
            'patrol_days_L']
    groups = {'by_map': {}, 'by_bucket': {}, 'by_day': {}, 'all': {}}
    rows = []
    for q in MAPS:
        path = OUT / 'bounds' / f'{q}.json'
        if not path.exists():
            print('missing', q)
            continue
        for entry in json.loads(path.read_text())['days']:
            t = day_terms(entry)
            assert abs(t['gap'] - (t['live_short'] - t['off_short'] + t['state'])) < 1e-9
            assert abs(t['state'] - t['roads'] - t['positions']) < 1e-9
            rows.append({'map': q, 'day': entry['day'], 'steps': entry['steps'], **t})
            for name, key in (('by_map', q), ('by_bucket', bucket(entry['steps'])), ('by_day', entry['day']),
                              ('all', 'all')):
                g = groups[name].setdefault(key, {'days': 0, 'exact_L': 0, 'exact_O': 0, **dict.fromkeys(keys, 0)})
                g['days'] += 1
                g['exact_L'] += t['exact_L']
                g['exact_O'] += t['exact_O']
                for k in keys:
                    g[k] += t[k]
    print('map day steps | L O gap | T_LL T_OO | live_short off_short state (roads, positions) | clear-road room L O | '
          'short w/o tanker L, needs tanker L | swap L/O refine L/O | exact L O')
    for r in rows:
        print(f"{r['map']} {r['day']} {r['steps']:3d} | {r['L']:3d} {r['O']:3d} {r['gap']:+3d} | {r['T_LL']:3d} {r['T_OO']:3d} | "
              f"{r['live_short']:3d} {r['off_short']:3d} {r['state']:+3d} ({r['roads']:+.1f}, {r['positions']:+.1f}) | "
              f"{r['clear_L']:3d} {r['clear_O']:3d} | {r['short_no_tanker_L']:2d} {r['short_needs_tanker_L']:2d} | "
              f"{r['swap_L']}/{r['swap_O']} {r['refine_L']}/{r['refine_O']} | {int(r['exact_L'])} {int(r['exact_O'])}")
    for name, table in groups.items():
        print('\n' + name.upper())
        print('key days(exact L/O) | gap = live_short - off_short + state | state = roads + positions | clear room L/O | '
              'live short: no-tanker / needs tanker | offline short: no-tanker / needs | swap L/O | refine L/O | '
              'patrol-days with fuel-held bound < actual L/O of N')
        for key, g in table.items():
            print(f"{str(key):8s} {g['days']:2d}({g['exact_L']}/{g['exact_O']}) | {g['gap']:+4d} = {g['live_short']:4d} - {g['off_short']:3d} "
                  f"+ {g['state']:+4d} | {g['roads']:+6.1f} {g['positions']:+6.1f} | {g['clear_L']:4d}/{g['clear_O']:4d} | "
                  f"{g['short_no_tanker_L']:3d}/{g['short_needs_tanker_L']:3d} | {g['short_no_tanker_O']:3d}/{g['short_needs_tanker_O']:3d} | "
                  f"{g['swap_L']}/{g['swap_O']} | {g['refine_L']}/{g['refine_O']} | "
                  f"{g['fuel_bound_below_actual_L']}/{g['fuel_bound_below_actual_O']} of {g['patrol_days_L']}")
    (OUT / 'decomposition.json').write_text(json.dumps({'groups': groups, 'rows': rows}, indent=1) + '\n')


if __name__ == '__main__':
    main()
