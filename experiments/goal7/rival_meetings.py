"""Refuel meetings per team from live replay frames (19/11): who waited for whom at the meeting cell, fuel before,
meeting at a shop, and refuels per tanker-day. A meeting = patrol fuel jumps to the tank limit."""
import json, sys, statistics as st
d = json.load(open(sys.argv[1])); teams = sys.argv[2].split(',')
c = d['map_config']; L = c['fuelLimits']; spots = {s['pos'] for s in c['spots']}
for tid in teams:
    pw, tw, before, at_shop, n, days = [], [], [], 0, 0, 0
    for day in d['replay']['days']:
        tm = next(t for t in day['teams'] if t['team_id'] == tid); fr = tm['frames']; days += 1
        tk = [i for i, a in enumerate(fr[0]['agents']) if a['type'] == 'refuel']
        for k in range(1, len(fr)):
            for i, a in enumerate(fr[k]['agents']):
                a0 = fr[k-1]['agents'][i]
                if a['type'] != 'patrol' or not (a['fuel'] == L and a0['fuel'] < L):
                    continue
                cell = a['cell']; n += 1; before.append(a0['fuel'] / L); at_shop += cell in spots
                p = 0
                while k - 1 - p >= 0 and fr[k-1-p]['agents'][i]['cell'] == cell:
                    p += 1
                j = min(tk, key=lambda j: 0 if fr[k]['agents'][j]['cell'] == cell else 1)
                q = 0
                while k - 1 - q >= 0 and fr[k-1-q]['agents'][j]['cell'] == cell:
                    q += 1
                pw.append(p); tw.append(q)
    if not n:
        print(f"  {tid:7s} no meetings"); continue
    print(f"  {tid:7s} meetings {n} ({n/days:.1f}/day) | patrol waited at meeting: mean {st.mean(pw):.1f} steps, "
          f">=5 steps {sum(x>=5 for x in pw)} | tanker waited: mean {st.mean(tw):.1f} | fuel before {st.mean(before):.0%} | "
          f"at a shop {at_shop/n:.0%}")
