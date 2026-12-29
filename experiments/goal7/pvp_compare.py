"""Per-team behaviour in fetched multi-team matches (read-only).

Usage: python experiments/goal7/pvp_compare.py artifacts/pvp-br-luc-huy-vu-20261116 [team]

For each map and team: fleet (tankers), servings/types per day, patrol steps spent standing (by cause:
out of fuel, on a road cell, elsewhere), steps on road cells weighted by the road state of that day, and
the team's own share of the traffic counted on road cells. Road state 0/1/2 = clear/busy/jammed as served.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

ROAD = 1  # terrain code of a road cell


def analyse(folder: Path):
    config = json.loads((folder / 'config.json').read_text())
    data = json.loads((folder / 'replay.json').read_text())['data']
    cells = [c for row in config['map']['cells'] for c in row]  # row-major, id = y * width + x
    rows = {}
    for day in data['replay']['days']:
        roads = {int(k): v for k, v in day['road_condition'].items()}
        for team in day['teams']:
            r = rows.setdefault(team['team_id'], defaultdict(float))
            r['tankers'] = sum(k == 1 for k in team['kinds'])
            r['servings'] += team['servings']
            r['type_days'] += team['types']
            r[f'types_d{day["day"]}'] = team['types']
            frames = team['frames']
            for prev, cur in zip(frames, frames[1:]):
                for a, b in zip(prev['agents'], cur['agents']):
                    cell = b['cell']
                    on_road = cells[cell] == ROAD
                    if b['type'] == 'patrol':
                        r['patrol_steps'] += 1
                        if on_road:
                            r['patrol_road_steps'] += 1
                            r[f'patrol_road_state{roads.get(cell, 0)}'] += 1
                        if a['cell'] == b['cell']:
                            if a['fuel'] == 0 or b['fuel'] == 0:
                                r['stand_no_fuel'] += 1
                            else:
                                r['stand'] += 1
                    elif on_road:
                        r['tanker_road_steps'] += 1
                    if cells[a['cell']] == ROAD:
                        r['road_stops'] += 1  # traffic contribution: road occupancy at the start of each step
            r['end_fuel_low'] += sum(1 for a in frames[-1]['agents'] if a['type'] == 'patrol' and a['fuel'] < 20)
    final = data['result']['detail']
    return config, rows, final


def main(argv):
    root = Path(argv[0])
    out = {}
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        config, rows, final = analyse(folder)
        name = folder.name.split('_m', 1)[-1]
        print(f'== {name}  players={config["players"]} busy={config["busyThreshold"]} jam={config["jammedThreshold"]} '
              f'steps={config["daySteps"]}')
        for team, r in rows.items():
            f = final[team]
            ps = r['patrol_steps'] or 1
            print(f'  {team:4} tankers={int(r["tankers"])} score=({f["distinct_types"]},{f["cumulative_daily_types"]},'
                  f'{f["total_servings"]}) stand={r["stand"]/ps:.0%} nofuel={r["stand_no_fuel"]/ps:.0%} '
                  f'road={r["patrol_road_steps"]/ps:.0%} [clear/busy/jam {int(r["patrol_road_state0"])}/'
                  f'{int(r["patrol_road_state1"])}/{int(r["patrol_road_state2"])}] road_stops={int(r["road_stops"])} '
                  f'tanker_road={int(r["tanker_road_steps"])} lowfuel_ends={int(r["end_fuel_low"])}')
        out[name] = {team: dict(r) for team, r in rows.items()}
    target = Path('artifacts/goal7/pvp_compare.json')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(out, indent=1))


if __name__ == '__main__':
    main(sys.argv[1:])
