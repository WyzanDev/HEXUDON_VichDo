"""Per-day types / servings / zero-fuel wait steps per team, plus per-patrol zero-fuel steps (live replays, 19/11)."""
import json, sys
from collections import defaultdict
d = json.load(open(sys.argv[1])); teams = sys.argv[2].split(',')
for tid in teams:
    types, serv, zero = [], [], []
    per = defaultdict(int)
    for day in d['replay']['days']:
        tm = next(t for t in day['teams'] if t['team_id'] == tid); fr = tm['frames']
        types.append(tm['types']); serv.append(tm['servings'])
        z = 0
        for k in range(1, len(fr)):
            for i, a in enumerate(fr[k]['agents']):
                a0 = fr[k-1]['agents'][i]
                if a['type'] == 'patrol' and a0['fuel'] == 0 and a0['cell'] == a['cell'] and a['fuel'] == 0:
                    z += 1; per[i] += 1
        zero.append(z)
    print(f"{tid:7s} types {types} sum {sum(types)}")
    print(f"{'':7s} serv  {serv}")
    print(f"{'':7s} zero-fuel wait steps {zero} | by car {dict(per)}")
