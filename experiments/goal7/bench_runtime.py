"""Speed/identity bench (goal7, 19/11): plan given dump days with a package runtime, fixed work (H3S settings as in
cf_eval), print types, servings, seconds and an action hash. Usage: bench_runtime.py <runtime> <case> <dump> <days> [seed]"""
import hashlib, json, sys, time
from collections import Counter
from pathlib import Path
rt, label, dump_file, days = sys.argv[1:5]
seed = int(sys.argv[5]) if len(sys.argv) > 5 else 20261108
sys.path.insert(0, rt)
from hexudon.models import Agent, Board
from hexudon.simulator import simulate_day
from hexudon.native_routes import use_native_routes
from hexudon.planning import plan
from solve import settings
ROOT = Path(__file__).resolve().parents[2]
case = json.loads((ROOT / f'{label}.json').read_text())
dump = json.loads(Path(dump_file).read_text())
board = Board.from_json(case['config'])
s = settings(seed)
s.planner['search'].update(multiplayer_topup=True, topup_floor=0.5, handoff_single_player=False, coverage_repair_rounds=0,
                           refuel_start_cover_steps=0, tie_rollout=True, tie_guard=False)
for day in map(int, days.split(',')):
    history, brands = [], set()
    for k in range(day):
        d = dump['days'][k]
        r = simulate_day(board, [Agent.from_json(a) for a in d['start']], {int(p): v for p, v in d['roads'].items()}, d['actions'], board.day_steps[k])
        history.append(r.traffic + Counter({int(a): b for a, b in case['rows'][k]['opponents'].items()})); brands |= r.brands
    d = dump['days'][day]; agents = [Agent.from_json(a) for a in d['start']]; roads = {int(p): v for p, v in d['roads'].items()}
    t = time.monotonic()
    with use_native_routes():
        c = plan(s, board, agents, roads, board.day_steps[day], day=day, collected_brands=brands, traffic_history=history)
    r = simulate_day(board, agents, roads, c.actions, board.day_steps[day])
    print(day, len(r.brands), r.servings, round(time.monotonic() - t, 1), hashlib.sha1(json.dumps(c.actions).encode()).hexdigest()[:10], flush=True)
