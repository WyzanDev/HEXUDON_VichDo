"""Stage 1 of the AFR test plan (24/11/2026): single-day counterfactual, today's key only.

For each listed day, re-plan the day from the dump's start state with fixed work (as cf_fuel_ceiling.job:
cf_eval.h3s_settings(seed), prefix, native routes) in the pkg-afr runtime, once per configuration. A configuration is a
dict of Decoder class attributes; 'r9' = {'afr_k': 0}. Metrics per (set, day, seed, config) come from day_stats of
runs/tanker-schedule-20261124/probe_meetings.py on the produced actions.
Design/test plan: artifacts/live-maquy-20261119/runs/tanker-schedule-20261124/{DESIGN,TEST_PLAN}.md.

Usage (CF_RUNTIME defaults to experiments/goal7/pkg-afr/runtime):
  python -I experiments/goal7/cf_afr_day.py run OUT.jsonl NAME K[,theta[,maxfill[,edf]]] [--sets x04,..] [--seeds ..]
                                                [--workers 8]     (NAME r9 with K=0 is the R9 arm)
  python -I experiments/goal7/cf_afr_day.py summarize ARM.jsonl R9.jsonl [ARM_NAME]
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor, as_completed
import importlib.util
import json
import multiprocessing
import os
from pathlib import Path
import statistics as st
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault('CF_RUNTIME', str(ROOT / 'experiments/goal7/pkg-afr/runtime'))
RUNTIME = Path(os.environ['CF_RUNTIME']).resolve()
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cf_eval import h3s_settings, load_case, prefix  # noqa: E402  (puts CF_RUNTIME on sys.path)
from hexudon.models import Agent, Kind  # noqa: E402
from hexudon.routing import Router  # noqa: E402
from hexudon.simulator import simulate_day  # noqa: E402

RUN = ROOT / 'artifacts/live-maquy-20261119/runs'
TS = RUN / 'tanker-schedule-20261124'


def _probe():
    saved = sys.argv
    sys.argv = [saved[0], str(RUNTIME)]  # probe_meetings puts argv[1] on sys.path at import
    try:
        spec = importlib.util.spec_from_file_location('probe_meetings', TS / 'probe_meetings.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        sys.argv = saved
    return mod


MAQ = 'artifacts/live-maquy-20261119/inputs/'
BR18 = 'artifacts/live-br-20261118/inputs/'
BR12 = 'artifacts/br12-20261116/inputs/'
PR = RUN / 'park-recheck-20261123'
PA = RUN / 'park-attribution-20261124'
SETS = {
    'x04': (MAQ + 'maquy19_x04_rare_brand_far', PR / 'x04-20261123/baseline/maquy19_x04_rare_brand_far.json', range(10)),
    'x06': (MAQ + 'maquy19_x06_mountain_heavy', PR / 'x06-20261123/baseline/maquy19_x06_mountain_heavy.json', range(10)),
    'x02': (MAQ + 'maquy19_x02_lowfuel_spread', PR / 'x02-20261123/baseline/maquy19_x02_lowfuel_spread.json', range(10)),
    'x09': (MAQ + 'maquy19_x09_two_islands', PR / 'x09-20261123/baseline/maquy19_x09_two_islands.json', range(10)),
    'm2': (BR18 + 'br18_y02_corner_clusters',
           PA / 'br18-base/br18_y02_corner_clusters-20261127/arm/br18_y02_corner_clusters.json', (2, 4, 6)),
    'm10': (BR18 + 'br18_y10_shrinking_days',
            PA / 'br18-base/br18_y10_shrinking_days-20261127/arm/br18_y10_shrinking_days.json', (2, 4, 6)),
    'm7': (BR18 + 'br18_y07_corner_start',
           PA / 'br18-base/br18_y07_corner_start-20261127/arm/br18_y07_corner_start.json', (4, 5, 6, 7)),
    'br12m10': (BR12 + 'br12_m10_nightmare_mixed_apocalypse_s1',
                PA / 'br12-base/br12_m10_nightmare_mixed_apocalypse_s1-20261127/arm/'
                     'br12_m10_nightmare_mixed_apocalypse_s1.json', (1, 3, 5, 7)),
    'mekong': (BR12 + 'br12_m9_rw_01_mekong_delta',
               PA / 'br12-base/br12_m9_rw_01_mekong_delta-20261127/arm/br12_m9_rw_01_mekong_delta.json', (4, 6, 9)),
}
MAQUY = ('x04', 'x06', 'x02', 'x09')
GUARDS = ('m2', 'm10', 'm7', 'br12m10', 'mekong')
SEEDS = (20261111, 20261112)


def parse_config(text):
    """'K[,theta[,maxfill[,edf]]]' -> Decoder attribute dict (same format as HEXUDON_AFR)."""
    parts = [p.strip() for p in str(text).split(',')]
    attrs = {'afr_k': int(parts[0])}
    if len(parts) > 1 and parts[1] not in ('', 'none', 'None'):
        attrs['afr_theta'] = float(parts[1])
    if len(parts) > 2 and parts[2]:
        attrs['afr_maxfill'] = float(parts[2])
    if len(parts) > 3 and parts[3]:
        attrs['afr_edf'] = parts[3].lower() not in ('0', 'off', 'false', 'no')
    return attrs


def plan_day(label, dump_file, day, seed, attrs):
    """Fixed-work re-plan of one recorded day with the given Decoder attributes. Returns (board, d, actions, secs)."""
    from hexudon import hybrid
    from hexudon.native_routes import use_native_routes
    from hexudon.planning import plan
    defaults = {'afr_k': 0, 'afr_theta': None, 'afr_maxfill': 0.6, 'afr_edf': True, 'afr_late': True}
    for name, value in {**defaults, **attrs}.items():
        setattr(hybrid.Decoder, name, value)
    case = load_case(label)
    dump = json.loads(Path(dump_file).read_text())
    board, history, brands = prefix(case, dump, day)
    d = dump['days'][day]
    agents = [Agent.from_json(a) for a in d['start']]
    roads = {int(p): v for p, v in d['roads'].items()}
    t0 = time.monotonic()
    with use_native_routes():
        cand = plan(h3s_settings(seed), board, agents, roads, board.day_steps[day], day=day,
                    collected_brands=brands, traffic_history=history)
    secs = time.monotonic() - t0
    return board, d, agents, roads, cand, secs


def job(label, dump_file, day, seed, attrs):
    board, d, agents, roads, cand, secs = plan_day(label, dump_file, day, seed, attrs)
    steps = board.day_steps[day]
    res = simulate_day(board, agents, roads, cand.actions, steps)
    s = _probe().day_stats(board, {'start': d['start'], 'roads': d['roads'], 'actions': cand.actions}, steps)
    M = s['meet']
    # unreachable at day end: patrol end fuel below the economy fuel to the (nearest) tanker's end cell
    router = Router(board, roads)
    tankers = [res.agents[j].pos for j, a in enumerate(agents) if a.kind == Kind.REFUEL]
    unreachable = 0
    end_fuel = []
    for i, a in enumerate(agents):
        if a.kind != Kind.PATROL:
            continue
        car = res.agents[i]
        end_fuel.append(car.fuel / board.fuel_limit)
        if tankers:
            need = min((0 if car.pos == t else (r.fuel if (r := router.route(car.pos, t, economy=True)) else 10**9))
                       for t in tankers)
            unreachable += car.fuel < need
    return {'day': day, 'seed': seed, 'attrs': attrs, 'types': len(res.brands), 'servings': res.servings,
            'meetings': len(M), 'wait_sum': sum(m['p'] for m in M),
            'tanker_wait_sum': sum(m['q'] for m in M),
            'start_stall': s['waits']['start_stall'], 'stranded_with_work': s['waits'].get('stranded_with_work', 0),
            'fuel_at_fill': [round(m['fuel_before'], 3) for m in M], 'fills_on_shop': sum(m['shop'] for m in M),
            'tanker_move_steps': s['tanker_move_steps'], 'end_min_fuel': round(min(end_fuel), 3) if end_fuel else None,
            'unreachable': unreachable, 'plan_seconds': round(secs, 2),
            'afr_meetings': sum(1 for m in (cand.rendezvous or []) if isinstance(m, dict) and m.get('afr')),
            'actions': cand.actions}


def _work(args):
    name, key, seed, day, attrs = args
    label, dump_file, _ = SETS[key]
    row = job(label, str(dump_file), day, seed, attrs)
    row.update(config=name, set=key)
    return row


def main(label, dump, out_jsonl, days, configs, seeds, workers=8):
    """Library form for one set: configs = {name: attrs}. Appends rows to out_jsonl."""
    key = next((k for k, v in SETS.items() if v[0] == label and str(v[1]) == str(dump)), None)
    if key is None:
        SETS['custom'] = (label, Path(dump), tuple(days))
        key = 'custom'
    return run_jobs(out_jsonl, [(n, key, s, d, a) for n, a in configs.items() for s in seeds for d in days], workers)


def run_jobs(out_jsonl, jobs, workers):
    out = Path(out_jsonl)
    done = set()
    if out.exists():
        for line in out.read_text().splitlines():
            r = json.loads(line)
            done.add((r['config'], r['set'], r['seed'], r['day']))
    todo = [j for j in jobs if (j[0], j[1], j[2], j[3]) not in done]
    # longest-first: Maquy x06/x04 days are the slow ones
    order = {'x06': 0, 'x04': 1, 'x09': 2, 'x02': 3}
    todo.sort(key=lambda j: (order.get(j[1], 9), -j[3]))
    t0 = time.monotonic()
    ctx = multiprocessing.get_context('fork')
    # plan_day sets every AFR Decoder attribute at the start of each job, so worker reuse cannot leak a configuration
    with ProcessPoolExecutor(workers, mp_context=ctx) as pool, out.open('a') as f:
        futs = {pool.submit(_work, j): j for j in todo}
        for n, fut in enumerate(as_completed(futs), 1):
            j = futs[fut]
            try:
                row = fut.result()
            except Exception as error:  # record and continue
                row = {'config': j[0], 'set': j[1], 'seed': j[2], 'day': j[3], 'attrs': j[4], 'error': repr(error)[:300]}
            f.write(json.dumps(row) + '\n')
            f.flush()
            print(f"[{n}/{len(todo)} {time.monotonic() - t0:.0f}s] {row['config']} {row['set']} d{row['day']} "
                  f"s{row['seed']} types {row.get('types')} serv {row.get('servings')} "
                  f"wait {row.get('wait_sum')} meet {row.get('meetings')} afr {row.get('afr_meetings')} "
                  f"{row.get('plan_seconds')}s {row.get('error', '')}", flush=True)
    return round(time.monotonic() - t0, 1)


def _load(path, name=None):
    rows = [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()]
    return {(r['set'], r['seed'], r['day']): r for r in rows if (name is None or r['config'] == name)}


def summarize(arm_jsonl, r9_jsonl, name=None):
    A, B = _load(arm_jsonl, name), _load(r9_jsonl, 'r9')
    keys = sorted(set(A) & set(B))
    errors = [k for k in keys if 'error' in A[k] or 'error' in B[k]]
    keys = [k for k in keys if k not in errors]
    seeds = sorted({k[1] for k in keys})
    nseed = max(1, len(seeds))
    lines = []
    w = lines.append
    w(f'Arm {name or "(all)"} vs r9: {len(keys)} paired (set, seed, day) rows, seeds {seeds}, errors {errors}')
    sets = [s for s in (*MAQUY, *GUARDS) if any(k[0] == s for k in keys)]
    w('')
    w('| Set | days | Δ types (mean of seeds) | Δ servings | meetings R9/AFR | wait/meeting R9/AFR | tanker steps/meeting '
      'R9/AFR | shop share R9/AFR | fuel at fill median R9/AFR | start stall R9/AFR | stranded w/ work R9/AFR | '
      'unreachable R9/AFR | AFR-tagged meetings | median plan s R9/AFR |')
    w('|' + '---|' * 15)
    agg = {}
    for s in sets:
        ks = [k for k in keys if k[0] == s]
        def tot(rows, f):
            return sum(f(r) for r in rows)
        ra, rb = [A[k] for k in ks], [B[k] for k in ks]
        g = {}
        for tag, rows in (('a', ra), ('b', rb)):
            g[tag] = {'types': tot(rows, lambda r: r['types']) / nseed, 'serv': tot(rows, lambda r: r['servings']) / nseed,
                      'meet': tot(rows, lambda r: r['meetings']), 'wait': tot(rows, lambda r: r['wait_sum']),
                      'tsteps': tot(rows, lambda r: r['tanker_move_steps']), 'shop': tot(rows, lambda r: r['fills_on_shop']),
                      'fuel': [x for r in rows for x in r['fuel_at_fill']],
                      'stall': tot(rows, lambda r: r['start_stall']) / nseed,
                      'strand': tot(rows, lambda r: r['stranded_with_work']) / nseed,
                      'unr': tot(rows, lambda r: r['unreachable']) / nseed,
                      'afr': tot(rows, lambda r: r.get('afr_meetings', 0)),
                      'secs': st.median([r['plan_seconds'] for r in rows])}
        agg[s] = g
        a, b = g['a'], g['b']
        def per(x, n):
            return f'{x / n:.2f}' if n else '-'
        def med(v):
            return f'{st.median(v):.2f}' if v else '-'
        w(f"| {s} | {len({k[2] for k in ks})} | {a['types'] - b['types']:+.1f} | {a['serv'] - b['serv']:+.1f} | "
          f"{b['meet']}/{a['meet']} | {per(b['wait'], b['meet'])}/{per(a['wait'], a['meet'])} | "
          f"{per(b['tsteps'], b['meet'])}/{per(a['tsteps'], a['meet'])} | {per(b['shop'], b['meet'])}/{per(a['shop'], a['meet'])} | "
          f"{med(b['fuel'])}/{med(a['fuel'])} | {b['stall']:.1f}/{a['stall']:.1f} | {b['strand']:.1f}/{a['strand']:.1f} | "
          f"{b['unr']:.1f}/{a['unr']:.1f} | {a['afr']} | {b['secs']:.1f}/{a['secs']:.1f} |")
    w('')
    w('Per seed (Σ over days): Δ types / Δ servings')
    for s in sets:
        parts = []
        for seed in seeds:
            ks = [k for k in keys if k[0] == s and k[1] == seed]
            parts.append(f"{seed}: {sum(A[k]['types'] - B[k]['types'] for k in ks):+d} / "
                         f"{sum(A[k]['servings'] - B[k]['servings'] for k in ks):+d}")
        w(f'- {s}: ' + '; '.join(parts))
    # gates
    def ratio(sets_, f):
        num = {t: sum(agg[s][t][f] for s in sets_ if s in agg) for t in 'ab'}
        den = {t: sum(agg[s][t]['meet'] for s in sets_ if s in agg) for t in 'ab'}
        return {t: num[t] / den[t] if den[t] else float('nan') for t in 'ab'}
    w('')
    w('| Gate | Condition | Measured | Pass |')
    w('|---|---|---|---|')
    core = [s for s in ('x04', 'x06') if s in agg]
    wt, ts, sh = ratio(core, 'wait'), ratio(core, 'tsteps'), ratio(core, 'shop')
    g1 = [wt['a'] <= 0.6 * wt['b'], ts['a'] <= 0.75 * ts['b'], sh['a'] >= 0.5]
    w(f"| G1 mechanism (x04+x06) | wait/meeting ≤ 0.6×R9; tanker steps/meeting ≤ 0.75×R9; shop share ≥ 50 % | "
      f"wait {wt['b']:.2f}→{wt['a']:.2f} ({wt['a'] / wt['b']:.2f}×); tanker {ts['b']:.2f}→{ts['a']:.2f} "
      f"({ts['a'] / ts['b']:.2f}×); shop {sh['b']:.0%}→{sh['a']:.0%} | {'PASS' if all(g1) else 'FAIL'} "
      f"({'/'.join('y' if x else 'n' for x in g1)}) |")
    dt = {s: agg[s]['a']['types'] - agg[s]['b']['types'] for s in agg}
    ds = {s: agg[s]['a']['serv'] - agg[s]['b']['serv'] for s in agg}
    gsum = sum(dt[s] for s in GUARDS if s in dt)
    g2 = all(dt[s] >= -1 for s in MAQUY if s in dt) and gsum >= -1 and all(dt[s] > -2 for s in GUARDS if s in dt)
    w(f"| G2 no type loss | each Maquy set Δ ≥ −1; guards Σ ≥ −1, no guard set ≤ −2 | Maquy "
      f"{', '.join(f'{s} {dt[s]:+.1f}' for s in MAQUY if s in dt)}; guards Σ {gsum:+.1f} "
      f"({', '.join(f'{s} {dt[s]:+.1f}' for s in GUARDS if s in dt)}) | {'PASS' if g2 else 'FAIL'} |")
    msum = sum(dt[s] for s in MAQUY if s in dt)
    mserv = sum(ds[s] for s in MAQUY if s in ds)
    g3 = msum >= 3 or ds.get('x04', 0) >= 10
    w(f"| G3 gain | Maquy Σ Δ types ≥ +3 or x04 Σ Δ servings ≥ +10 | Maquy Σ Δ types {msum:+.1f}, "
      f"x04 Δ servings {ds.get('x04', 0):+.1f}, Maquy Σ Δ servings {mserv:+.1f} | {'PASS' if g3 else 'FAIL'} |")
    ua = sum(agg[s]['a']['unr'] for s in MAQUY if s in agg)
    ub = sum(agg[s]['b']['unr'] for s in MAQUY if s in agg)
    w(f"| G4 handoff | unreachable patrols at day end ≤ R9 (Σ Maquy, mean of seeds) | R9 {ub:.1f}, AFR {ua:.1f} | "
      f"{'PASS' if ua <= ub else 'FAIL'} |")
    slow = {s: agg[s]['a']['secs'] / agg[s]['b']['secs'] if agg[s]['b']['secs'] else float('nan') for s in agg}
    g5 = all(v <= 1.3 for v in slow.values())
    w(f"| G5 time | median plan s ≤ 1.3×R9 per set | {', '.join(f'{s} {v:.2f}×' for s, v in slow.items())} | "
      f"{'PASS' if g5 else 'FAIL'} |")
    # consistency: R9 arm seed 20261111 vs cached plans/*_R.json (R9 runtime)
    same, total = 0, 0
    for (s, seed, day), r in B.items():
        if seed != 20261111 or 'actions' not in r:
            continue
        cache = TS / 'plans' / f"{Path(SETS[s][1]).stem}_d{day}_R.json"
        if cache.exists():
            total += 1
            same += json.loads(cache.read_text())['actions'] == r['actions']
    w('')
    w(f'R9 arm (pkg-afr, afr_k=0, seed 20261111) identical to cached R9-runtime plans/*_R.json: {same}/{total}')
    text = '\n'.join(lines)
    print(text)
    return text


if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('run')
    r.add_argument('out')
    r.add_argument('name')
    r.add_argument('config')
    r.add_argument('--sets', default=','.join(SETS))
    r.add_argument('--seeds', default=','.join(map(str, SEEDS)))
    r.add_argument('--workers', type=int, default=8)
    s = sub.add_parser('summarize')
    s.add_argument('arm')
    s.add_argument('r9')
    s.add_argument('name', nargs='?')
    a = p.parse_args()
    if a.cmd == 'run':
        attrs = parse_config(a.config)
        jobs = [(a.name, key, int(seed), day, attrs) for key in a.sets.split(',') for seed in a.seeds.split(',')
                for day in SETS[key][2]]
        print('wall', run_jobs(a.out, jobs, a.workers), 's', flush=True)
    else:
        summarize(a.arm, a.r9, a.name)
