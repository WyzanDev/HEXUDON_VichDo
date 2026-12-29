"""ZHR counterfactuals (stranding round 2, 24/11/2026). Runs the pkg-zhr runtime in process.

mode day (Stage 1): for every day e (not the last) of the R9 dumps where ZHR fires on R9's recorded day-e actions, arm R9 =
  recorded day e, arm ZHR = repair_day(recorded day e); both then play e+1 with plain R9, fixed work (cf_eval.play,
  horizon 1), seeds 20261111/20261112. G5 (seed 20261111 only): day e re-planned by R9 with fixed work (to get its
  continuation), ZHR applied to that plan, then e+1 played three ways: R9 plan + continuation, ZHR + continuation kept,
  ZHR + continuation dropped.
mode chain (Stage 2, not run in Stage 1): from STATES (day rows of a Stage 1 run), horizon 3; the ZHR arm applies
  repair_day to day e and to every planned day e+1..e+3, the incumbent plays plain R9.
summarize: G1-G5 tables per family and per seed (markdown).
Usage: CF_RUNTIME=experiments/goal7/pkg-zhr/runtime .venv/bin/python -I experiments/goal7/cf_strand.py day OUT.jsonl
         [--workers 4] [--families maquy,br12,br18] [--dry]
       ... cf_strand.py chain OUT.jsonl STAGE1.jsonl [--workers 4]
       ... cf_strand.py summarize OUT.jsonl
"""
from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
import multiprocessing
import os
from pathlib import Path
import sys
import time

ROOT = Path('/home/ubuntu/Documents/PROCON')
os.environ.setdefault('CF_RUNTIME', str(ROOT / 'experiments/goal7/pkg-zhr/runtime'))
sys.path.insert(0, str(ROOT / 'experiments/goal7'))
import cf_eval  # noqa: E402  (puts CF_RUNTIME on sys.path)
from hexudon.handoff_repair import LOW, repair_day  # noqa: E402
from hexudon.models import Agent, Board, Kind  # noqa: E402
from hexudon.routing import Router  # noqa: E402
from hexudon.simulator import next_roads, simulate_day  # noqa: E402

RUN = ROOT / 'artifacts/live-maquy-20261119/runs'
SEEDS = (20261111, 20261112)
G5_SEED = 20261111


def dumps(families):
    out = []
    if 'maquy' in families:
        for f in sorted((RUN / 'park-recheck-20261123').glob('x??-20261123/baseline/*.json')):
            out.append(('maquy', f.stem.split('_')[1], 'artifacts/live-maquy-20261119/inputs/' + f.stem, f))
    for fam, inputs in (('br12', 'artifacts/br12-20261116/inputs/'), ('br18', 'artifacts/live-br-20261118/inputs/')):
        if fam in families:
            for f in sorted((RUN / 'park-attribution-20261124').glob(f'{fam}-base/*/arm/*.json')):
                out.append((fam, f.stem.split('_')[1], inputs + f.stem, f))
    return out


def tanker_time(router, ends, p):
    times = []
    for a in ends:
        if a.kind == Kind.REFUEL:
            if a.pos == ends[p].pos:
                times.append(0)
            else:
                r = router.route(a.pos, ends[p].pos)
                times.append(r.time if r else 10 ** 9)
    return min(times) if times else 10 ** 9


