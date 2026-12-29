"""Upper bound for action-level meeting retiming: for each zero-fuel stall episode [s, e) of a patrol at cell c that ends
with a refuel, the tanker's previous refuel (any patrol) at (t_prev, x) and its shortest time T from x to c today give the
earliest possible arrival a = max(s, t_prev + T); slack = e - a steps could be returned to the patrol."""
import json, glob, sys
sys.path.insert(0, 'experiments/goal7/pkg-exp-r1/runtime')
from hexudon.models import Agent, Board, Kind
from hexudon.simulator import simulate_day
from hexudon.hybrid import CachedRouter
for d in sys.argv[1:]:
    for f in sorted(glob.glob(d + '/*.json')):
        run = json.load(open(f)); b = Board.from_json(run['config']); tot = dict(episodes=0, stall=0, slack=0, rescued=0)
        for day in run['days']:
            ag = [Agent.from_json(a) for a in day['start']]; roads = {int(k): v for k, v in day['roads'].items()}
            r = simulate_day(b, ag, roads, day['actions'], b.day_steps[day['day']], capture=True); fr = r.frames
            pat = [i for i, a in enumerate(ag) if a.kind == Kind.PATROL]; tk = [i for i, a in enumerate(ag) if a.kind == Kind.REFUEL]
            if not tk: continue
            router = CachedRouter(b, roads)
            refuels = [(n + 1, x['agents'][i]['cell']) for n, (a, x) in enumerate(zip(fr, fr[1:])) for i in pat
                       if x['agents'][i]['fuel'] > a['agents'][i]['fuel']]
            for i in pat:
                n = 0
                while n < len(fr) - 1:
                    if fr[n]['agents'][i]['fuel'] == 0 and fr[n]['agents'][i]['cell'] == fr[n+1]['agents'][i]['cell']:
                        s = n
                        while n < len(fr) - 1 and fr[n]['agents'][i]['fuel'] == 0:
                            n += 1
                        e = n; c = fr[s]['agents'][i]['cell']
                        tot['episodes'] += 1; tot['stall'] += e - s
                        if fr[e]['agents'][i]['fuel'] > 0:
                            tot['rescued'] += 1
                            prev = [(t, x) for t, x in refuels if t < e and not (t == e)]
                            prev = [p for p in prev if p[0] < e and p[1] != c] or [(0, fr[0]['agents'][tk[0]]['cell'])]
                            t_prev, x = max(prev)
                            route = router.route(x, c) if x != c else None
                            T = route.time if route else 0
                            a = max(s, t_prev + T); tot['slack'] += max(0, e - a)
                    n += 1
        print(f.split('/')[-1][:30], tot)
