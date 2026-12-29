"""Paired-day screen for the goal7 fuel-repair candidates (offline, frozen opponents).

Usage: WORKERS=4 python experiments/goal7/pvp_repair_screen.py [floor_share] [seed,...]
Day set: from the baseline harness runs (`topup-hand-inf`, 4 seeds), every day d whose end leaves a patrol below
25% fuel. "collapse" = next recorded day lost >=4 types against that map's best day of the same length class;
the six collapse days named in PVP_LIMITS.md are always included, plus up to 20 non-collapse controls.
For each day and solver seed: plan day d with and without `fuel_repair` from the recorded start state (27 s,
traffic history None for both arms), then plan day d+1 from each arm's end state on the recorded next-day roads.
Writes artifacts/goal7/repair-screen/<label>.json and prints a summary.
"""
from concurrent.futures import ProcessPoolExecutor
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pvp_probe import CODEX, ROOT, solve  # noqa: E402

OUT = ROOT / 'artifacts/goal7/repair-screen'
SUFFIX = {20261108: '', 20261111: '-s2', 20261112: '-20261112', 20261113: '-20261113'}
COLLAPSE = [('br_luc_huy_vu_m8_rw_03_ma_pi_leng', 20261108, 3), ('br_luc_huy_vu_m8_rw_03_ma_pi_leng', 20261108, 5),
            ('br_luc_huy_vu_m8_rw_03_ma_pi_leng', 20261112, 5), ('br_luc_huy_vu_m8_rw_03_ma_pi_leng', 20261111, 6),
            ('br_luc_huy_vu_m9_rw_02_ha_long_bay', 20261113, 5), ('br_luc_huy_vu_m9_rw_02_ha_long_bay', 20261113, 6)]


def days():
    cases = json.loads((CODEX / 'nine-map-topup-plan.json').read_text())['cases']
    controls = []
    for case in cases:
        for seed, suffix in SUFFIX.items():
            path = ROOT / 'artifacts/goal7/pvp-screen' / f"{case['label']}-topup-hand-inf{suffix}.json"
            rows = json.loads(path.read_text())['rows']
            limit = json.loads(Path(case['path']).read_text())['config']['fuelLimit']
            best = max(len(r['brands']) for r in rows)
            for d in range(len(rows) - 2):  # skip the last planning day (no handoff then)
                low = min(a['fuel'] for a in rows[d]['agents'] if a['kind'] == 0)
                if low < limit // 4 and len(rows[d + 1]['brands']) >= best - 1 \
                        and (case['label'], seed, d) not in COLLAPSE:
                    controls.append((case['label'], seed, d))
    controls = controls[::max(1, len(controls) // 20)][:20]
    return [('collapse', *c) for c in COLLAPSE] + [('control', *c) for c in controls]


def run(item, share, solver_seed):
    group, label, seed, d = item
    import dataclasses  # noqa: F401
    from hexudon.models import Agent, Board, Kind
    from native_router_eval import use_native_routes
    import pvp_probe
    board = Board.from_json(json.loads((CODEX / 'inputs' / f'{label}.json').read_text())['config'])
    rows = json.loads((ROOT / 'artifacts/goal7/pvp-screen' / f'{label}-topup-hand-inf{SUFFIX[seed]}.json')
                      .read_text())['rows']
    row, nxt = rows[d], rows[d + 1]
    agents = [Agent(Kind(a['kind']), a['pos'], a['fuel']) for a in row['start_agents']]
    roads = {int(k): v for k, v in row['roads'].items()}
    next_roads = {int(k): v for k, v in nxt['roads'].items()}
    brands = set().union(*(set(r['brands']) for r in rows[:d]))
    out = {'group': group, 'label': label, 'seed': seed, 'day': d, 'solver_seed': solver_seed}
    with use_native_routes():
        for arm, value in (('base', 0.0), ('repair', share)):
            pvp_probe.EXTRA = {'fuel_repair': value} if value else {}
            plan = pvp_probe.solve(board, agents, roads, d, brands, solver_seed, keep_plan=True)
            pvp_probe.EXTRA = {}
            end = plan.result.agents
            types1, parts1 = len(plan.result.brands), plan.result.servings
            nt, np_, secs = pvp_probe.solve(board, end, next_roads, d + 1, brands | plan.result.brands, solver_seed)
            out[arm] = {'today': [types1, parts1], 'next': [nt, np_], 'seconds': plan.seconds,
                        'end_fuel': [a.fuel for a in end if a.kind == Kind.PATROL],
                        'repair': (plan.diagnostics or {}).get('cover_handoff', {}).get('fuel_repair')}
    return out


def main(argv):
    share = float(argv[0]) if argv else 0.5
    seeds = [int(x) for x in argv[1].split(',')] if len(argv) > 1 else [20261108, 20261111]
    OUT.mkdir(parents=True, exist_ok=True)
    items = days()
    jobs = [(item, s) for item in items for s in seeds]
    with ProcessPoolExecutor(int(os.environ.get('WORKERS', '4'))) as pool:
        futures = [pool.submit(run, item, share, s) for item, s in jobs]
        results = []
        for future in futures:
            try:
                r = future.result()
            except Exception as error:  # keep going; report failures
                print('FAILED', type(error).__name__, error, flush=True)
                continue
            results.append(r)
            b, c = r['base'], r['repair']
            print(f"{r['group']:8} {r['label'][15:28]:13} s{r['seed'] % 100} d{r['day']} ss{r['solver_seed'] % 100} "
                  f"today {b['today']}->{c['today']} next {b['next']}->{c['next']} "
                  f"fuel {b['end_fuel']}->{c['end_fuel']} t {b['seconds']}/{c['seconds']}", flush=True)
            (OUT / f'screen-{share}.json').write_text(json.dumps(results, indent=1))
    for group in ('collapse', 'control'):
        rs = [r for r in results if r['group'] == group]
        if not rs:
            continue
        two = [(r['repair']['today'][0] + r['repair']['next'][0]) - (r['base']['today'][0] + r['base']['next'][0])
               for r in rs]
        parts = [(r['repair']['today'][1] + r['repair']['next'][1]) - (r['base']['today'][1] + r['base']['next'][1])
                 for r in rs]
        base_parts = sum(r['base']['today'][1] + r['base']['next'][1] for r in rs)
        lost_today = sum(r['repair']['today'][0] < r['base']['today'][0] for r in rs)
        print(f'{group}: n={len(rs)} two-day types {sum(two):+d} (mean {sum(two) / len(rs):+.2f}) '
              f'parts {sum(parts):+d} ({100 * sum(parts) / max(1, base_parts):+.1f}%) lost-today {lost_today}')


if __name__ == '__main__':
    main(sys.argv[1:])
