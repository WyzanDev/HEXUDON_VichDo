"""How accurate is H3S's next-day road forecast? (goal7 ML step, 18/11/2026)
For every live replay (maquy 4 teams, BR12 5 teams), team huy, day d = 1..D-2:
  truth  = served road states of day d+1
  H3S    = next_roads(inferred_history(own traffic < d, served roads d) + own traffic d), team count true or inferred
  repeat = served road states of day d (tomorrow = today)
  oracle = next_roads(true own + opponent traffic of days d-1, d)   (sanity: should match truth)
Reports cell accuracy, and precision/recall of 'busy or jammed'."""
import glob, json, sys
from collections import Counter
from dataclasses import replace
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'deliverables/hexudon-pvp-20261118-h3s/claudesolution/runtime'))
from hexudon.models import Agent, Board, Terrain
from hexudon.simulator import next_roads, simulate_day
from pvp_solver import inferred_history, road_lower_bound
files = sorted(glob.glob(str(ROOT / 'artifacts/live-maquy-20261117/logs/replays/*.json'))) + sorted(glob.glob(str(ROOT / 'artifacts/br12-20261116/*-replay.json')))
tot = {k: Counter() for k in ('H3S-true-n', 'H3S-inferred-n', 'repeat', 'oracle', 'persist-opp(d-1)', 'own-only')}
rows = []
for f in files:
    d = json.load(open(f)); cfg = dict(d.get('map_config') or d.get('config') or {})
    if 'replay' not in d: continue
    teams = [t['team_id'] if isinstance(t, dict) else t for t in d['teams']]
    if 'huy' not in teams: continue
    cfg['players'] = len(teams); board = Board.from_json(cfg)
    plans = {(a['team_id'], int(a['day'])): (json.loads(a['plan']) if isinstance(a['plan'], str) else a['plan']) for a in d['gactions']['actions']}
    days = d['replay']['days']; own, allt, served, oppt = [], [], [], []
    for di, day in enumerate(days):
        roads = {int(k): v for k, v in day['road_condition'].items()}; served.append(roads)
        tt = Counter(); ot = None
        for t in day['teams']:
            cars = [Agent.from_json({'kind': k, 'pos': a['cell'], 'fuel': a['fuel']}) for k, a in zip(t['kinds'], t['frames'][0]['agents'])]
            r = simulate_day(board, cars, roads, plans.get((t['team_id'], di), [[] for _ in cars]), board.day_steps[di])
            tt += r.traffic
            if t['team_id'] == 'huy': ot = Counter(r.traffic)
        own.append(ot); allt.append(tt); oppt.append(tt - ot)
    nlb = 1
    for di in range(1, len(days) - 1):
        nlb = max(nlb, road_lower_bound(replace(board, players=1), own[:di], served[di]))
        truth = served[di + 1]
        preds = {}
        for name, n in (('H3S-true-n', board.players), ('H3S-inferred-n', nlb)):
            b = replace(board, players=n)
            h = inferred_history(b, own[:di], served[di])
            preds[name] = next_roads(b, [*h, own[di]])
        preds['repeat'] = served[di]
        preds['oracle'] = next_roads(board, allt[:di + 1])
        preds['persist-opp(d-1)'] = next_roads(board, [allt[di - 1], own[di] + oppt[di - 1]])
        preds['own-only'] = next_roads(board, [own[di - 1], own[di]])
        for name, p in preds.items():
            c = tot[name]
            for pos, s in truth.items():
                q = p.get(pos, 0); c['cells'] += 1; c['ok'] += q == s
                c['true_hot'] += s > 0; c['pred_hot'] += q > 0; c['hit_hot'] += (s > 0 and q > 0)
                c['abs_err'] += abs(q - s)
for name, c in tot.items():
    print(f"{name:15s} acc {c['ok']/c['cells']:.3f}  hot recall {c['hit_hot']/max(1,c['true_hot']):.3f}  hot precision {c['hit_hot']/max(1,c['pred_hot']):.3f}  mean |err| {c['abs_err']/c['cells']:.3f}  hot share {c['true_hot']/c['cells']:.3f}")
