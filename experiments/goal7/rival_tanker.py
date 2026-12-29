"""Tanker operation per team (live replays, 19/11): patrol fuel just before each refuel (share of tank), refuels at
fuel 0, tanker moving share, mean hex distance tanker->nearest patrol, and start-cell centrality of chosen tankers."""
import json, sys, statistics as st
d = json.load(open(sys.argv[1])); teams = sys.argv[2].split(',')
c = d['map_config']; W = c['map']['width']; L = c['fuelLimits']
def cube(p):
    r, q = divmod(p, W); x = q - (r - (r & 1)) // 2; return x, r, -x - r
def dist(a, b):
    (x1, y1, z1), (x2, y2, z2) = cube(a), cube(b); return max(abs(x1 - x2), abs(y1 - y2), abs(z1 - z2))
spots = [s['pos'] for s in c['spots']]
starts = c['agents']
cent = {i: st.mean(dist(p, s) for s in spots) for i, p in enumerate(starts)}
print('  start mean distance to spots:', {i: round(v, 1) for i, v in cent.items()})
for tid in teams:
    before, zero_refuel, tmove, tsteps, gaps = [], 0, 0, 0, []
    kinds = None
    for day in d['replay']['days']:
        tm = next(t for t in day['teams'] if t['team_id'] == tid); fr = tm['frames']; kinds = tm['kinds']
        for k in range(1, len(fr)):
            ag0, ag1 = fr[k-1]['agents'], fr[k]['agents']
            tank = [a['cell'] for a in ag1 if a['type'] == 'refuel']
            pats = [a['cell'] for a in ag1 if a['type'] == 'patrol']
            for i, a in enumerate(ag1):
                if a['type'] == 'refuel':
                    tsteps += 1; tmove += ag0[i]['cell'] != a['cell']
                elif a['fuel'] > ag0[i]['fuel'] and a['fuel'] == L:
                    before.append(ag0[i]['fuel'] / L); zero_refuel += ag0[i]['fuel'] == 0
            if tank and pats:
                gaps.append(st.mean(min(dist(t, p) for p in pats) for t in tank))
    tanks = [i for i, k in enumerate(kinds) if k == 1]
    print(f"  {tid:7s} tankers {tanks} (start dist {[round(cent[i],1) for i in tanks]}) | refuels {len(before)}, "
          f"fuel before refuel median {st.median(before):.0%} mean {st.mean(before):.0%}, at 0: {zero_refuel} | "
          f"tanker moving {tmove/max(1,tsteps):.0%} | tanker->nearest patrol {st.mean(gaps):.1f} hex")
