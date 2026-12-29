"""Pilot (goal7, 18/11/2026 night): does refuelling earlier (refuel_threshold 0.45, like ban's median 46% at refuel)
beat H3S's 0.25 once the next 2 days are played out? Same day-start state, same planner seed, only the threshold
differs; scored by cf_eval (horizon 2, future seeds 1-2, fixed work). Also reports patrols ending today < 20% fuel
and at 0. Usage: python experiments/goal7/cf_threshold_pilot.py <out.jsonl> [threshold]"""
from concurrent.futures import ProcessPoolExecutor
import json
import multiprocessing
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cf_eval import ROOT, evaluate, h3s_settings, load_case, prefix  # noqa: E402
from hexudon.models import Agent, Kind  # noqa: E402
from hexudon.simulator import simulate_day  # noqa: E402

H = ROOT / 'artifacts/live-maquy-20261117/hf/probe-dump'
MAPS = [('maquy_x04_rare_brand_far', 'maquy_x04_rare_brand_far'),
        ('maquy_x06_mountain_heavy', 'maquy_x06_mountain_heavy'),
        ('artifacts/br12-20261116/inputs/br12_m10_nightmare_mixed_apocalypse_s1', 'br12_m10_nightmare_mixed_apocalypse_s1_001100'),
        ('artifacts/br12-20261116/inputs/br12_m8_rw_03_ma_pi_leng', 'br12_m8_rw_03_ma_pi_leng'),
        ('artifacts/br12-20261116/inputs/br12_m9_rw_01_mekong_delta', 'br12_m9_rw_01_mekong_delta'),
        ('maquy_x09_two_islands', 'maquy_x09_two_islands')]
DAYS = tuple(int(x) for x in __import__('os').environ.get('DAYS', '2,4,6').split(','))
S = 20261111
OPP = float(__import__('os').environ.get('OPP', 0))
DEFER = int(__import__('os').environ.get('DEFER', -1))
STATION = int(__import__('os').environ['STATION']) if __import__('os').environ.get('STATION') else None


def plan_day(args):
    label, dump_file, day, threshold, opp = args
    threshold_raw = threshold
    from hexudon.hybrid import Decoder
    Decoder.opportunistic = opp if threshold >= 0 else 0.0
    if hasattr(Decoder, 'station'):
        Decoder.station = STATION if threshold < 0 else None
    if hasattr(Decoder, 'defer'):
        Decoder.defer = DEFER if threshold < 0 else int(__import__('os').environ.get('DEFER_INC', -1))
        Decoder.defer_floor = float(__import__('os').environ.get('FLOOR', 0))
        Decoder.defer_back = bool(__import__('os').environ.get('BACK'))
    Decoder.station_weight = float(__import__('os').environ.get('STW', 0)) if threshold < 0 else 0.0
    from hexudon.routing import Router
    if hasattr(Router, 'eco_slack'):
        Router.eco_slack = int(__import__('os').environ.get('ECO', -1)) if threshold < 0 else -1
    if hasattr(Decoder, 'handoff_lambda'):
        Decoder.handoff_lambda = float(__import__('os').environ.get('HLAM', 0)) if threshold < 0 else 0.0
    if hasattr(Decoder, 'insert'):
        Decoder.insert = bool(__import__('os').environ.get('INSERT')) and threshold < 0
    threshold = abs(threshold)
    from hexudon.native_routes import use_native_routes
    from hexudon.planning import plan
    case = load_case(label)
    dump = json.loads(Path(dump_file).read_text())
    board, history, brands = prefix(case, dump, day)
    d = dump['days'][day]
    agents = [Agent.from_json(a) for a in d['start']]
    roads = {int(p): v for p, v in d['roads'].items()}
    sel = h3s_settings(S)
    if __import__('os').environ.get('LOOK') and threshold_raw < 0:
        sel.planner['search'].update(lookahead_candidates=int(__import__('os').environ['LOOK']), lookahead_slack=2,
                                     lookahead_horizon=1, lookahead_state_diversity=True)
    if __import__('os').environ.get('TMEET') and threshold_raw < 0:
        sel.planner['search']['truncate_meet'] = True
    sel.planner['refuel_threshold'] = threshold
    with use_native_routes():
        cand = plan(sel, board, agents, roads, board.day_steps[day], day=day, collected_brands=brands,
                    traffic_history=history)
    r = simulate_day(board, agents, roads, cand.actions, board.day_steps[day])
    pat = [i for i, a in enumerate(r.agents) if a.kind == Kind.PATROL]
    return {'actions': cand.actions, 'today': [len(brands | r.brands), len(r.brands), r.servings],
            'end_low': sum(1 for i in pat if r.agents[i].fuel < 0.2 * board.fuel_limit),
            'end_zero': sum(1 for i in pat if r.agents[i].fuel == 0)}


def main(out, threshold=0.45):
    ctx = multiprocessing.get_context('fork')
    import os
    maps = json.loads(os.environ['MAPS']) if os.environ.get('MAPS') else [(l, str(H / f'{n}.json')) for l, n in MAPS]
    for label, dump_file in maps:
        name = Path(dump_file).stem
        for day in DAYS:
            with ProcessPoolExecutor(2, mp_context=ctx) as pool:
                inc, alt = pool.map(plan_day, [(label, dump_file, day, 0.25, 0.0), (label, dump_file, day, threshold, OPP)])
            rec = {'map': name, 'day': day, 'threshold': threshold, 'opp': OPP,
                   'inc': {k: v for k, v in inc.items() if k != 'actions'}, 'alt': {k: v for k, v in alt.items() if k != 'actions'}}
            if inc['actions'] != alt['actions']:
                alt_attrs = json.loads(os.environ['FUTURE_ALT']) if os.environ.get('FUTURE_ALT') else None
                inc_attrs = json.loads(os.environ['FUTURE_INC']) if os.environ.get('FUTURE_INC') else None
                e = evaluate(label, dump_file, day, alt['actions'], horizon=2, seeds=(1, 2), workers=4,
                             incumbent_actions=inc['actions'], alt_attrs=alt_attrs, inc_attrs=inc_attrs)
                rec['diffs'] = [p['diff'] for p in e['per_seed']]
            with open(out, 'a') as fh:
                fh.write(json.dumps(rec) + '\n')
            print(name[:22], day, rec['inc'], rec['alt'], rec.get('diffs'), flush=True)


if __name__ == '__main__':
    main(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 0.45)