def scan(fam, key, label, dump_file):
    """Fired days of one dump with the deterministic mechanism metrics (G1) and the today-key check."""
    case = cf_eval.load_case(label)
    dump = json.loads(Path(dump_file).read_text())
    board = Board.from_json(case['config'])
    history, brands, rows = [], set(), []
    for e, d in enumerate(dump['days']):
        agents = [Agent.from_json(a) for a in d['start']]
        roads = {int(q): v for q, v in d['roads'].items()}
        steps = board.day_steps[e]
        base = simulate_day(board, agents, roads, d['actions'], steps)
        if e + 1 < len(board.day_steps):
            new, info = repair_day(board, agents, roads, steps, d['actions'], board.day_steps[e + 1], collected=brands)
            if info['fired']:
                res = simulate_day(board, agents, roads, new, steps)
                k = lambda r: [len(brands | r.brands), len(r.brands), r.servings]
                r_next = Router(board, next_roads(board, history + [base.traffic + cf_eval.opp(case, e)]))
                z_next = Router(board, next_roads(board, history + [res.traffic + cf_eval.opp(case, e)]))
                mech = []
                for c in info['changes']:
                    p = c['patrol']
                    fuel = res.agents[p].fuel
                    before, after = tanker_time(r_next, base.agents, p), tanker_time(z_next, res.agents, p)
                    mech.append({'patrol': p, 'arm': c['arm'], 'tanker': c['tanker'], 'fuel_r9': base.agents[p].fuel,
                                 'fuel_zhr': fuel, 'dist_r9': before, 'dist_zhr': after,
                                 'ok': fuel >= LOW * board.fuel_limit or after <= 0.5 * before})
                rows.append({'family': fam, 'set': key, 'label': label, 'dump': str(dump_file), 'day': e,
                             'key_r9': k(base), 'key_zhr': k(res), 'same_key': k(base) == k(res),
                             'info': info, 'mech': mech, 'actions_zhr': new})
        history.append(base.traffic + cf_eval.opp(case, e))
        brands |= base.brands
    return rows


def play_job(args):
    kind, row, arm, actions, seed = args
    t0 = time.monotonic()
    r = cf_eval.play((row['label'], row['dump'], row['day'], actions, 1, seed, 1.0, {}))
    return {'kind': kind, 'family': row['family'], 'set': row['set'], 'day': row['day'], 'arm': arm, 'seed': seed,
            'score': r['score'], 'days': r['days'], 'secs': round(time.monotonic() - t0, 1)}


def _play(case, dump, day, agents, roads, actions, history, brands, horizon, seed, continuation=None, zhr=False):
    """cf_eval.play with an optional continuation for day+1 and an optional ZHR post-pass on every planned day."""
    from hexudon.native_routes import use_native_routes
    from hexudon.planning import plan
    board = Board.from_json(case['config'])
    res = simulate_day(board, agents, roads, actions, board.day_steps[day])
    history = history + [res.traffic + cf_eval.opp(case, day)]
    brands = brands | res.brands
    types, servings, rows, fired = len(res.brands), res.servings, [[len(res.brands), res.servings]], 0
    agents = res.agents
    selected = cf_eval.h3s_settings(seed)
    stranded = dead = 0
    for e in range(day + 1, min(len(board.day_steps), day + 1 + horizon)):
        stranded += sum(a.kind == Kind.PATROL and a.fuel < LOW * board.fuel_limit for a in agents)
        roads_e = next_roads(board, history)
        with use_native_routes():
            cand = plan(selected, board, agents, roads_e, board.day_steps[e], day=e, collected_brands=brands,
                        traffic_history=history, continuation=continuation if e == day + 1 else None)
        acts = cand.actions
        if zhr and e + 1 < len(board.day_steps):
            acts, info = repair_day(board, agents, roads_e, board.day_steps[e], acts, board.day_steps[e + 1],
                                    collected=brands)
            fired += bool(info['fired'])
        dead += sum(a.kind == Kind.PATROL and not any(c >= 0 for c in row) for a, row in zip(agents, acts))
        r = simulate_day(board, agents, roads_e, acts, board.day_steps[e])
        types += len(r.brands)
        servings += r.servings
        rows.append([len(r.brands), r.servings])
        brands |= r.brands
        history.append(r.traffic + cf_eval.opp(case, e))
        agents = r.agents
    return {'score': [len(brands), types, servings], 'days': rows, 'stranded': stranded, 'dead': dead,
            'future_fired': fired}


def _state(row):
    case = cf_eval.load_case(row['label'])
    dump = json.loads(Path(row['dump']).read_text())
    board, history, brands = cf_eval.prefix(case, dump, row['day'])
    d = dump['days'][row['day']]
    return case, dump, board, history, brands, [Agent.from_json(a) for a in d['start']], \
        {int(q): v for q, v in d['roads'].items()}


