"""Day-start stall per team (live replays): patrol steps at the day start spent stuck (not moved, before first refuel),
low-fuel handoffs (patrol day-end fuel < 15% tank), and day-end mean fuel share. Usage: rival_handoff.py replay.json..."""
import json, sys
for f in sys.argv[1:]:
    d = json.load(open(f)); L = d['map_config']['fuelLimits']; out = []
    teams = [t['team_id'] for t in d['replay']['days'][0]['teams']]
    for tid in teams:
        stall = low = 0; endf = []; n = 0
        for day in d['replay']['days']:
            fr = next(t for t in day['teams'] if t['team_id'] == tid)['frames']
            for i, a in enumerate(fr[0]['agents']):
                if a['type'] != 'patrol': continue
                k = 1
                while k < len(fr) and fr[k]['agents'][i]['cell'] == a['cell'] and fr[k]['agents'][i]['fuel'] <= fr[k-1]['agents'][i]['fuel']:
                    k += 1
                if a['fuel'] < 0.15 * L: stall += k - 1
                e = fr[-1]['agents'][i]['fuel']; endf.append(e / L); low += e < 0.15 * L
        out.append(f"{tid}: stall {stall:4d} low-handoffs {low:2d} endfuel {sum(endf)/len(endf):.0%}")
    print(f.split('_m')[-1][:22].ljust(22), ' | '.join(out))
