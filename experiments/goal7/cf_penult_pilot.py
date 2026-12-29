"""Pilot (goal7, 19/11/2026): on the day before the final day, plan a second candidate with seed+1 and pick the one
whose final day (rolled out at reduced scale on forecast roads) is better: key (match types, today+final types,
today+final servings). Scored by cf_eval (horizon 1 = the final day, fixed work, 2 future seeds).
Forecast roads: FORECAST=true uses the true next-day roads (oracle upper bound); default uses own traffic only with the
board's player count (what the solver can know without opponent traffic).
Usage: CF_RUNTIME=<runtime> python experiments/goal7/cf_penult_pilot.py <out.jsonl> <case>=<dump> [...]"""
from concurrent.futures import ProcessPoolExecutor
import json
import multiprocessing
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cf_eval import evaluate, h3s_settings, load_case, opp, prefix  # noqa: E402
from hexudon.models import Agent  # noqa: E402
from hexudon.simulator import next_roads, simulate_day  # noqa: E402

S = 20261108


def candidate(args):
    label, dump_file, seed, day = args
    from hexudon.native_routes import use_native_routes
    from hexudon.planning import plan
    case = load_case(label)
    dump = json.loads(Path(dump_file).read_text())
    board, history, brands = prefix(case, dump, day)
    d = dump['days'][day]
    agents = [Agent.from_json(a) for a in d['start']]
    roads = {int(p): v for p, v in d['roads'].items()}
    with use_native_routes():
        cand = plan(h3s_settings(seed), board, agents, roads, board.day_steps[day], day=day, collected_brands=brands,
                    traffic_history=history)
        r = simulate_day(board, agents, roads, cand.actions, board.day_steps[day])
        if os.environ.get('FORECAST') == 'true':
            hist = history + [r.traffic + opp(case, day)]
        else:  # own traffic only: drop the opponents' share of past days
            own = []
            for k in range(day):
                dk = dump['days'][k]
                own.append(simulate_day(board, [Agent.from_json(a) for a in dk['start']],
                                        {int(p): v for p, v in dk['roads'].items()}, dk['actions'],
                                        board.day_steps[k]).traffic)
            hist = own + [r.traffic]
        cars, got, types_sum, serv_sum = r.agents, brands | r.brands, len(r.brands), r.servings
        for e in range(day + 1, min(len(board.day_steps), day + 1 + int(os.environ.get('RH', 1)))):
            nroads = next_roads(board, hist)
            nxt = plan(h3s_settings(seed, float(os.environ.get('RSCALE', 0.25))), board, cars, nroads, board.day_steps[e],
                       day=e, collected_brands=got, traffic_history=hist)
            f = simulate_day(board, cars, nroads, nxt.actions, board.day_steps[e])
            got, types_sum, serv_sum, cars = got | f.brands, types_sum + len(f.brands), serv_sum + f.servings, f.agents
            hist = hist + [f.traffic]
    key = (len(got), types_sum, serv_sum)
    return {'seed': seed, 'actions': cand.actions, 'today': [len(r.brands), r.servings], 'key': key, 'day': day}


def main(out, pairs):
    ctx = multiprocessing.get_context('fork')
    for pair in pairs:
        label, dump_file = pair.split('=')
        n = len(json.loads(Path(dump_file).read_text())['days'])
        days = [int(x) for x in os.environ['DAYS'].split(',')] if os.environ.get('DAYS') else [n - 2]
        for day in days:
          with ProcessPoolExecutor(2, mp_context=ctx) as pool:
            inc, alt = pool.map(candidate, [(label, dump_file, S, day), (label, dump_file, S + 1, day)])
          pick = 'alt' if alt['key'] > inc['key'] else 'inc'
          rec = {'map': Path(label).name, 'day': inc['day'], 'inc': [inc['today'], inc['key']],
                 'alt': [alt['today'], alt['key']], 'pick': pick}
          if inc['actions'] != alt['actions']:
              e = evaluate(label, dump_file, inc['day'], alt['actions'], horizon=int(os.environ.get('H', 1)),
                           seeds=(1, 2), workers=4, incumbent_actions=inc['actions'])
              rec['diffs'] = [p['diff'] for p in e['per_seed']]  # alt - inc, true roads, full planner
          with open(out, 'a') as fh:
              fh.write(json.dumps(rec) + '\n')
          print(rec, flush=True)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2:])
