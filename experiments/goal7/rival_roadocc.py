"""Split own road occupancy (step-cells on road) by kind (patrol/tanker) and moving/stationary, per day (live, 19/11)."""
import json, sys
from collections import Counter
d = json.load(open(sys.argv[1])); teams = sys.argv[2].split(',')
cells = d['map_config']['map']['cells']; W = d['map_config']['map']['width']
road = lambda p: cells[p // W][p % W] == 1
for tid in teams:
    c = Counter(); days = 0
    for day in d['replay']['days']:
        tm = next(t for t in day['teams'] if t['team_id'] == tid); fr = tm['frames']; days += 1
        for k in range(len(fr) - 1):
            for i, a in enumerate(fr[k]['agents']):
                if not road(a['cell']): continue
                # stationary = same cell at k-1, k and k+1 and no pending move (approximation: cell unchanged around)
                still = fr[k+1]['agents'][i]['cell'] == a['cell'] and (k == 0 or fr[k-1]['agents'][i]['cell'] == a['cell'])
                c[(a['type'], 'still' if still else 'moving')] += 1
    print(f"{tid:6s} road step-cells per day: " + ' '.join(f"{k[0]}-{k[1]} {v/days:6.1f}" for k, v in sorted(c.items())))
