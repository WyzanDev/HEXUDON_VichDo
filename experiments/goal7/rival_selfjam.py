"""Who made the jams we drive through (live replays, 19/11). Road state of day d = all teams' occupancy of days d-1,d-2
/ players. For each team's moves departing a busy/jammed road cell, share of that cell's 2-day occupancy that the team
itself produced. Also each team's own road occupancy per patrol-day."""
import json, sys
from collections import Counter
d = json.load(open(sys.argv[1])); teams = sys.argv[2].split(',')
cells = d['map_config']['map']['cells']; W = d['map_config']['map']['width']
road = lambda p: cells[p // W][p % W] == 1
occ = []  # per day: {team: Counter(cell)}
for day in d['replay']['days']:
    o = {}
    for tm in day['teams']:
        c = Counter(); fr = tm['frames']
        for k in range(len(fr) - 1):  # simulator counts the cell occupied at the start of each step
            for a in fr[k]['agents']:
                if road(a['cell']): c[a['cell']] += 1
        o[tm['team_id']] = c
    occ.append(o)
for tid in teams:
    share = []; own_occ = 0; pd = 0
    for di, day in enumerate(d['replay']['days']):
        rc = {int(k): v for k, v in day['road_condition'].items()}
        tm = next(t for t in day['teams'] if t['team_id'] == tid); fr = tm['frames']
        pk = [i for i, a in enumerate(fr[0]['agents']) if a['type'] == 'patrol']; pd += len(pk)
        own_occ += sum(occ[di][tid].values())
        if di < 1: continue
        prev = occ[max(0, di-2):di]
        for k in range(1, len(fr)):
            for i in pk:
                a0, a1 = fr[k-1]['agents'][i], fr[k]['agents'][i]
                p = a0['cell']
                if a0['cell'] != a1['cell'] and road(p) and rc.get(p, 0) >= 1:
                    tot = sum(sum(o[t][p] for t in o) for o in prev); mine = sum(o[tid][p] for o in prev)
                    if tot: share.append(mine / tot)
    nt = len(occ[0])
    print(f"{tid:6s} own share of the jam it drives through: {sum(share)/max(1,len(share)):5.1%} (fair share {1/nt:4.1%}, n={len(share)}) | own road occupancy per patrol-day {own_occ/pd:5.1f}")