def g5_job(row):
    """Day e re-planned by R9 (fixed work, seed G5_SEED) to get its continuation; ZHR on that plan; e+1 three ways."""
    from hexudon.native_routes import use_native_routes
    from hexudon.planning import plan
    t0 = time.monotonic()
    case, dump, board, history, brands, agents, roads = _state(row)
    e = row['day']
    with use_native_routes():
        p = plan(cf_eval.h3s_settings(G5_SEED), board, agents, roads, board.day_steps[e], day=e,
                 collected_brands=brands, traffic_history=history)
    cont = getattr(p, 'continuation', None)
    new, info = repair_day(board, agents, roads, board.day_steps[e], p.actions, board.day_steps[e + 1],
                           collected=brands)
    out = {'kind': 'g5', 'family': row['family'], 'set': row['set'], 'day': e, 'seed': G5_SEED,
           'has_cont': cont is not None, 'fired': info['fired'], 'arms': {}}
    if info['fired']:
        for arm, acts, c in (('R9cont', p.actions, cont), ('ZHRkeep', new, cont), ('ZHRdrop', new, None)):
            if arm == 'ZHRkeep' and cont is None:
                continue
            out['arms'][arm] = _play(case, dump, e, agents, roads, acts, history, brands, 1, G5_SEED, continuation=c)
    out['secs'] = round(time.monotonic() - t0, 1)
    return out


def chain_job(args):
    row, arm, seed, horizon = args
    case, dump, board, history, brands, agents, roads = _state(row)
    acts = row['actions_zhr'] if arm == 'ZHR' else dump['days'][row['day']]['actions']
    t0 = time.monotonic()
    r = _play(case, dump, row['day'], agents, roads, acts, history, brands, horizon, seed, zhr=(arm == 'ZHR'))
    return {'kind': 'chain', 'family': row['family'], 'set': row['set'], 'day': row['day'], 'arm': arm, 'seed': seed,
            **r, 'secs': round(time.monotonic() - t0, 1)}


def run_jobs(out, jobs, workers):
    t0 = time.monotonic()
    ctx = multiprocessing.get_context('fork')
    with ProcessPoolExecutor(workers, mp_context=ctx) as pool, open(out, 'a') as f:
        futs = {pool.submit(fn, arg): (fn.__name__, arg) for fn, arg in jobs}
        for n, fut in enumerate(as_completed(futs), 1):
            name, arg = futs[fut]
            try:
                row = fut.result()
            except Exception as error:  # noqa: BLE001
                row = {'kind': 'error', 'job': name, 'error': repr(error)[:300]}
            f.write(json.dumps(row) + '\n')
            f.flush()
            print(f"[{n}/{len(jobs)} {time.monotonic() - t0:.0f}s] {row.get('kind')} {row.get('set')} d{row.get('day')} "
                  f"{row.get('arm', '')} s{row.get('seed')} {row.get('score', row.get('arms', {}) and 'g5')} "
                  f"{row.get('secs')} {row.get('error', '')}", flush=True)


def day_mode(out, families, workers, dry, g5=True):
    states = []
    t0 = time.monotonic()
    for fam, key, label, f in dumps(families):
        states += scan(fam, key, label, f)
    with open(out, 'a') as fh:
        for s in states:
            fh.write(json.dumps({'kind': 'state', **s}) + '\n')
    print(len(states), 'fired days, scan', round(time.monotonic() - t0, 1), 's', flush=True)
    for s in states:
        print(s['family'], s['set'], 'd', s['day'], s['same_key'], [(c['patrol'], c['arm'], c['tanker'], c['dist_before'],
              c['dist_after'], c['p_end_fuel']) for c in s['info']['changes']], s['info']['secs'], flush=True)
    if dry:
        return
    jobs = [(g5_job, s) for s in states] if g5 else []
    for s in states:
        recorded = json.loads(Path(s['dump']).read_text())['days'][s['day']]['actions']
        for seed in SEEDS:
            jobs.append((play_job, ('play', s, 'R9', recorded, seed)))
            jobs.append((play_job, ('play', s, 'ZHR', s['actions_zhr'], seed)))
    run_jobs(out, jobs, workers)


