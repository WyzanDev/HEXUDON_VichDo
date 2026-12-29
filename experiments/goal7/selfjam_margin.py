"""How cheaply could we have avoided the jams we created? (live replays, 19/11)
For each day d>=1 and road cell: all-team 2-day load L, our share O. Status with and without our load.
Cells where our load raises the status ('own crossings'): minimal own reduction to drop one level (L - level_bound + 1),
and our patrols' extra steps on that cell at day d because of the crossing. Prints totals per map."""
import json, sys, math
from collections import Counter
d = json.load(open(sys.argv[1])); tid = sys.argv[2]
cfg = d['map_config']; cells = cfg['map']['cells']; W = cfg['map']['width']; P = cfg['players']
busy, jam = cfg['busyThreshold'], cfg['jammedThreshold']
road = lambda p: cells[p // W][p % W] == 1
dur = (1, 2, 4)
def status(load): return 2 if load / P >= jam else 1 if load / P >= busy else 0
occ = []
for day in d['replay']['days']:
    o = {}
    for tm in day['teams']:
        c = Counter(); fr = tm['frames']
        for k in range(len(fr) - 1):
            for a in fr[k]['agents']:
                if road(a['cell']): c[a['cell']] += 1
        o[tm['team_id']] = c
    occ.append(o)
need = lost = own_total = crossings = 0; lost_all_status = 0
for di in range(1, len(occ)):
    prev = occ[max(0, di-2):di]
    allc = Counter(); ours = Counter()
    for o in prev:
        for t, c in o.items(): allc.update(c)
        ours.update(o[tid])
    own_total += sum(occ[di-1][tid].values())
    day = d['replay']['days'][di]
    tm = next(t for t in day['teams'] if t['team_id'] == tid); fr = tm['frames']
    pk = [i for i, a in enumerate(fr[0]['agents']) if a['type'] == 'patrol']
    trav = Counter()
    for k in range(1, len(fr)):
        for i in pk:
            a0, a1 = fr[k-1]['agents'][i], fr[k]['agents'][i]
            if a0['cell'] != a1['cell'] and road(a0['cell']): trav[a0['cell']] += 1
    for p, L in allc.items():
        s_all, s_wo = status(L), status(L - ours[p])
        if s_all > s_wo:
            crossings += 1
            bound = math.ceil((jam if s_all == 2 else busy) * P)
            need += L - bound + 1
            lost += (dur[s_all] - dur[s_all - 1]) * trav[p]
        if s_all > 0: lost_all_status += (dur[s_all] - 1) * trav[p]
print(f"{sys.argv[1].split('_')[-3][:4]:5s} own-crossings {crossings:4d} | own load to remove to undo each by one level {need:5d} "
      f"= {need/own_total:5.1%} of our road load | our patrol steps lost to those crossings {lost:4d} (all busy/jam loss {lost_all_status})")
