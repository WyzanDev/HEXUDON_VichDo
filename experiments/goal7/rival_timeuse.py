"""Patrol time-use breakdown per team from live replays (19/11): collect / move / idle / zero-fuel-idle steps,
visits, servings per visit, refuels, end-of-day min fuel. Usage: python rival_timeuse.py <replay.json> [teams,...]"""
import json, sys
from collections import defaultdict

def analyse(path, only=None):
    d = json.load(open(path))
    out = {}
    for day in d['replay']['days']:
        for tm in day['teams']:
            tid = tm['team_id']
            if only and tid not in only: continue
            s = out.setdefault(tid, defaultdict(float))
            fr = tm['frames']
            pk = [i for i, a in enumerate(fr[0]['agents']) if a['type'] == 'patrol']
            s['servings'] += tm['servings']; s['types'] += tm['types']
            s['refuels'] += len(tm['refuel_events']) if isinstance(tm['refuel_events'], list) else tm['refuel_events']
            for k in range(1, len(fr)):
                coll = {e['agent'] for e in fr[k]['collection_events']}
                for i in pk:
                    a0, a1 = fr[k-1]['agents'][i], fr[k]['agents'][i]
                    s['steps'] += 1
                    if i in coll: s['collect'] += 1
                    elif a0['cell'] != a1['cell']: s['move'] += 1
                    elif a0['fuel'] == 0: s['zero_idle'] += 1
                    else: s['idle'] += 1
                    if i in coll and (k == 1 or i not in {e['agent'] for e in fr[k-1]['collection_events']} or fr[k-1]['agents'][i]['cell'] != a1['cell']):
                        s['visits'] += 1
            last = fr[-1]['agents']
            s['end_fuel_sum'] += sum(last[i]['fuel'] for i in pk)
            s['end_fuel_min'] += min(last[i]['fuel'] for i in pk)
            s['days'] += 1
    return d['map_config'], out

if __name__ == '__main__':
    cfg, out = analyse(sys.argv[1], sys.argv[2].split(',') if len(sys.argv) > 2 else None)
    for tid, s in sorted(out.items(), key=lambda x: -x[1]['servings']):
        n = s['steps']
        print(f"{tid:7s} serv {s['servings']:4.0f} types {s['types']:3.0f} | collect {s['collect']/n:5.1%} move {s['move']/n:5.1%} "
              f"idle {s['idle']/n:5.1%} zero {s['zero_idle']/n:5.1%} | visits {s['visits']:4.0f} serv/visit {s['servings']/max(1,s['visits']):4.2f} "
              f"refuels {s['refuels']:4.0f} endfuel avg/day {s['end_fuel_sum']/s['days']:6.0f} minfuel avg {s['end_fuel_min']/s['days']:4.0f}")