def next_triggers(states):
    """For each fired day e: the next day e' > e (not the last) of the same dump where R9's recorded plan leaves a patrol
    at risk; its ZHR arm is repair_day of the recorded day e' (recorded actions when ZHR does not fire there)."""
    from hexudon.handoff_repair import at_risk
    fired = {(s['dump'], s['day']) for s in states}
    extra = {}
    for s in states:
        case = cf_eval.load_case(s['label'])
        dump = json.loads(Path(s['dump']).read_text())
        board = Board.from_json(case['config'])
        for e2 in range(s['day'] + 1, len(board.day_steps) - 1):
            d = dump['days'][e2]
            agents = [Agent.from_json(a) for a in d['start']]
            roads = {int(q): v for q, v in d['roads'].items()}
            res = simulate_day(board, agents, roads, d['actions'], board.day_steps[e2])
            if not at_risk(board, roads, agents, res.agents, board.day_steps[e2 + 1]):
                continue
            if (s['dump'], e2) not in fired and (s['dump'], e2) not in extra:
                _, _, brands = cf_eval.prefix(case, dump, e2)
                new, info = repair_day(board, agents, roads, board.day_steps[e2], d['actions'], board.day_steps[e2 + 1],
                                       collected=brands)
                extra[(s['dump'], e2)] = {**{k: s[k] for k in ('family', 'set', 'label', 'dump')}, 'day': e2,
                                          'actions_zhr': new, 'info': info, 'next_trigger': True}
            break
    return list(extra.values())


def chain_mode(out, stage1, workers, horizon=3):
    rows = [json.loads(x) for x in open(stage1) if x.strip()]
    states = [r for r in rows if r.get('kind') == 'state']
    states = states + next_triggers(states)
    with open(out, 'a') as fh:
        for s in states:
            fh.write(json.dumps({'kind': 'chain_state', **{k: s[k] for k in ('family', 'set', 'day')},
                                 'next_trigger': s.get('next_trigger', False), 'fired_e': s['info']['fired']}) + '\n')
    print(len(states), 'chain states', flush=True)
    jobs = [(chain_job, (s, arm, seed, horizon)) for s in states for seed in SEEDS for arm in ('R9', 'ZHR')]
    run_jobs(out, jobs, workers)


