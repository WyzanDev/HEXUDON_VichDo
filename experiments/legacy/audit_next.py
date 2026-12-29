"""Independently replay frozen next-stage experiments and compare supplied Reference."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from collections import Counter

from compare_current_best import replay

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT/'artifacts/research-next'


def read(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit(label):
    bundle = BASE/label
    summary = read(bundle/'summary.json')
    manifest = read(bundle/'manifest.json')['files']
    for name, digest in manifest.items():
        assert sha(ROOT/name) == digest, name
    settings = read(bundle/'config.json')
    assert settings == summary['settings']
    references = {r['game_id']: r['score'] for r in read(bundle/'reference.json')['rows']}
    catalog = {r['game_id']: r for r in read(ROOT/'benchmarks/comparison-v1/dataset.json')}
    checks, same_boards = [], {}
    for item in summary['rows']:
        config_path = ROOT/'benchmarks/comparison-v1'/catalog[item['game_id']]['input']
        assert sha(config_path) == item['sha256'] == catalog[item['game_id']]['sha256']
        data = read(ROOT/item['run']/'result.json')
        assert data['complete_match'] and data['status'] == 'finished'
        assert data['config'] == read(config_path)
        assert data['settings'] == settings and data['final'] == item['score']
        proof = replay(data['config'], data['rows'], data['agent_types'], final=data['final'], full_record=True,
                       opponent_traffic=data.get('opponent_traffic'))
        trace, over, calls, cutoff = [], [], 0, 0
        for day in data['rows']:
            diag, runtime = day['plan']['diagnostics'], day['runtime']
            assert not diag['learned_model']
            search = settings['planner']['search']
            assert 0 <= diag['future_day_rollouts'] <= (search.get('lookahead_candidates', 0)
                                                        + search.get('handoff_candidates', 0))
            restarts = diag.get('final_restarts', [])
            if restarts:
                assert day['day'] == len(data['rows']) - 1
                assert len(restarts) <= search['final_restarts']
                chosen = [tuple(trial['score']) for trial in restarts if trial['selected']]
                assert chosen == sorted(set(chosen))
                if chosen:
                    assert chosen[-1] == (day['result']['score'][0], day['result']['daily_types'],
                                          day['result']['parts_today'])
            if diag.get('short_routes', {}).get('binary') and 'short_routes_source_sha256' in settings:
                assert diag['short_routes']['binary'] == 'short-routes-'+settings['short_routes_source_sha256'][:16]
            if diag.get('patrol_ils', {}).get('binary'):
                assert diag['patrol_ils']['binary'] == 'patrol-ils-'+settings['patrol_ils_source_sha256'][:16]
            if settings['planner']['search'].get('native_search'):
                native = diag['base']['native_search']
                assert native['enabled'] and native['repair_calls'] > 0
                assert native['binary'].startswith('_hexudon_search-'+settings['search_native_source_sha256'][:16])
            consumed = runtime['planning_seconds']+runtime['validation_seconds']
            limit = float(data['config']['daySeconds'][day['day']])-settings['operational_reserve_seconds']
            assert runtime['within_measured_budget'] == (consumed <= limit)
            if consumed > limit:
                over.append({'day':day['day'],'consumed':consumed,'limit':limit})
            master = diag.get('route_master', {})
            trials = master.get('backbone_trials', [])+diag.get('post_beam_master', [])
            for trial in trials:
                if trial.get('status') != 'checked by full simulator':
                    continue
                assert trial['binary'] == 'route-master-'+settings['native_source_sha256'][:16]
                assert trial['work_units'] <= settings['planner']['search']['master_work']
                calls += 1
                cutoff += not trial['optimal_within_retained_pool']
            for call in (diag.get('patrol_beam', {}).get('calls', []) +
                         diag.get('legacy_patrol_beam', {}).get('calls', [])):
                assert call['binary'] == 'patrol-beam-'+settings['patrol_beam_source_sha256'][:16]
                assert call['work_units'] <= settings['planner']['search']['patrol_beam_work']
            for call in diag.get('patrol_select', {}).get('calls', []):
                assert call['binary'] == 'select-route-'+settings['select_native_source_sha256'][:16]
            for call in diag.get('patrol_rendezvous', {}).get('calls', []):
                assert call['binary'] == 'rendezvous-beam-'+settings['rendezvous_native_source_sha256'][:16]
            trace.append({'day':day['day'],'observation':day['observation'],
                          'actions':day['plan']['actions'],'result':day['result']})
        semantic = hashlib.sha256(json.dumps(trace,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        assert semantic == item['semantic_sha256'] == data['semantic_sha256']
        identity = data.get('seed_config_sha256'), tuple(data['agent_types'])
        if identity[0]:
            if identity in same_boards:
                assert same_boards[identity] == semantic, 'Identical boards diverged across game IDs'
            same_boards[identity] = semantic
        assert item['reference_best'] == references.get(item['game_id'])
        assert over == item['budget_overruns']
        checks.append(dict(game_id=item['game_id'],group=item['group'],question=item['question'],
                           score=item['score'],semantic_sha256=semantic,replay=proof,budget_overruns=over,
                           master_calls=calls,master_cutoffs=cutoff))
    result = dict(label=label,matches_verified=len(checks),days_replayed=sum(c['replay']['days'] for c in checks),
                  source_files_verified=len(manifest),checks=checks,
                  budget_overruns=sum(len(c['budget_overruns']) for c in checks))
    (bundle/'audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    return result


def compare(labels, control):
    baseline = {r['game_id']:r for r in read(BASE/control/'summary.json')['rows']}
    reports = []
    for label in labels:
        summary = read(BASE/label/'summary.json')
        counts, versus_control, rows = Counter(), Counter(), []
        for row in summary['rows']:
            target = row['reference_best']
            ref_outcome = None if target is None else ('win' if row['score'] > target else 'loss' if row['score'] < target else 'tie')
            counts[ref_outcome or 'unavailable'] += 1
            old = baseline.get(row['game_id'])
            old_score = old['score'] if old else None
            outcome = None if old_score is None else ('win' if row['score'] > old_score else 'loss' if row['score'] < old_score else 'tie')
            versus_control[outcome or 'unavailable'] += 1
            rows.append(dict(group=row['group'],question=row['question'],game_id=row['game_id'],score=row['score'],
                             control=old_score,reference=target,vs_reference=ref_outcome,vs_control=outcome,
                             seconds=row['timing']['planning_seconds'],budget_overruns=row['budget_overruns'],run=row['run']))
        reports.append(dict(label=label,seed=summary['seed'],settings=summary['settings'],
                            versus_reference=dict(counts),versus_control=dict(versus_control),rows=rows))
    output = dict(control=control,experiments=reports)
    (BASE/'comparison.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n')
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('labels',nargs='+')
    parser.add_argument('--control',default='control-v3-configseed')
    args = parser.parse_args()
    for label in args.labels:
        a = audit(label)
        print(label,a['matches_verified'],'matches,',a['days_replayed'],'days replayed,',a['budget_overruns'],'budget overruns')
    if (BASE/args.control/'summary.json').exists():
        output = compare(args.labels,args.control)
        for row in output['experiments']:
            print(row['label'],'vs Reference',row['versus_reference'],'vs v3',row['versus_control'])
    if len(args.labels) == 2:
        a,b = [read(BASE/label/'summary.json') for label in args.labels]
        if all(a['settings'][k] == b['settings'][k] for k in ('seed','solver','planner')):
            left,right = [{r['game_id']:r['semantic_sha256'] for r in d['rows']} for d in (a,b)]
            print('same trajectories:', left == right)


if __name__ == '__main__':
    main()
