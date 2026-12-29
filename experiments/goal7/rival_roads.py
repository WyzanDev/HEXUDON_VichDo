"""Road-status use per team (live replays, 19/11): moves departing plain/mountain/road-free/busy/jammed, and the
extra steps paid on busy/jammed roads vs free (per patrol-day)."""
import json, sys
from collections import Counter
d = json.load(open(sys.argv[1])); teams = sys.argv[2].split(',')
cells = d['map_config']['map']['cells']; W = d['map_config']['map']['width']
for tid in teams:
    c = Counter(); pd = 0
    for day in d['replay']['days']:
        rc = {int(k): v for k, v in day['road_condition'].items()}
        tm = next(t for t in day['teams'] if t['team_id'] == tid); fr = tm['frames']
        pk = [i for i, a in enumerate(fr[0]['agents']) if a['type'] == 'patrol']; pd += len(pk)
        for k in range(1, len(fr)):
            for i in pk:
                a0, a1 = fr[k-1]['agents'][i], fr[k]['agents'][i]
                if a0['cell'] != a1['cell']:
                    p = a0['cell']; t = cells[p // W][p % W]
                    c[('plain', 'road', 'mount')[t] + ('' if t != 1 else f"-{rc.get(p,0)}")] += 1
    extra = (c['road-1'] * 1 + c['road-2'] * 3) / pd
    print(f"{tid:6s} per patrol-day: " + ' '.join(f"{k} {v/pd:5.1f}" for k, v in sorted(c.items())) + f" | extra steps on busy/jam {extra:4.1f}")