def summarize(path, gates='stage1'):
    rows = [json.loads(x) for x in open(path) if x.strip()]
    states = {(r['family'], r['set'], r['day']): r for r in rows if r.get('kind') == 'state'}
    plays = defaultdict(dict)
    for r in rows:
        if r.get('kind') == 'play':
            plays[(r['family'], r['set'], r['day'])][(r['arm'], r['seed'])] = r
    g5 = {(r['family'], r['set'], r['day']): r for r in rows if r.get('kind') == 'g5'}
    errors = [r for r in rows if r.get('kind') == 'error']
    fams = ('maquy', 'br12', 'br18')
    L = []
    L.append('## Fired days (mean of 2 seeds; deltas ZHR - R9 over (e, e+1))\n')
    L.append('| family | set | day | changes (patrol arm tanker dist r9->zhr fuel) | today key same | G1 ok | '
             'd match types | d types | d servings | seed 11 (t/s) | seed 12 (t/s) |')
    L.append('|---|---|---|---|---|---|---|---|---|---|---|')
    fam_tot = {f: {'n': 0, 'fire': 0, 'mech': 0, 'mt': 0., 'ty': 0., 'sv': 0., 'per_seed': {s: [0, 0, 0] for s in SEEDS},
                   'bad': [], 'missing': 0, 'key_bad': 0} for f in fams}
    for k in sorted(states, key=lambda k: (fams.index(k[0]), k[1], k[2])):
        s, P = states[k], plays.get(k, {})
        T = fam_tot[k[0]]
        T['n'] += 1
        T['fire'] += len(s['mech'])
        T['mech'] += sum(m['ok'] for m in s['mech'])
        T['key_bad'] += not s['same_key']
        d = {}
        for seed in SEEDS:
            a, b = P.get(('R9', seed)), P.get(('ZHR', seed))
            if a and b:
                d[seed] = [y - x for x, y in zip(a['score'], b['score'])]
        ch = '; '.join(f"p{m['patrol']} {m['arm']} t{m['tanker']} {m['dist_r9']}->{m['dist_zhr']} f{m['fuel_r9']}->{m['fuel_zhr']}"
                       for m in s['mech'])
        if len(d) < 2:
            T['missing'] += 1
            L.append(f"| {k[0]} | {k[1]} | {k[2]} | {ch} | {s['same_key']} | {sum(m['ok'] for m in s['mech'])}/{len(s['mech'])} | "
                     f"pending | | | | |")
            continue
        mean = [sum(d[x][i] for x in SEEDS) / 2 for i in range(3)]
        T['mt'] += mean[0]
        T['ty'] += mean[1]
        T['sv'] += mean[2]
        for x in SEEDS:
            for i in range(3):
                T['per_seed'][x][i] += d[x][i]
        if mean[1] <= -2:
            T['bad'].append(f'{k[1]} d{k[2]} ({mean[1]:+.1f})')
        L.append(f"| {k[0]} | {k[1]} | {k[2]} | {ch} | {s['same_key']} | {sum(m['ok'] for m in s['mech'])}/{len(s['mech'])} | "
                 f"{mean[0]:+.1f} | {mean[1]:+.1f} | {mean[2]:+.1f} | {d[SEEDS[0]][1]:+d}/{d[SEEDS[0]][2]:+d} | "
                 f"{d[SEEDS[1]][1]:+d}/{d[SEEDS[1]][2]:+d} |")
    L.append('\n## Per family\n')
    L.append('| family | fired days | firings | G1 mechanism ok | today key differs | d match types | d types | '
             'd servings | seed 11 (mt/t/s) | seed 12 (mt/t/s) | days mean d types <= -2 | pending |')
    L.append('|---|---|---|---|---|---|---|---|---|---|---|---|')
    for f in fams:
        T = fam_tot[f]
        ps = ['/'.join(f'{v:+d}' for v in T['per_seed'][x]) for x in SEEDS]
        rate = f"{T['mech']}/{T['fire']}" + (f" ({100 * T['mech'] / T['fire']:.0f} %)" if T['fire'] else '')
        L.append(f"| {f} | {T['n']} | {T['fire']} | {rate} | {T['key_bad']} | {T['mt']:+.1f} | {T['ty']:+.1f} | "
                 f"{T['sv']:+.1f} | {ps[0]} | {ps[1]} | {', '.join(T['bad']) or '-'} | {T['missing']} |")
    fire = sum(T['fire'] for T in fam_tot.values())
    mech = sum(T['mech'] for T in fam_tot.values())
    M, B12, B18 = fam_tot['maquy'], fam_tot['br12'], fam_tot['br18']
    g1 = fire > 0 and mech >= 0.7 * fire
    g2 = all(T['key_bad'] == 0 and not T['bad'] for T in fam_tot.values())
    if gates == 'mm':  # round 2c pre-registered gates (24/11): G3 types only, G4 servings on the guard families only
        g3 = M['ty'] >= 2
        g4 = all(T['ty'] >= -1 and T['sv'] >= -10 for T in (B12, B18))
    else:
        g3 = M['ty'] >= 2 or (M['ty'] >= 0 and M['sv'] >= 15)
        g4 = B12['ty'] >= -1 and B18['ty'] >= -1 and all(T['sv'] >= -10 for T in fam_tot.values())
    L.append('\n## Gates\n')
    L.append('| gate | condition | value | pass |')
    L.append('|---|---|---|---|')
    L.append(f"| G1 mechanism | >= 70 % of firings: e+1 start >= 15 % tank or tanker time halved (e+1 roads) | "
             f"{mech}/{fire} | {'PASS' if g1 else 'FAIL'} |")
    L.append(f"| G2 no loss | today key identical; no fired day mean d types <= -2 | key diffs "
             f"{sum(T['key_bad'] for T in fam_tot.values())}; bad days "
             f"{'; '.join(x for T in fam_tot.values() for x in T['bad']) or 'none'} | {'PASS' if g2 else 'FAIL'} |")
    L.append(f"| G3 gain | {'Maquy sum d types >= +2' if gates == 'mm' else 'Maquy sum d types >= +2, or >= 0 and sum d servings >= +15'} | {M['ty']:+.1f} types, "
             f"{M['sv']:+.1f} servings | {'PASS' if g3 else 'FAIL'} |")
    L.append(f"| G4 guards | {'BR12, BR18 each sum d types >= -1 and sum d servings >= -10' if gates == 'mm' else 'BR12, BR18 sum d types >= -1; each family sum d servings >= -10'} | BR12 {B12['ty']:+.1f}/"
             f"{B12['sv']:+.1f}, BR18 {B18['ty']:+.1f}/{B18['sv']:+.1f}, Maquy servings {M['sv']:+.1f} | "
             f"{'PASS' if g4 else 'FAIL'} |")
    # G5
    L.append('\n## G5 continuation (seed 20261111, day e re-planned by R9 with fixed work)\n')
    L.append('| family | set | day | R9 plan has continuation | ZHR fires on re-plan | ZHRkeep - R9cont (mt/t/s) | '
             'ZHRdrop - R9cont (mt/t/s) |')
    L.append('|---|---|---|---|---|---|---|')
    g5tot = {f: {'keep': [0, 0, 0], 'drop': [0, 0, 0], 'n': 0} for f in fams}
    for k in sorted(g5, key=lambda k: (fams.index(k[0]), k[1], k[2])):
        r = g5[k]
        base = r['arms'].get('R9cont')
        cells = []
        for arm, name in (('ZHRkeep', 'keep'), ('ZHRdrop', 'drop')):
            x = r['arms'].get(arm) or (r['arms'].get('ZHRdrop') if arm == 'ZHRkeep' and not r['has_cont'] else None)
            if base and x:
                dd = [b - a for a, b in zip(base['score'], x['score'])]
                for i in range(3):
                    g5tot[k[0]][name][i] += dd[i]
                cells.append('/'.join(f'{v:+d}' for v in dd))
            else:
                cells.append('-')
        g5tot[k[0]]['n'] += bool(base)
        L.append(f"| {k[0]} | {k[1]} | {k[2]} | {r['has_cont']} | {r['fired']} | {cells[0]} | {cells[1]} |")
    L.append('\n| family | days with both arms | sum keep (mt/t/s) | sum drop (mt/t/s) |')
    L.append('|---|---|---|---|')
    for f in fams:
        g = g5tot[f]
        L.append(f"| {f} | {g['n']} | {'/'.join(f'{v:+d}' for v in g['keep'])} | {'/'.join(f'{v:+d}' for v in g['drop'])} |")
    if errors:
        L.append(f'\nErrors: {len(errors)}: ' + '; '.join(e['error'][:120] for e in errors[:5]))
    return '\n'.join(L), {'g1': g1, 'g2': g2, 'g3': g3, 'g4': g4}


