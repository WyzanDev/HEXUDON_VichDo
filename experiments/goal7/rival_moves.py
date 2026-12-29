"""Moves per serving, fuel per move, steps per move, per-patrol servings & refuels (live replays, 19/11)."""
import json, sys
from collections import defaultdict
d = json.load(open(sys.argv[1])); teams = sys.argv[2].split(',')
cells = d['map_config']['map']['cells']; W = d['map_config']['map']['width']
terr = lambda p: cells[p // W][p % W]
for tid in teams:
    mv = fuel = steps_mv = serv = 0; tcount = defaultdict(int); perpatrol = defaultdict(list); refl = defaultdict(int)
    for day in d['replay']['days']:
        tm = next(t for t in day['teams'] if t['team_id'] == tid); fr = tm['frames']
        pk = [i for i, a in enumerate(fr[0]['agents']) if a['type'] == 'patrol']
        cnt = defaultdict(int); since = {i: 0 for i in pk}
        for k in range(1, len(fr)):
            for e in fr[k]['collection_events']: cnt[e['agent']] += 1
            for i in pk:
                a0, a1 = fr[k-1]['agents'][i], fr[k]['agents'][i]
                since[i] += 1
                if a0['cell'] != a1['cell']:
                    mv += 1; steps_mv += since[i]; since[i] = 0; tcount[terr(a0['cell'])] += 1
                    df = a0['fuel'] - a1['fuel']
                    if df > 0: fuel += df
                    elif a1['fuel'] > a0['fuel']: refl[i] += 1
                elif a1['fuel'] > a0['fuel']: refl[i] += 1; since[i] = 0
                elif i in {e['agent'] for e in fr[k]['collection_events']}: since[i] = 0
        serv += tm['servings']
        for i in pk: perpatrol[i].append(cnt[i])
    print(f"{tid:6s} moves/serv {mv/serv:5.2f} fuel/move {fuel/mv:4.2f} steps/move {steps_mv/mv:4.2f} departs-from terrain {dict(sorted(tcount.items()))}")
    print('   per-patrol serv/day', {i: round(sum(v)/len(v), 1) for i, v in perpatrol.items()}, 'refuels/day', {i: round(refl[i]/10, 1) for i in perpatrol})
