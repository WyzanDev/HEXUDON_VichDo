"""Route statistics from maquy_replay DUMP files (per run): patrol wait steps, refuels and patrol fuel before them,
tanker wait share, patrol-step share on roads/mountain, mean distinct shops per patrol-day, day-end fuel."""
import json, sys, glob
from collections import Counter
sys.path.insert(0, '/home/ubuntu/Documents/PROCON/experiments/goal7/pvp-workspace')
from hexudon.models import Agent, Board, Kind
from hexudon.simulator import simulate_day
def stats(path):
    d = json.load(open(path)); board = Board.from_json(d['config'])
    S = Counter()
    for day in d['days']:
        agents = [Agent(Kind(a['kind']), a['pos'], a['fuel']) for a in day['start']]
        roads = {int(k): v for k, v in day['roads'].items()}
        r = simulate_day(board, agents, roads, day['actions'], board.day_steps[day['day']], capture=True)
        fr = r.frames
        for i, (a, cmds) in enumerate(zip(agents, day['actions'])):
            w = sum(-c for c in cmds if c < 0)
            S['tk_wait' if a.kind == 1 else 'pt_wait'] += w
        for k in range(1, len(fr)):
            for i, a in enumerate(fr[k]['agents']):
                b = fr[k - 1]['agents'][i]
                if a['type'] == 'patrol':
                    S['pt_steps'] += 1
                    if a['fuel'] > b['fuel']:
                        S['refuels'] += 1; S['fuel_before'] += b['fuel']
                    if a['fuel'] == 0: S['pt_zero'] += 1
                else:
                    S['tk_steps'] += 1; S['tk_still'] += a['cell'] == b['cell']
        for a in day['end']:
            if a['kind'] == 0: S['end_fuel'] += a['fuel']; S['end_n'] += 1
        S['types'] += day['types']; S['serv'] += day['servings']
    return {'pt_wait%': 100 * S['pt_wait'] / max(1, S['pt_steps']), 'pt_zero%': 100 * S['pt_zero'] / max(1, S['pt_steps']),
            'refuels': S['refuels'], 'fuel_before': S['fuel_before'] / max(1, S['refuels']) / board.fuel_limit,
            'tk_still%': 100 * S['tk_still'] / max(1, S['tk_steps']), 'end_fuel': S['end_fuel'] / max(1, S['end_n']) / board.fuel_limit,
            'TC2': S['types'], 'TC3': S['serv']}
if __name__ == '__main__':
    for p in sorted(sys.argv[1:]):
        s = stats(p); print(p.split('/')[-1][:46].ljust(46), ' '.join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in s.items()))
