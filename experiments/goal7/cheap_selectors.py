"""How well do cheap selectors pick between the seed S and S+1 day plans? (goal7, 18/11/2026)

For each differing state of ub_multi.jsonl, regenerate both plans (deterministic, fixed work) and score them with
several cheap lookaheads via cf_eval: planner scale x horizon, selector seeds 101, 102 (disjoint from the truth seeds
1-4 used in ub_multi). Stores per-seed diffs and per-arm seconds; analysis is done separately.
Usage: python experiments/goal7/cheap_selectors.py <ub-multi.jsonl> <out.jsonl>
"""
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cf_eval import evaluate  # noqa: E402
from ub_multi import H, MAPS, S, plan_day  # noqa: E402
from concurrent.futures import ProcessPoolExecutor  # noqa: E402
import multiprocessing  # noqa: E402

CONFIGS = [(0.25, 1), (0.25, 2), (1.0, 1)]  # 0.5-2 dropped after state 1: 18.8 s per arm
SEEDS = (101, 102)


def main(src, out):
    labels = {name: label for label, name in MAPS}
    done = set()
    if Path(out).exists():
        done = {(json.loads(l)['map'], json.loads(l)['day']) for l in open(out)}
    ctx = multiprocessing.get_context('fork')
    for line in open(src):
        r = json.loads(line)
        if r['same'] or (r['map'], r['day']) in done:
            continue
        label, dump_file, day = labels[r['map']], H / f"{r['map']}.json", r['day']
        with ProcessPoolExecutor(2, mp_context=ctx) as pool:
            (inc, inc_today), (alt, alt_today) = pool.map(plan_day, [(label, dump_file, day, S), (label, dump_file, day, S + 1)])
        assert [inc_today, alt_today] == r['today'], (r['map'], day, inc_today, alt_today, r['today'])
        rec = {'map': r['map'], 'day': day, 'truth': r['diffs'], 'sel': {}}
        for scale, horizon in CONFIGS:
            t = time.monotonic()
            e = evaluate(label, dump_file, day, alt, horizon=horizon, seeds=SEEDS, scale=scale, incumbent_actions=inc)
            rec['sel'][f'{scale}-{horizon}'] = {
                'diffs': [p['diff'] for p in e['per_seed']],
                'arm_seconds': [p['incumbent']['seconds'] for p in e['per_seed']] + [p['alternative']['seconds'] for p in e['per_seed']],
                'wall': round(time.monotonic() - t, 1)}
        with open(out, 'a') as fh:
            fh.write(json.dumps(rec) + '\n')
        print(r['map'][:20], day, {k: v['diffs'] for k, v in rec['sel'].items()}, flush=True)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
