"""Reproduce the experimental no-training solver on all Mock cases and the remaining Practice Q02."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

ROOT = next(p for p in Path(__file__).resolve().parents if (p / 'pyproject.toml').exists())
BUNDLE = ROOT / 'benchmarks/coordinated-v2-mock'
sys.path.insert(0, str(ROOT / 'versions/coordinated-v2/source'))

from hexudon.coordinated import plan_day
from hexudon.greedy import select_kinds
from hexudon.models import Board, Agent, road_statuses
from hexudon.planning import day_seed
from hexudon.records import RunStore, save
from hexudon.simulator import next_roads, simulate_day


def read(path):
    return json.loads(Path(path).read_text())


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def validate():
    manifest = read(BUNDLE / 'manifest.json')
    for rel, sha in manifest['files'].items():
        assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == sha, rel
    cfg = read(BUNDLE / 'config.json')
    assert platform.python_version() == cfg['runtime']['python'], 'Use pinned Python version'
    assert os.environ.get('PYTHONHASHSEED') == cfg['runtime']['PYTHONHASHSEED'], 'Set PYTHONHASHSEED=0'
    return hashlib.sha256((BUNDLE / 'manifest.json').read_bytes()).hexdigest()


def worker(repeat):
    manifest_sha = validate()
    cfg = read(BUNDLE / 'config.json')
    results = []
    for item in read(BUNDLE / 'dataset.json'):
        config = read(BUNDLE / item['input'])
        board = Board.from_json(config)
        kinds = select_kinds(board, cfg['planner']['refuelers'])
        agents = board.initial_agents(kinds)
        name = f"coordinated-v2-seed{cfg['seed']}" + (f'-repeat{repeat:02d}' if repeat > 1 else '')
        store = RunStore(ROOT / 'runs', item['game_id'], name, config, mode='offline',
                         planner=cfg['planner'], provenance={'source_snapshot': 'versions/coordinated-v2',
                         'bundle_manifest_sha256': manifest_sha, 'input_sha256': item['sha256']})
        store.data.update({'solver': cfg['version'], 'seed': cfg['seed'], 'repeat': repeat,
                           'agent_types': kinds, 'comparison_config': cfg, 'comparison_config_sha256': digest(cfg),
                           'learned_model': False, 'future_day_rollouts': 0,
                           'budget_policy': 'fixed work; no wall-clock search cutoff',
                           'offline_assumptions': {'opponent_traffic': 'zero contribution', 'players_divisor': board.players}})
        history, brands, trace = [], set(), []
        try:
            for day, steps in enumerate(board.day_steps):
                roads = next_roads(board, history)
                obs = {'day': day, 'agents': [vars(a) for a in agents],
                       'traffics': [{'pos': p, 'status': s} for p, s in sorted(roads.items())], 'others': []}
                start, cpu = time.perf_counter(), time.process_time()
                plan = plan_day(board, agents, roads, steps, collected_brands=brands,
                                refuel_threshold=cfg['planner']['refuel_threshold'],
                                seed=day_seed(cfg['seed'], item['game_id'], day), search=cfg['planner']['search'])
                runtime = {'planning_seconds': time.perf_counter() - start,
                           'cpu_seconds': time.process_time() - cpu}
                previous = store.data['final']
                row = store.record(day, obs, plan.actions, runtime=runtime, rendezvous=plan.rendezvous,
                                   prior_brands=brands, prior_types=previous[1], prior_parts=previous[2], resolved=True)
                assert row['result']['parts_today'] == plan.result.servings
                assert row['result']['agents'] == [vars(a) for a in plan.result.agents]
                row['plan']['day_seed'] = day_seed(cfg['seed'], item['game_id'], day)
                row['plan']['diagnostics'] = plan.diagnostics
                store.flush()
                trace.append({'day': day, 'observation': obs, 'actions': plan.actions, 'result': row['result']})
                agents = plan.result.agents
                brands.update(plan.result.brands)
                history.append(plan.result.traffic)
            semantic = digest(trace)
            store.data['semantic_sha256'] = semantic
            store.finish('finished')
        except BaseException as error:
            store.event('error', str(error))
            store.finish('failed')
            raise
        result = {**item, 'run': str(store.path.relative_to(ROOT)), 'score': store.data['final'],
                  'semantic_sha256': semantic, 'timing': store.data['timing'],
                  'complete_match': store.data['complete_match']}
        results.append(result)
        save(BUNDLE / f'repeat{repeat:02d}.json', results)
        print('repeat', repeat, item['question'], result['score'], flush=True)


def summarize():
    validate()
    cfg = read(BUNDLE / 'config.json')
    repeats = [read(BUNDLE / f'repeat{i:02d}.json') for i in range(1, cfg['repetitions'] + 1)]
    catalog = read(BUNDLE / 'dataset.json')
    references = {}
    for r in read(BUNDLE / 'reference-summary.json')['matches']:
        references[r['game']] = max(references.get(r['game'], []), r['score'])
    old = {r['game_id']: r for r in read(ROOT / 'benchmarks/comparison-v1/summary.json')['rows']}
    counts, old_counts = {k: 0 for k in ('wins', 'ties', 'losses')}, {k: 0 for k in ('wins', 'ties', 'losses')}
    rows, verified_days = [], 0
    for index, item in enumerate(catalog):
        first = repeats[0][index]
        for repeat in repeats:
            assert len(repeat) == len(catalog)
            row = repeat[index]
            assert row['game_id'] == item['game_id']
            assert row['complete_match'] and row['semantic_sha256'] == first['semantic_sha256']
            assert row['score'] == first['score']
            run = read(ROOT / row['run'] / 'result.json')
            board = Board.from_json(run['config'])
            agents = board.initial_agents(run['agent_types'])
            history, brands, types, parts = [], set(), 0, 0
            trace = []
            for day, saved in enumerate(run['rows']):
                obs = saved['observation']
                roads = next_roads(board, history)
                assert [Agent.from_json(a) for a in obs['agents']] == agents
                assert roads == road_statuses(obs)
                result = simulate_day(board, agents, roads, saved['plan']['actions'], board.day_steps[day])
                brands.update(result.brands)
                types += len(result.brands)
                parts += result.servings
                assert saved['result']['score'] == [len(brands), types, parts]
                assert saved['result']['agents'] == [vars(a) for a in result.agents]
                assert saved['result']['daily_brands'] == sorted(result.brands)
                assert {str(p): n for p, n in result.traffic.items()} == saved['result']['traffic_counts']
                agents = result.agents
                history.append(result.traffic)
                verified_days += 1
                # RunStore enriches the saved observation with steps_today;
                # the semantic hash covers the ORIGINAL planner input.
                raw = {k: v for k, v in obs.items() if k != 'steps_today'}
                result_fields = dict(saved['result'])
                # JSON object keys are strings on disk; the original simulator
                # uses integer cell IDs, whose sort order differs from strings.
                for field in ('stock_remaining', 'traffic_counts'):
                    result_fields[field] = {int(p): n for p, n in result_fields[field].items()}
                trace.append({'day': day, 'observation': raw, 'actions': saved['plan']['actions'], 'result': result_fields})
            assert run['final'] == row['score'] == [len(brands), types, parts]
            assert digest(trace) == row['semantic_sha256']
        score, target = first['score'], references.get(item['game_id'])
        outcome = ('unavailable' if target is None else 'wins' if score > target else 'losses' if score < target else 'ties')
        if target is not None:
            counts[outcome] += 1
        old_score = old[item['game_id']]['hybrid']['score']
        old_outcome = 'wins' if score > old_score else 'losses' if score < old_score else 'ties'
        old_counts[old_outcome] += 1
        rows.append({**first, 'reference_best': target, 'outcome': outcome,
                     'baseline_v1': old[item['game_id']]['baseline']['score'],
                     'hybrid_v1': old_score, 'versus_hybrid_v1': old_outcome, 'reproducible': True})
    golden = {r['game_id']: {'score': r['score'], 'semantic_sha256': r['semantic_sha256']} for r in rows}
    expected = BUNDLE / 'expected-results.json'
    if expected.exists():
        assert read(expected) == golden, 'Reproduction differs from recorded expected result'
    else:
        save(expected, golden)
    summary = {'version': cfg['version'], 'seed': cfg['seed'], 'games': len(rows),
               'repetitions': cfg['repetitions'], 'counts_vs_best_reference': counts,
               'counts_vs_hybrid_v1': old_counts, 'reference_available_games': sum(counts.values()),
               'all_reference_cases_beaten': (counts['wins'] == sum(counts.values())) if sum(counts.values()) else None,
               'valid_offline_days': verified_days, 'rows': rows,
               'limitations': ['Different hardware, budgets, seeds and harnesses from Reference.',
                               'These are development cases, not an unseen test set.',
                               'No server submission, trained model or future-day rollout.']}
    save(BUNDLE / 'summary.json', summary)
    print(json.dumps({k: v for k, v in summary.items() if k not in ('rows', 'limitations')}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker', type=int, choices=(1, 2))
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    validate()
    if args.worker:
        worker(args.worker)
    elif args.verify_only:
        summarize()
    else:
        for repeat in (1, 2):
            subprocess.run([sys.executable, str(Path(__file__).resolve()), '--worker', str(repeat)],
                           cwd=ROOT, env=dict(os.environ, PYTHONHASHSEED='0'), check=True)
        summarize()


if __name__ == '__main__':
    main()
