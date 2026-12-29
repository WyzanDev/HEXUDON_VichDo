"""Paired, frozen-source, fixed-seed closed-loop benchmark. No API calls."""
from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time


ROOT = next(p for p in Path(__file__).resolve().parents if (p / 'pyproject.toml').exists())


def read(path):
    return json.loads(Path(path).read_text())


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def validate(bundle):
    manifest = read(bundle / 'manifest.json')
    for relative, expected in manifest['files'].items():
        path = ROOT / relative
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f'Frozen input/source changed: {relative}')
    if Path(__file__).read_bytes() != (bundle / 'reproduce.py').read_bytes():
        raise ValueError('Harness differs from the frozen version; run the bundle/reproduce.py script')
    environment = read(bundle / 'config.json')['runtime']
    if platform.python_version() != environment['python']:
        raise ValueError('Reproduction requires the Python version pinned in the shared config')
    return hashlib.sha256((bundle / 'manifest.json').read_bytes()).hexdigest()


def load_solver(version):
    path = ROOT / 'versions' / version / 'source' / 'hexudon'
    alias = 'frozen_' + version.replace('-', '_')
    if alias not in sys.modules:
        spec = importlib.util.spec_from_file_location(alias, path / '__init__.py', submodule_search_locations=[str(path)])
        module = importlib.util.module_from_spec(spec)
        sys.modules[alias] = module
        spec.loader.exec_module(module)
    return {name: importlib.import_module(alias + '.' + name) for name in
            ('models', 'simulator', 'greedy', 'planning' if version.startswith('hybrid') else 'routing')}


def worker(bundle, solver, repeat):
    manifest_sha = validate(bundle)
    # Storage/verification code is frozen too; no imports from the live workspace.
    sys.path.insert(0, str(ROOT / 'versions/hybrid-v1/source'))
    from hexudon.records import RunStore, save
    common = read(bundle / 'config.json')
    catalog = read(bundle / 'dataset.json')
    version = common['versions'][solver]
    modules = load_solver(version)
    models, physics = modules['models'], modules['simulator']
    seed_fn = importlib.import_module('frozen_hybrid_v1.planning').day_seed if solver == 'hybrid' else None
    # Import the advanced package even in baseline workers for the identical seed function.
    if seed_fn is None:
        advanced = load_solver('hybrid-v1')
        seed_fn = advanced['planning'].day_seed
    advanced_day = importlib.import_module('frozen_hybrid_v1.hybrid').plan_day if solver == 'hybrid' else None
    output = []
    result_file = bundle / f'{solver}-repeat{repeat:02d}.json'
    for item in catalog:
        config = read(bundle / item['input'])
        board = models.Board.from_json(config)
        kinds = modules['greedy'].select_kinds(board, common['planner']['refuelers'])
        agents = board.initial_agents(kinds)
        name = f"{version}-seed{common['seed']}" + (f'-repeat{repeat:02d}' if repeat > 1 else '')
        store = RunStore(ROOT / common['output_dir'], item['game_id'], name, config,
                         mode='offline', planner=common['planner'], provenance={
                             'inputs': 'Frozen initial config; subsequent states come only from this solver',
                             'source_snapshot': 'versions/' + version, 'bundle_manifest_sha256': manifest_sha})
        store.data.update({'solver': version, 'seed': common['seed'], 'repeat': repeat,
                           'comparison_config': common, 'comparison_config_sha256': digest(common),
                           'input_sha256': item['sha256'], 'dataset': {'group': item['group'], 'question': item['question']},
                           'agent_types': kinds, 'budget_policy': 'fixed work; no wall-clock search cutoff',
                           'environment': {'python': sys.version, 'platform': platform.platform(),
                                           'PYTHONHASHSEED': os.environ.get('PYTHONHASHSEED')},
                           'offline_assumptions': {'opponent_traffic': 'zero contribution', 'players_divisor': board.players}})
        history, brands, trace = [], set(), []
        try:
            for day, steps in enumerate(board.day_steps):
                roads = physics.next_roads(board, history)
                observation = {'day': day, 'agents': [vars(a) for a in agents],
                               'traffics': [{'pos': p, 'status': s} for p, s in sorted(roads.items())], 'others': []}
                per_day_seed = seed_fn(common['seed'], item['game_id'], day)
                kwargs = {'collected_brands': brands, 'refuel_threshold': common['planner']['refuel_threshold']}
                wall, cpu = time.perf_counter(), time.process_time()
                if solver == 'baseline':
                    plan = modules['greedy'].plan_day(board, agents, roads, steps, **kwargs)
                else:
                    plan = advanced_day(board, agents, roads, steps, **kwargs, seed=per_day_seed,
                                        search=common['planner']['search'])
                runtime = {'planning_seconds': time.perf_counter() - wall,
                           'cpu_seconds': time.process_time() - cpu}
                previous = store.data['final']
                row = store.record(day, observation, plan.actions, runtime=runtime, rendezvous=plan.rendezvous,
                                   prior_brands=brands, prior_types=previous[1], prior_parts=previous[2], resolved=True)
                assert row['result']['parts_today'] == plan.result.servings
                assert row['result']['agents'] == [vars(a) for a in plan.result.agents]
                row['plan']['day_seed'] = per_day_seed
                row['plan']['diagnostics'] = getattr(plan, 'diagnostics', {})
                store.flush()
                trace.append({'day': day, 'input': observation, 'actions': plan.actions,
                              'result': row['result']})
                agents = plan.result.agents
                history.append(plan.result.traffic)
                brands.update(plan.result.brands)
            trace_hash = digest(trace)
            store.data['semantic_sha256'] = trace_hash
            store.finish('finished')
        except BaseException as error:
            store.event('error', str(error))
            store.finish('failed')
            raise
        row = {**item, 'solver': solver, 'version': version, 'seed': common['seed'],
               'repeat': repeat, 'run': str(store.path.relative_to(ROOT)),
               'score': store.data['final'], 'semantic_sha256': trace_hash,
               'comparison_config_sha256': digest(common), 'manifest_sha256': manifest_sha,
               'input_sha256': item['sha256'], 'timing': store.data['timing'],
               'complete_match': store.data['complete_match'], 'days': len(board.day_steps)}
        output.append(row)
        save(result_file, output)
        print(f"{solver} repeat={repeat} {item['group']}/{item['question']} score={row['score']} "
              f"mean={row['timing']['planning_seconds']['mean']:.3f}s", flush=True)


