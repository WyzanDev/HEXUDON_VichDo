"""Upper bound of the multi-candidate direction (goal7, 18/11/2026).

For each day-start state of an H3S run, plan day d twice in process with fixed work: planner seed S (incumbent) and
S+1 (alternative). Score both with cf_eval (horizon 2, future planner seeds 1..4, common to both arms).
An oracle that picks the better plan using seeds 1-2 is measured on held-out seeds 3-4, so its gain is not inflated
by selecting and measuring on the same noise. Output: one JSON line per state.
Usage: python experiments/goal7/ub_multi.py <out.jsonl>
"""
from concurrent.futures import ProcessPoolExecutor
import json
import multiprocessing
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cf_eval import ROOT, evaluate, h3s_settings, load_case, prefix  # noqa: E402
from hexudon.models import Agent  # noqa: E402
from hexudon.simulator import simulate_day  # noqa: E402

H = ROOT / 'artifacts/live-maquy-20261117/hf/probe-dump'
MAPS = [('artifacts/br12-20261116/inputs/br12_m10_nightmare_mixed_apocalypse_s1@001100', 'br12_m10_nightmare_mixed_apocalypse_s1_001100'),
        ('artifacts/br12-20261116/inputs/br12_m1_q1', 'br12_m1_q1'),
        ('artifacts/br12-20261116/inputs/br12_m8_rw_03_ma_pi_leng', 'br12_m8_rw_03_ma_pi_leng'),
        ('artifacts/br12-20261116/inputs/br12_m9_rw_01_mekong_delta', 'br12_m9_rw_01_mekong_delta'),
        ('maquy_x04_rare_brand_far', 'maquy_x04_rare_brand_far'),
        ('maquy_x06_mountain_heavy', 'maquy_x06_mountain_heavy'),
        ('maquy_x09_two_islands', 'maquy_x09_two_islands'),
        ('maquy_x10_volatile_time', 'maquy_x10_volatile_time')]
DAYS = (1, 3, 5, 7)
S = 20261111


def plan_day(args):
    label, dump_file, day, seed = args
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
    return cand.actions, [len(brands | r.brands), len(r.brands), r.servings]


def main(out):
    done = set()
    if Path(out).exists():
        done = {(json.loads(l)['map'], json.loads(l)['day']) for l in open(out)}
    ctx = multiprocessing.get_context('fork')
    for label, name in MAPS:
        dump_file = H / f'{name}.json'
        for day in DAYS:
            if (name, day) in done:
                continue
            with ProcessPoolExecutor(2, mp_context=ctx) as pool:
                (inc, inc_today), (alt, alt_today) = pool.map(plan_day, [(label, dump_file, day, S), (label, dump_file, day, S + 1)])
            if inc == alt:
                rec = {'map': name, 'day': day, 'same': True, 'today': [inc_today, alt_today]}
            else:
                r = evaluate(label, dump_file, day, alt, horizon=2, seeds=(1, 2, 3, 4), incumbent_actions=inc)
                rec = {'map': name, 'day': day, 'same': False, 'today': [inc_today, alt_today],
                       'diffs': [p['diff'] for p in r['per_seed']]}
            with open(out, 'a') as fh:
                fh.write(json.dumps(rec) + '\n')
            print(rec['map'][:20], day, rec.get('today'), rec.get('diffs'), flush=True)


if __name__ == '__main__':
    main(sys.argv[1])
