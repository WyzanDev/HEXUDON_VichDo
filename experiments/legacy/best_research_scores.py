"""Retrospective best complete-match scores, separate from a deployable solver."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return json.loads(path.read_text())


def main():
    folder = ROOT / 'artifacts/research-v3'
    old = read(ROOT / 'artifacts/current-best/summary.json')['rows']
    best = {r['game_id']: {**r['best_recorded'], 'label': r['best_recorded']['solver']} for r in old}
    ledger = read(folder / 'experiment-ledger.json')
    for trial in ledger['trials']:
        assert trial['all_complete_rows_independently_replayed']
        for row in trial['rows']:
            if row['budget_overruns']:
                continue
            gid = row['game_id']
            # Choose one actual whole-match tuple; never mix score components.
            if row['score'] > best[gid]['score']:
                best[gid] = {'label': trial['label'], 'score': row['score'], 'seed': trial['seed'],
                             'run': row['run'], 'source_snapshot': f"artifacts/research-v3/{trial['label']}/source",
                             'scope': 'verified complete research match', 'rerunnable_solver_snapshot': True}
    candidate = read(folder / 'portfolio-v3-all01/summary.json')
    selected = {r['game_id']: r for r in candidate['rows']}
    rows = []
    for previous in old:
        gid = previous['game_id']
        rows.append({'game_id': gid, 'group': previous['group'], 'question': previous['question'],
                     'best_recorded': best[gid], 'single_configuration': selected[gid]['score'],
                     'reference_best': selected[gid]['reference_best']})
    output = {'definition': 'Retrospective selection among verified full matches, NOT one deployable solver.',
              'component_mixing': False, 'rows': rows,
              'known_case_selection_only': True, 'unseen_case_generalization_claim': False}
    (folder / 'best-recorded.json').write_text(json.dumps(output, ensure_ascii=False, indent=2)+'\n')
    print('Saved retrospective best scores for', len(rows), 'IDs; differs from the common configuration on',
          sum(r['best_recorded']['score'] != r['single_configuration'] for r in rows), 'IDs.')


if __name__ == '__main__':
    main()
