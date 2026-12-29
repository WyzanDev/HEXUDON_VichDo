"""Build frozen-opponent cases (BR12 input format) from the maquy live replays, for team huy.

config: the served map_config with players set to the real team count (the server config said 1).
rows[d].opponents: the other teams' simulated traffic on day d with the served roads; others: their day-start cars.
"""
import glob, json, sys
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / 'pvp-workspace'))
from hexudon.models import Agent, Board
from hexudon.simulator import simulate_day

ROOT = Path(__file__).resolve().parents[2] / 'artifacts/live-maquy-20261117'
for f in sorted(glob.glob(str(ROOT / 'logs/replays/*.json'))):
    d = json.load(open(f))
    label = 'maquy_' + d['game_id'].split('probe10_')[1]
    config = dict(d['map_config']); teams = [t['team_id'] if isinstance(t, dict) else t for t in d['teams']]
    config['players'] = len(teams)
    board = Board.from_json(config)
    plans = {(a['team_id'], int(a['day'])): (json.loads(a['plan']) if isinstance(a['plan'], str) else a['plan'])
             for a in d['gactions']['actions']}
    rows, roles = [], None
    for di, day in enumerate(d['replay']['days']):
        roads = {int(k): v for k, v in day['road_condition'].items()}
        opp, others, own = Counter(), [], None
        for t in day['teams']:
            cars = [Agent.from_json({'kind': k, 'pos': a['cell'], 'fuel': a['fuel']}) for k, a in zip(t['kinds'], t['frames'][0]['agents'])]
            r = simulate_day(board, cars, roads, plans[(t['team_id'], di)], board.day_steps[di])
            assert r.servings == t['servings'], (label, di, t['team_id'])
            if t['team_id'] == 'huy':
                roles = t['kinds']; own = r
            else:
                opp += r.traffic; others += [{'pos': c.pos, 'kind': int(c.kind)} for c in cars]
        rows.append({'day': di, 'opponents': {str(k): v for k, v in opp.items()}, 'others': others,
                     'roads': day['road_condition'], 'live_servings': own.servings, 'live_types': len(own.brands)})
    detail = d['result']['detail']
    json.dump({'label': label, 'config': config, 'served_players': d['map_config'].get('players'), 'roles': roles,
               'rows': rows, 'live_score': {t: [detail[t]['distinct_types'], detail[t]['cumulative_daily_types'],
                                                detail[t]['total_servings']] for t in detail}},
              open(ROOT / f'inputs/{label}.json', 'w'))
    print(label, roles, {t: v for t, v in detail.items() if t == 'huy'})
