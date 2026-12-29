"""R15 S0 mechanism check (19/11): from an R9 replay dump, rebuild the client payload of day d (x_history from the dump),
run R9 and R15 for that day, and compare today's (types, servings) and our road load on R15's tolled cells.
Usage: python s0_toll.py <case_label> <dump.json> <days,comma>  (env CASE_DIR)"""
import json, os, subprocess, sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments/goal7/pvp-workspace'))
from hexudon.models import Agent, Board  # noqa
from hexudon.simulator import simulate_day  # noqa
BIN = {'r9': ROOT / 'deliverables/hexudon-pvp-20261119-h3s-r9/claudesolution/bin/c8_cluster_auto',
       'r15': ROOT / 'deliverables/hexudon-pvp-20261119-h3s-r15/claudesolution/bin/c8_cluster_auto'}
label, dump_file, days = sys.argv[1], sys.argv[2], [int(x) for x in sys.argv[3].split(',')]
case = json.loads((Path(os.environ['CASE_DIR']) / f'{label}.json').read_text()); dump = json.loads(Path(dump_file).read_text())
board = Board.from_json(case['config'])
served = dict(case['config'])
if case.get('served_players') is not None: served['players'] = case['served_players']
def run(args):
    who, d = args
    xh = [{'day': k, 'actions': dump['days'][k]['actions'], 'day_data': {'day': k, 'agents': dump['days'][k]['start'],
           'road_condition': dump['days'][k]['roads']}} for k in range(d)]
    obs = {'day': d, 'agents': dump['days'][d]['start'], 'road_condition': dump['days'][d]['roads']}
    payload = {'game_id': label, 'responses': {'config': {'status': 200, 'data': served}, 'day': {'status': 200, 'data': obs}},
               'x_history': xh, 'solver_state': None}
    out = json.loads(subprocess.run([str(BIN[who]), '--time', '999'], input=json.dumps(payload), text=True, capture_output=True, timeout=60).stdout)
    agents = [Agent.from_json(a) for a in dump['days'][d]['start']]; roads = {int(k): v for k, v in dump['days'][d]['roads'].items()}
    r = simulate_day(board, agents, roads, out['actions'], board.day_steps[d])
    return who, d, len(r.brands), r.servings, r.traffic, out['diagnostics'].get('toll')
with ThreadPoolExecutor(2) as pool:
    res = list(pool.map(run, [(w, d) for d in days for w in ('r9', 'r15')]))
for k in range(0, len(res), 2):
    (_, d, t9, s9, tr9, _), (_, _, t15, s15, tr15, info) = res[k], res[k+1]
    cells = set(info['set']) if info else set()
    l9, l15 = sum(tr9[p] for p in cells), sum(tr15[p] for p in cells)
    print(f"{label[:14]} day {d} R9 ({t9},{s9}) R15 ({t15},{s15}) | tolled cells {len(cells)} own load on them R9 {l9} R15 {l15} | guard {info and info['guard']}", flush=True)
