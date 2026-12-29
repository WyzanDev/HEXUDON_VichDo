"""Evaluate paper-inspired prototypes on the existing frozen game inputs."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import resource
import shutil
import sys
import time

ROOT = next(p for p in Path(__file__).resolve().parents
            if (p / 'benchmarks/comparison-v1/dataset.json').exists())
ARCHIVE = Path(__file__).resolve().parent
SOURCE_ROOT = ARCHIVE / 'source/hexudon' if (ARCHIVE / 'source/hexudon').exists() else ROOT / 'hexudon'
sys.path.insert(0, str(SOURCE_ROOT.parent))

from hexudon.solvers.coordinated import plan_day as coordinated_day
from hexudon.solvers.greedy import select_kinds
from hexudon.core.models import Board
from hexudon.solvers.planning import SEED_DERIVATION, day_seed, seed_fingerprint
from hexudon.core.records import RunStore, save
from hexudon.solvers.research_v3 import DEFAULT_SEARCH, plan_day
from hexudon.core.simulator import next_roads


def total_cpu_seconds():
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    return time.process_time() + children.ru_utime + children.ru_stime


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--label', required=True)
    parser.add_argument('--questions', nargs='*')
    parser.add_argument('--all', action='store_true')
    parser.add_argument('--solver', choices=('research_v3', 'coordinated'), default='research_v3')
    parser.add_argument('--search', type=Path)
    parser.add_argument('--seed', type=int, default=20261108)
    args = parser.parse_args()
    if not args.label.replace('-', '').replace('_', '').isalnum():
        parser.error('Invalid label')
    bundle = ROOT / 'artifacts/research-v3' / args.label
    bundle.mkdir(parents=True, exist_ok=False)
    files = {}
    for path in sorted(SOURCE_ROOT.glob('*.py')):
        target = bundle / 'source/hexudon' / path.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        files[str(target.relative_to(ROOT))] = hashlib.sha256(path.read_bytes()).hexdigest()
    for name in ('requirements-lock.txt', 'requirements.txt', 'pyproject.toml'):
        target = bundle / name
        original = ARCHIVE / name if (ARCHIVE / name).exists() else ROOT / name
        shutil.copyfile(original, target)
        files[str(target.relative_to(ROOT))] = hashlib.sha256(target.read_bytes()).hexdigest()
    shutil.copyfile(__file__, bundle / 'evaluate.py')
    files[str((bundle / 'evaluate.py').relative_to(ROOT))] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    for native_source in sorted((SOURCE_ROOT.parent / 'experiments/native').glob('*.cpp')):
        native_copy = bundle / 'source/experiments/native' / native_source.name
        native_copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(native_source, native_copy)
        files[str(native_copy.relative_to(ROOT))] = hashlib.sha256(native_source.read_bytes()).hexdigest()
    native_source = SOURCE_ROOT.parent / 'hexudon/native/src/route_master.cpp'
    overrides = json.loads(args.search.read_text()) if args.search else {}
    options = {**DEFAULT_SEARCH, **overrides}
    planner = {'refuelers': 1, 'refuel_threshold': .25, 'search': options}
    settings = {'seed': args.seed, 'seed_derivation': SEED_DERIVATION,
                'planner': planner, 'solver': args.solver,
                'operational_reserve_seconds': 3.0, 'future_day_rollouts': 0,
                'cpu_scope': 'parent process plus completed native child processes',
                'mode': 'closed-loop offline; zero opponent traffic; fixed work budgets'}
    if options['route_master']:
        from hexudon.cover.route_master import ensure_native
        binary = ensure_native()
        settings['native_binary_sha256'] = hashlib.sha256(binary.read_bytes()).hexdigest()
        settings['native_source_sha256'] = hashlib.sha256(native_source.read_bytes()).hexdigest()
        settings['compilation'] = 'g++ -std=c++17 -O3 -DNDEBUG; built before timed planning'
    if options['patrol_dp_rounds'] or options['fragment_windows']:
        from hexudon.patrol.patrol_dp import ensure_native as ensure_patrol_native
        dp_binary = ensure_patrol_native()
        settings['patrol_dp_binary_sha256'] = hashlib.sha256(dp_binary.read_bytes()).hexdigest()
        settings['patrol_dp_source_sha256'] = hashlib.sha256(
            (SOURCE_ROOT.parent / 'hexudon/native/src/patrol_dp.cpp').read_bytes()).hexdigest()
    if options['patrol_beam_rounds']:
        from hexudon.patrol.patrol_beam import ensure_native as ensure_beam_native
        beam_binary = ensure_beam_native()
        settings['patrol_beam_binary_sha256'] = hashlib.sha256(beam_binary.read_bytes()).hexdigest()
        settings['patrol_beam_source_sha256'] = hashlib.sha256(
            (SOURCE_ROOT.parent / 'hexudon/native/src/patrol_beam.cpp').read_bytes()).hexdigest()
    save(bundle / 'config.json', settings)
    files[str((bundle / 'config.json').relative_to(ROOT))] = hashlib.sha256((bundle / 'config.json').read_bytes()).hexdigest()
    save(bundle / 'search.json', options)
    files[str((bundle / 'search.json').relative_to(ROOT))] = hashlib.sha256((bundle / 'search.json').read_bytes()).hexdigest()
    command = [str(ROOT / '.venv/bin/python'), str(bundle / 'evaluate.py'),
               '--label', args.label+'-repeat', '--seed', str(args.seed),
               '--solver', args.solver, '--search', str(bundle / 'search.json')]
    if args.all:
        command.append('--all')
    if args.questions:
        command.extend(['--questions', *args.questions])
    save(bundle / 'reproduce-command.json', {'env': {'PYTHONHASHSEED': '0'}, 'argv': command,
                                            'cwd': str(ROOT), 'new_label_required_if_exists': True})
    files[str((bundle / 'reproduce-command.json').relative_to(ROOT))] = hashlib.sha256((bundle / 'reproduce-command.json').read_bytes()).hexdigest()
    save(bundle / 'manifest.json', {'files': files})
    reference = json.loads((ROOT / 'refer/summary.json').read_text())
    targets = {}
    for item in reference['matches']:
        if item['complete_match']:
            targets[item['game']] = max(targets.get(item['game'], []), item['score'])
    catalog = json.loads((ROOT / 'benchmarks/comparison-v1/dataset.json').read_text())
    output = {'label': args.label, 'seed': args.seed, 'settings': settings,
              'python': sys.version, 'platform': platform.platform(),
              'PYTHONHASHSEED': os.environ.get('PYTHONHASHSEED'), 'rows': []}
    solve = plan_day if args.solver == 'research_v3' else coordinated_day
    for item in catalog:
        if not args.all and item['game_id'] not in targets:
            continue
        if args.questions and item['question'] not in args.questions:
            continue
        input_path = ROOT / 'benchmarks/comparison-v1' / item['input']
        if hashlib.sha256(input_path.read_bytes()).hexdigest() != item['sha256']:
            raise ValueError(f'Frozen input changed: {item["game_id"]}')
        config = json.loads(input_path.read_text())
        board = Board.from_json(config)
        kinds = select_kinds(board, 1)
        agents = board.initial_agents(kinds)
        name = f"research-v3-{args.label}-seed{args.seed}"
        store = RunStore(ROOT / 'runs', item['game_id'], name, config, mode='offline', planner=planner,
                         provenance={'source_snapshot': str((bundle / 'source').relative_to(ROOT)),
                                     'input_sha256': item['sha256']})
        store.data.update({'solver': args.solver + '-research', 'seed': args.seed,
                           'seed_derivation': SEED_DERIVATION, 'seed_config_sha256': seed_fingerprint(board),
                           'agent_types': kinds, 'fixed_work_budget': True,
                           'learned_model': False, 'future_day_rollouts': 0, 'settings': settings})
        history, brands, trace, overruns = [], set(), [], []
        try:
            for day, steps in enumerate(board.day_steps):
                roads = next_roads(board, history)
                observation = {'day': day, 'agents': [vars(a) for a in agents],
                               'traffics': [{'pos': p, 'status': s} for p, s in sorted(roads.items())], 'others': []}
                wall, cpu = time.perf_counter(), total_cpu_seconds()
                plan = solve(board, agents, roads, steps, collected_brands=brands,
                             refuel_threshold=.25, seed=day_seed(args.seed, board, day), search=options)
                runtime = {'planning_seconds': time.perf_counter() - wall,
                           'cpu_seconds': total_cpu_seconds() - cpu}
                previous = store.data['final']
                row = store.record(day, observation, plan.actions, runtime=runtime, rendezvous=plan.rendezvous,
                                   prior_brands=brands, prior_types=previous[1], prior_parts=previous[2], resolved=True)
                assert row['result']['parts_today'] == plan.result.servings
                assert row['result']['agents'] == [vars(a) for a in plan.result.agents]
                row['plan']['day_seed'] = day_seed(args.seed, board, day)
                row['plan']['diagnostics'] = plan.diagnostics
                limit = float(config['daySeconds'][day]) - settings['operational_reserve_seconds']
                consumed = runtime['planning_seconds'] + row['runtime']['validation_seconds']
                row['runtime']['planning_validation_budget_seconds'] = limit
                row['runtime']['within_measured_budget'] = consumed <= limit
                if consumed > limit:
                    overruns.append({'day': day, 'consumed': consumed, 'limit': limit})
                store.flush()
                trace.append({'day': day, 'observation': row['observation'],
                              'actions': plan.actions, 'result': row['result']})
                agents = plan.result.agents
                history.append(plan.result.traffic)
                brands.update(plan.result.brands)
            # Normalize JSON keys before hashing for round-trip stability.
            normalized = json.loads(json.dumps(trace))
            semantic = hashlib.sha256(json.dumps(normalized, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            store.data['semantic_sha256'] = semantic
            store.finish('finished')
        except BaseException as error:
            store.event('error', str(error))
            store.finish('failed')
            raise
        row = {**item, 'score': store.data['final'], 'complete_match': store.data['complete_match'],
               'run': str(store.path.relative_to(ROOT)), 'semantic_sha256': semantic,
               'reference_best': targets.get(item['game_id']), 'timing': store.data['timing'],
               'budget_overruns': overruns}
        target = row['reference_best']
        if target is not None:
            row['outcome'] = 'wins' if row['score'] > target else 'losses' if row['score'] < target else 'ties'
        output['rows'].append(row)
        save(bundle / 'summary.json', output)
        print(item['group'], item['question'], row['score'], row.get('outcome'),
              'mean', round(row['timing']['planning_seconds']['mean'], 3),
              'max', round(row['timing']['planning_seconds']['max'], 3), 'overruns', len(overruns), flush=True)


if __name__ == '__main__':
    main()
