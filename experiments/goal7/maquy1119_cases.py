"""Frozen-opponent cases from the 19/11 maquy battle royale (PvP/logs/br_maquy_vu_luc_huybot_huyml_20261119/replays),
our team = huybot (R9). Same format as maquy_cases.py; output artifacts/live-maquy-20261119/inputs/maquy19_<map>.json."""
import glob, json, sys
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / 'pvp-workspace'))
from hexudon.models import Agent, Board
from hexudon.simulator import simulate_day
ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / 'PvP/logs/br_maquy_vu_luc_huybot_huyml_20261119/replays'
OUT = ROOT / 'artifacts/live-maquy-20261119/inputs'; OUT.mkdir(parents=True, exist_ok=True)
US = sys.argv[1] if len(sys.argv) > 1 else 'huybot'
for f in sorted(glob.glob(str(SRC / '*.json'))):
    d = json.load(open(f))
    label = 'maquy19_' + d['game_id'].split('20261119_')[1].split('_', 1)[1]
    config = dict(d['map_config']); teams = [t['team_id'] for t in d['replay']['days'][0]['teams']]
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
            if t['team_id'] == US:
                roles = t['kinds']; own = r
            else:
                opp += r.traffic; others += [{'pos': c.pos, 'kind': int(c.kind)} for c in cars]
        rows.append({'day': di, 'opponents': {str(k): v for k, v in opp.items()}, 'others': others,
                     'roads': day['road_condition'], 'live_servings': own.servings, 'live_types': len(own.brands)})
    detail = d['result']['detail']
    json.dump({'label': label, 'config': config, 'served_players': d['map_config'].get('players'), 'roles': roles,
               'rows': rows, 'live_score': {t: [detail[t]['distinct_types'], detail[t]['cumulative_daily_types'],
                                                detail[t]['total_servings']] for t in detail}},
              open(OUT / f'{label}.json', 'w'))
    print(label, 'roles', roles, 'live', US, [detail[US][k] for k in ('distinct_types', 'cumulative_daily_types', 'total_servings')],
          'vu', [detail['vu'][k] for k in ('distinct_types', 'cumulative_daily_types', 'total_servings')])
