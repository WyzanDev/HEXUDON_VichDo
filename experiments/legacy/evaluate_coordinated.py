"""Development benchmark on frozen inputs. No network, training or future rollout."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from hexudon.solvers.coordinated import DEFAULT_SEARCH, plan_day
from hexudon.solvers.greedy import select_kinds
from hexudon.core.models import Board
from hexudon.solvers.planning import SEED_DERIVATION, day_seed, seed_fingerprint
from hexudon.core.records import RunStore
from hexudon.core.simulator import next_roads


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--label', required=True)
    parser.add_argument('--all', action='store_true')
    parser.add_argument('--questions', nargs='*')
    parser.add_argument('--search', type=Path)
    parser.add_argument('--solver', choices=('coordinated', 'hybrid'), default='coordinated')
    parser.add_argument('--seed', type=int, default=20261108)
    args = parser.parse_args()
    solve = plan_day
    if args.solver == 'hybrid':
        from hexudon.solvers.hybrid import plan_day as solve
    if not args.label.replace('-', '').replace('_', '').isalnum():
        parser.error('Invalid label')
    bundle = ROOT / 'artifacts/coordinated-dev' / args.label
    bundle.mkdir(parents=True, exist_ok=False)
    sources = {}
    for path in sorted((ROOT / 'hexudon').glob('*.py')):
        target = bundle / 'source/hexudon' / path.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        sources[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    shutil.copyfile(__file__, bundle / 'evaluate.py')
    search = json.loads(args.search.read_text()) if args.search else {}
    common = json.loads((ROOT / 'benchmarks/comparison-v1/config.json').read_text())
    search = {**DEFAULT_SEARCH, **search}
    common['planner']['search'] = search
    common['coordinated_search_overrides'] = search
    common['seed'] = args.seed
    (bundle / 'config.json').write_text(json.dumps(common, indent=2) + '\n')
    ref = json.loads((ROOT / 'refer/summary.json').read_text())
    targets = {}
    for row in ref['matches']:
        targets[row['game']] = max(targets.get(row['game'], ()), tuple(row['score']))
    catalog = json.loads((ROOT / 'benchmarks/comparison-v1/dataset.json').read_text())
    output = {'label': args.label, 'solver': args.solver, 'seed': args.seed,
              'seed_derivation': SEED_DERIVATION, 'search_overrides': search,
              'source_sha256': sources, 'python': sys.version, 'platform': platform.platform(),
              'PYTHONHASHSEED': os.environ.get('PYTHONHASHSEED'), 'rows': [],
              'mode': 'closed-loop offline, zero opponent contribution, existing input maps only',
              'future_day_rollouts': 0}
    for item in catalog:
        if not args.all and item['game_id'] not in targets:
            continue
        if args.questions and item['question'] not in args.questions:
            continue
        cfg = json.loads((ROOT / 'benchmarks/comparison-v1' / item['input']).read_text())
        b = Board.from_json(cfg)
        kinds = select_kinds(b, common['planner']['refuelers'])
        agents = b.initial_agents(kinds)
        store = RunStore(ROOT / 'runs', item['game_id'], 'coordinated-' + args.label,
                         cfg, mode='offline', planner=common['planner'], provenance={
                             'source_snapshot': str((bundle / 'source').relative_to(ROOT)),
                             'input_sha256': item['sha256']})
        store.data.update({'solver': args.solver + '-dev', 'seed': args.seed,
                           'seed_derivation': SEED_DERIVATION, 'seed_config_sha256': seed_fingerprint(b),
                           'search_overrides': search, 'agent_types': kinds,
                           'source_sha256': sources, 'budget_policy': 'fixed work; no wall-clock cutoff',
                           'future_day_rollouts': 0, 'learned_model': False})
        history, brands, trace = [], set(), []
        for day, steps in enumerate(b.day_steps):
            roads = next_roads(b, history)
            observation = {'day': day, 'agents': [vars(a) for a in agents],
                           'traffics': [{'pos': p, 'status': s} for p, s in sorted(roads.items())], 'others': []}
            start, cpu = time.perf_counter(), time.process_time()
            p = solve(b, agents, roads, steps, seed=day_seed(args.seed, b, day),
                         collected_brands=brands, refuel_threshold=common['planner']['refuel_threshold'],
                         search=search)
            runtime = {'planning_seconds': time.perf_counter() - start,
                       'cpu_seconds': time.process_time() - cpu}
            previous = store.data['final']
            row = store.record(day, observation, p.actions, runtime=runtime, rendezvous=p.rendezvous,
                               prior_brands=brands, prior_types=previous[1], prior_parts=previous[2], resolved=True)
            assert row['result']['parts_today'] == p.result.servings
            assert row['result']['agents'] == [vars(a) for a in p.result.agents]
            row['plan']['day_seed'] = day_seed(args.seed, b, day)
            row['plan']['diagnostics'] = p.diagnostics
            store.flush()
            trace.append({'day': day, 'observation': observation, 'actions': p.actions, 'result': row['result']})
            agents = p.result.agents
            brands.update(p.result.brands)
            history.append(p.result.traffic)
            if len(p.result.brands) < len({s.brand for s in b.spots.values()}):
                print(item['group'], item['question'], 'missing', row['result']['missing_brands'], 'day', day, flush=True)
        semantic = hashlib.sha256(json.dumps(trace, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        store.data['semantic_sha256'] = semantic
        store.finish('finished')
        row = {**item, 'run': str(store.path.relative_to(ROOT)), 'score': store.data['final'],
               'complete_match': store.data['complete_match'], 'semantic_sha256': semantic,
               'timing': store.data['timing'], 'reference_best': targets.get(item['game_id'])}
        if row['reference_best']:
            row['outcome'] = ('wins' if tuple(row['score']) > tuple(row['reference_best']) else
                              'losses' if tuple(row['score']) < tuple(row['reference_best']) else 'ties')
        output['rows'].append(row)
        (bundle / 'summary.json').write_text(json.dumps(output, indent=2) + '\n')
        print(item['group'], item['question'], row['score'], row.get('outcome'),
              'mean', round(row['timing']['planning_seconds']['mean'], 3),
              'max', round(row['timing']['planning_seconds']['max'], 3), flush=True)


if __name__ == '__main__':
    main()
