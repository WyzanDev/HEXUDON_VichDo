"""Copy of cf_fuel_ceiling.py with LOW_ONLY (24/11). Ceiling of the handoff-fuel lever (goal7, 19/11/2026): for each day of an H3S dump, plan the day (fixed work,
H3S settings) from the recorded start state, and again with every patrol's start fuel set to full. The difference in
today's types says how many brand-days the day lost to its starting fuel. Positions, roads, history are unchanged.
Usage: python experiments/goal7/cf_fuel_ceiling.py <case_label> <dump.json> [days,comma]"""
from concurrent.futures import ProcessPoolExecutor
import json
import multiprocessing
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cf_eval import h3s_settings, load_case, prefix  # noqa: E402
from hexudon.models import Agent, Kind  # noqa: E402
from hexudon.simulator import simulate_day  # noqa: E402


def job(args):
    label, dump_file, day, full = args
    from hexudon.native_routes import use_native_routes
    from hexudon.planning import plan
    case = load_case(label)
    dump = json.loads(Path(dump_file).read_text())
    board, history, brands = prefix(case, dump, day)
    d = dump['days'][day]
    agents = [Agent.from_json(a) for a in d['start']]
    import os
    if full:
        from dataclasses import replace
        if os.environ.get('UNLIM'):  # no refuelling needed at all: upper bound of any tanker improvement
            board = replace(board, fuel_limit=10**6)
        low = float(os.environ.get('LOW_ONLY', '0') or 0)  # 24/11: refill only patrols starting below low*tank
        for a in agents:
            if a.kind == Kind.PATROL and (not low or a.fuel < low * board.fuel_limit):
                a.fuel = board.fuel_limit
    roads = {int(p): v for p, v in d['roads'].items()}
    with use_native_routes():
        cand = plan(h3s_settings(20261111), board, agents, roads, board.day_steps[day], day=day,
                    collected_brands=brands, traffic_history=history)
    r = simulate_day(board, agents, roads, cand.actions, board.day_steps[day])
    return day, full, len(r.brands), r.servings


def main(label, dump_file, days=None):
    dump = json.loads(Path(dump_file).read_text())
    days = [int(x) for x in days.split(',')] if days else range(len(dump['days']))
    ctx = multiprocessing.get_context('fork')
    with ProcessPoolExecutor(4, mp_context=ctx) as pool:
        out = list(pool.map(job, [(label, dump_file, d, f) for d in days for f in (False, True)]))
    for k in range(0, len(out), 2):
        (day, _, t0, s0), (_, _, t1, s1) = out[k], out[k + 1]
        print(Path(label).name[:22], 'day', day, 'recorded', dump['days'][day]['types'], 'plan', t0, s0,
              'full-fuel', t1, s1, 'gain', t1 - t0, flush=True)


if __name__ == '__main__':
    main(*sys.argv[1:])
