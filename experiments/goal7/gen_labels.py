"""ML-A counterfactual label generation (goal7, 18/11/2026).

For every day-start state (days 1..8) of the available H3S-family dumps, plan the day with seed S and S+1 (fixed
work, in process) and label the pair with cf_eval (horizon 2, future planner seeds 1-2, 2 workers).
Each JSON line stores the two plans' actions, today scores and end states, and the per-seed diffs, so features can
be computed later without re-planning. Resumable.
Usage: python experiments/goal7/gen_labels.py <out.jsonl> [shard shards]
"""
from concurrent.futures import ProcessPoolExecutor
import glob
import json
import multiprocessing
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cf_eval import ROOT, evaluate, h3s_settings, load_case, prefix  # noqa: E402
from hexudon.models import Agent  # noqa: E402
from hexudon.simulator import simulate_day  # noqa: E402

S = 20261111
DUMPS = (sorted(glob.glob(str(ROOT / 'artifacts/live-maquy-20261117/hf/probe-dump/*.json')))
         + sorted(glob.glob(str(ROOT / 'artifacts/live-maquy-20261117/hf/tf5-*-dump/*.json'))))


def case_label(run_label):
    return f'artifacts/br12-20261116/inputs/{run_label}' if run_label.startswith('br12_') else run_label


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
    return {'actions': cand.actions, 'today': [len(brands | r.brands), len(r.brands), r.servings],
            'end': [dict(kind=int(a.kind), pos=a.pos, fuel=a.fuel) for a in r.agents]}


def main(out, shard=0, shards=1):
    done = set()
    for f in glob.glob(str(Path(out).parent / 'labels*.jsonl')):  # resume across all shards
        done |= {(json.loads(l)['dump'], json.loads(l)['day']) for l in open(f)}
    ctx = multiprocessing.get_context('fork')
    for dump_file in DUMPS[shard::shards]:
        run = json.loads(Path(dump_file).read_text())
        label = case_label(run['label'])
        rel = str(Path(dump_file).relative_to(ROOT))
        for day in range(1, min(9, len(run['days']) - 1)):
            if (rel, day) in done:
                continue
            with ProcessPoolExecutor(2, mp_context=ctx) as pool:
                inc, alt = pool.map(plan_day, [(label, dump_file, day, S), (label, dump_file, day, S + 1)])
            rec = {'dump': rel, 'case': label, 'day': day, 'inc': inc, 'alt': alt, 'same': inc['actions'] == alt['actions']}
            if not rec['same']:
                e = evaluate(label, dump_file, day, alt['actions'], horizon=2, seeds=(1, 2), workers=2,
                             incumbent_actions=inc['actions'])
                rec['diffs'] = [p['diff'] for p in e['per_seed']]
            with open(out, 'a') as fh:
                fh.write(json.dumps(rec) + '\n')
            print(rel[-40:], day, inc['today'], alt['today'], rec.get('diffs'), flush=True)


if __name__ == '__main__':
    main(sys.argv[1], *(int(x) for x in sys.argv[2:4]))