def summarize(bundle):
    sys.path.insert(0, str(ROOT / 'versions/hybrid-v1/source'))
    from hexudon.records import save
    config = read(bundle / 'config.json')
    dataset = read(bundle / 'dataset.json')
    outcomes = {}
    for solver in ('baseline', 'hybrid'):
        repetitions = [read(bundle / f'{solver}-repeat{r:02d}.json') for r in range(1, config['repetitions'] + 1)]
        for repetition in repetitions:
            assert len(repetition) == len(dataset), 'Incomplete benchmark'
        first = {r['game_id']: r for r in repetitions[0]}
        for repetition in repetitions[1:]:
            for row in repetition:
                original = first[row['game_id']]
                assert row['semantic_sha256'] == original['semantic_sha256'], (solver, row['question'], 'not reproducible')
                assert row['score'] == original['score']
        outcomes[solver] = first
    counts = {'wins': 0, 'ties': 0, 'losses': 0}
    rows = []
    for item in dataset:
        baseline, hybrid = (outcomes[s][item['game_id']] for s in ('baseline', 'hybrid'))
        assert baseline['comparison_config_sha256'] == hybrid['comparison_config_sha256']
        assert baseline['input_sha256'] == hybrid['input_sha256']
        a, b = tuple(baseline['score']), tuple(hybrid['score'])
        outcome = 'wins' if b > a else 'losses' if b < a else 'ties'
        counts[outcome] += 1
        rows.append({**item, 'baseline': baseline, 'hybrid': hybrid, 'outcome': outcome,
                     'reproducible': True, 'repetitions': config['repetitions']})
    summary = {'seed': config['seed'], 'shared_config_sha256': digest(config), 'counts': counts,
               'repetitions': config['repetitions'], 'games': len(dataset), 'rows': rows,
               'mode': 'paired offline closed-loop; zero opponent traffic; no future recorded states',
               'timing_note': 'Fixed work is reproducible; elapsed/CPU times are measured and may vary.'}
    save(bundle / 'summary.json', summary)
    print(json.dumps({'counts': counts, 'games': len(dataset), 'reproducible': True}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', default=str(ROOT / 'benchmarks/comparison-v1'))
    parser.add_argument('--worker', choices=('baseline', 'hybrid'))
    parser.add_argument('--repeat', type=int)
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    bundle = Path(args.bundle).resolve()
    validate(bundle)
    config = read(bundle / 'config.json')
    if args.worker:
        if args.repeat not in range(1, config['repetitions'] + 1):
            parser.error('repeat must be configured in the frozen bundle')
        worker(bundle, args.worker, args.repeat)
    elif args.verify_only:
        summarize(bundle)
    else:
        for repeat in range(1, config['repetitions'] + 1):
            for solver in ('baseline', 'hybrid'):
                env = dict(os.environ, PYTHONHASHSEED='0')
                subprocess.run([sys.executable, str(Path(__file__).resolve()), '--bundle', str(bundle),
                                '--worker', solver, '--repeat', str(repeat)], cwd=ROOT, env=env, check=True)
        summarize(bundle)


if __name__ == '__main__':
    main()
