"""Independently replay research matches and verify archived inputs/source."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from compare_current_best import replay, reference_best_by_id

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit(label):
    bundle = ROOT / 'artifacts/research-v3' / label
    summary = read(bundle / 'summary.json')
    manifest = read(bundle / 'manifest.json')['files']
    for relative, expected in manifest.items():
        assert digest(ROOT / relative) == expected, relative
    settings = read(bundle / 'config.json')
    assert settings == summary['settings']
    refs = reference_best_by_id(read(ROOT / 'refer/summary.json')['matches'])
    catalog = {r['game_id']: r for r in read(ROOT / 'benchmarks/comparison-v1/dataset.json')}
    checks = []
    for row in summary['rows']:
        item = catalog[row['game_id']]
        config_path = ROOT / 'benchmarks/comparison-v1' / item['input']
        assert digest(config_path) == row['sha256'] == item['sha256']
        data = read(ROOT / row['run'] / 'result.json')
        assert data['status'] == 'finished' and data['complete_match']
        assert data['config'] == read(config_path)
        assert data['settings'] == settings and data['final'] == row['score']
        proof = replay(data['config'], data['rows'], data['agent_types'], final=data['final'], full_record=True)
        trace = []
        work_cutoffs = master_cutoff_days = graph_cutoffs = invalid_candidates = 0
        max_wall = 0
        for day in data['rows']:
            runtime = day['runtime']
            consumed = runtime['planning_seconds'] + runtime['validation_seconds']
            limit = float(data['config']['daySeconds'][day['day']]) - settings['operational_reserve_seconds']
            assert runtime['within_measured_budget'] == (consumed <= limit)
            assert consumed <= limit, (row['game_id'], day['day'], consumed, limit)
            max_wall = max(max_wall, consumed)
            diag = day['plan']['diagnostics']
            assert diag['future_day_rollouts'] == 0 and not diag['learned_model']
            master = diag.get('route_master', {'status': 'disabled'})
            day_cutoff = False
            for checked_master in master.get('backbone_trials', [master]):
                if checked_master.get('status') == 'checked by full simulator':
                    expected = settings['native_source_sha256'][:16]
                    assert checked_master['binary'] == 'route-master-' + expected
                    assert checked_master['work_units'] <= settings['planner']['search']['master_work']
                    work_cutoffs += not checked_master['optimal_within_retained_pool']
                    day_cutoff |= not checked_master['optimal_within_retained_pool']
            master_cutoff_days += day_cutoff
            for key in ('patrol_dp', 'fragment_dp'):
                for call in diag.get(key, {}).get('calls', []):
                    assert call['work_units'] <= settings['planner']['search']['patrol_dp_work']
                    if 'binary' in call:
                        assert call['binary'] == 'patrol-dp-' + settings['patrol_dp_source_sha256'][:16]
                    graph_cutoffs += not call['complete_on_retained_graph']
                    invalid_candidates += call.get('rejected_by_simulator', 0)
            for call in diag.get('patrol_beam', {}).get('calls', []):
                assert call['binary'] == 'patrol-beam-' + settings['patrol_beam_source_sha256'][:16]
                assert call['work_units'] <= settings['planner']['search']['patrol_beam_work']
                invalid_candidates += call.get('rejected_by_simulator', 0)
            trace.append({'day': day['day'], 'observation': day['observation'],
                          'actions': day['plan']['actions'], 'result': day['result']})
        semantic = hashlib.sha256(json.dumps(trace, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        assert semantic == row['semantic_sha256'] == data['semantic_sha256']
        target = refs.get(row['game_id'])
        assert row['reference_best'] == (target['score'] if target else None)
        checks.append({'game_id': row['game_id'], 'question': row['question'], 'group': row['group'],
                       'score': row['score'], 'semantic_sha256': semantic,
                       'replay': proof, 'max_planning_validation_seconds': max_wall,
                       'restricted_master_cutoff_days': master_cutoff_days,
                       'restricted_master_cutoff_calls': work_cutoffs,
                       'dp_graph_cutoff_calls': graph_cutoffs, 'invalid_dp_candidates': invalid_candidates})
    result = {'label': label, 'source_files_verified': len(manifest), 'matches_verified': len(checks),
              'days_replayed': sum(c['replay']['days'] for c in checks),
              'checks': checks, 'eligible_complete_rows': True,
              'limitations': ['Only the complete rows in summary are certified; not a claim about missing cases.',
                              'Measured offline planning and validation budget excludes network latency.']}
    (bundle / 'audit.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('labels', nargs='+')
    args = parser.parse_args()
    results = [audit(label) for label in args.labels]
    for result in results:
        print(result['label'], 'verified', result['matches_verified'], 'matches,', result['days_replayed'], 'days')
    if len(results) == 2:
        left = {c['game_id']: c for c in results[0]['checks']}
        right = {c['game_id']: c for c in results[1]['checks']}
        configs = [read(ROOT / 'artifacts/research-v3' / r['label'] / 'config.json') for r in results]
        same_configuration = all(configs[0][k] == configs[1][k] for k in ('seed', 'solver', 'planner'))
        if left.keys() == right.keys() and same_configuration:
            same = all(left[g]['semantic_sha256'] == right[g]['semantic_sha256'] for g in left)
            print('Same observations/actions/results:', same)
        else:
            print('Different case sets/configurations; this is not a reproducibility comparison.')


if __name__ == '__main__':
    main()
