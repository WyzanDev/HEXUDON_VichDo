"""Per-team route efficiency from live replays (19/11): servings per patrol-day, steps from start to last new shop,
tail steps after last collection, fuel per serving, refuel meetings per patrol-day, shops shared by >=2 own patrols.
Usage: python rival_efficiency.py <replay.json>"""
import json, sys
from collections import defaultdict

d = json.load(open(sys.argv[1]))
res = defaultdict(lambda: defaultdict(float))
for day in d['replay']['days']:
    T = day['steps']
    for tm in day['teams']:
        fr = tm['frames']; s = res[tm['team_id']]
        pk = [i for i, a in enumerate(fr[0]['agents']) if a['type'] == 'patrol']
        last = {i: 0 for i in pk}; per = defaultdict(int); fuel_used = 0; shopvis = defaultdict(set)
        for k in range(1, len(fr)):
            for e in fr[k]['collection_events']:
                last[e['agent']] = k; per[e['agent']] += 1; shopvis[e['pos']].add(e['agent'])
            for i in pk:
                f0, f1 = fr[k-1]['agents'][i]['fuel'], fr[k]['agents'][i]['fuel']
                if f1 < f0: fuel_used += f0 - f1
        s['pd'] += len(pk); s['serv'] += tm['servings']; s['fuel'] += fuel_used
        s['tail'] += sum(T - last[i] for i in pk) / T
        s['refuel'] += tm['refuel_events'] if isinstance(tm['refuel_events'], int) else len(tm['refuel_events'])
        s['shared'] += sum(len(v) for v in shopvis.values() if len(v) >= 2) / max(1, tm['servings'])
        s['days'] += 1
        s['min_per'] += min(per[i] for i in pk); s['max_per'] += max(per[i] for i in pk)
for tid, s in sorted(res.items(), key=lambda x: -x[1]['serv']):
    if not s['serv']: continue
    print(f"{tid:7s} serv {s['serv']:4.0f} | serv/patrol-day {s['serv']/s['pd']:5.2f} (min {s['min_per']/s['days']:4.1f} max {s['max_per']/s['days']:4.1f}) "
          f"| fuel/serv {s['fuel']/s['serv']:5.2f} | tail-after-last-shop {s['tail']/s['days']/ (s['pd']/s['days']):5.1%} "
          f"| refuel/patrol-day {s['refuel']/s['pd']:4.2f} | shared-shop frac {s['shared']/s['days']:4.2f}")