def summarize_chain(path):
    rows = [json.loads(x) for x in open(path) if x.strip()]
    meta = {(r['family'], r['set'], r['day']): r for r in rows if r.get('kind') == 'chain_state'}
    res = defaultdict(dict)
    for r in rows:
        if r.get('kind') == 'chain':
            res[(r['family'], r['set'], r['day'])][(r['arm'], r['seed'])] = r
    errors = [r for r in rows if r.get('kind') == 'error']
    fams = ('maquy', 'br12', 'br18')
    L = ['## States (horizon 3; mean of 2 seeds; ZHR - R9; score = match types, sum day types e..e+3, sum servings)\n',
         '| family | set | day | next-trigger state | ZHR fires on e | d match types | d day types | d servings | '
         'stranded R9/ZHR | dead R9/ZHR | ZHR future firings | seed 11 (t/s) | seed 12 (t/s) |',
         '|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    T = {f: {'n': 0, 'mt': 0., 'ty': 0., 'sv': 0., 'str': [0, 0], 'dead': [0, 0], 'bad': [], 'missing': 0} for f in fams}
    for k in sorted(meta, key=lambda k: (fams.index(k[0]), k[1], k[2])):
        R_ = res.get(k, {})
        t = T[k[0]]
        t['n'] += 1
        if not all((arm, s) in R_ for arm in ('R9', 'ZHR') for s in SEEDS):
            t['missing'] += 1
            continue
        d = {s: [y - x for x, y in zip(R_[('R9', s)]['score'], R_[('ZHR', s)]['score'])] for s in SEEDS}
        mean = [sum(d[s][i] for s in SEEDS) / 2 for i in range(3)]
        st = [sum(R_[(arm, s)]['stranded'] for s in SEEDS) / 2 for arm in ('R9', 'ZHR')]
        de = [sum(R_[(arm, s)]['dead'] for s in SEEDS) / 2 for arm in ('R9', 'ZHR')]
        ff = sum(R_[('ZHR', s)]['future_fired'] for s in SEEDS) / 2
        t['mt'] += mean[0]; t['ty'] += mean[1]; t['sv'] += mean[2]
        t['str'][0] += st[0]; t['str'][1] += st[1]; t['dead'][0] += de[0]; t['dead'][1] += de[1]
        if mean[1] <= -2:
            t['bad'].append(f'{k[1]} d{k[2]} ({mean[1]:+.1f})')
        L.append(f"| {k[0]} | {k[1]} | {k[2]} | {meta[k]['next_trigger']} | {meta[k]['fired_e']} | {mean[0]:+.1f} | "
                 f"{mean[1]:+.1f} | {mean[2]:+.1f} | {st[0]:.1f}/{st[1]:.1f} | {de[0]:.1f}/{de[1]:.1f} | {ff:.1f} | "
                 f"{d[SEEDS[0]][1]:+d}/{d[SEEDS[0]][2]:+d} | {d[SEEDS[1]][1]:+d}/{d[SEEDS[1]][2]:+d} |")
    L += ['\n## Per family\n', '| family | states | d match types | d day types | d servings | stranded R9/ZHR | '
          'dead R9/ZHR | states mean d types <= -2 | pending |', '|---|---|---|---|---|---|---|---|---|']
    for f in fams:
        t = T[f]
        L.append(f"| {f} | {t['n']} | {t['mt']:+.1f} | {t['ty']:+.1f} | {t['sv']:+.1f} | {t['str'][0]:.1f}/{t['str'][1]:.1f} | "
                 f"{t['dead'][0]:.1f}/{t['dead'][1]:.1f} | {', '.join(t['bad']) or '-'} | {t['missing']} |")
    M, B12, B18 = T['maquy'], T['br12'], T['br18']
    a = M['ty'] >= 2 and not M['bad']
    b = all(t['ty'] >= -1 and not t['bad'] for t in (B12, B18))
    c = all(t['str'][1] <= t['str'][0] for t in T.values()) and M['sv'] >= 0
    L += ['\n## Gates\n', '| gate | condition | value | pass |', '|---|---|---|---|',
          f"| S2-a | Maquy sum d day types >= +2, no state mean <= -2 | {M['ty']:+.1f}; bad {', '.join(M['bad']) or 'none'} | {'PASS' if a else 'FAIL'} |",
          f"| S2-b | BR12, BR18 sum d day types >= -1, no state <= -2 | BR12 {B12['ty']:+.1f}, BR18 {B18['ty']:+.1f}; bad "
          f"{', '.join(B12['bad'] + B18['bad']) or 'none'} | {'PASS' if b else 'FAIL'} |",
          f"| S2-c | stranded patrol-days ZHR <= R9 per family; Maquy sum d servings >= 0 | "
          + '; '.join(f"{f} {T[f]['str'][0]:.1f}/{T[f]['str'][1]:.1f}" for f in fams) + f"; Maquy servings {M['sv']:+.1f} | {'PASS' if c else 'FAIL'} |"]
    if errors:
        L.append(f'\nErrors: {len(errors)}: ' + '; '.join(e['error'][:120] for e in errors[:5]))
    return '\n'.join(L), {'s2a': a, 's2b': b, 's2c': c}


if __name__ == '__main__':
    cmd, args = sys.argv[1], sys.argv[2:]
    workers = int(args[args.index('--workers') + 1]) if '--workers' in args else 4
    if cmd == 'day':
        fams = args[args.index('--families') + 1].split(',') if '--families' in args else ['maquy', 'br12', 'br18']
        day_mode(args[0], fams, workers, '--dry' in args, g5='--no-g5' not in args)
    elif cmd == 'chain':
        chain_mode(args[0], args[1], workers)
    elif cmd == 'summarize':
        text, gates = summarize(args[0], args[args.index('--gates') + 1] if '--gates' in args else 'stage1')
        print(text)
        print(json.dumps(gates))
    elif cmd == 'summarize-chain':
        text, gates = summarize_chain(args[0])
        print(text)
        print(json.dumps(gates))
