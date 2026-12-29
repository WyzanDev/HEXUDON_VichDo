"""Replay the Practice goal's baseline and every saved candidate offline."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from compare_current_best import ROOT, replay, score_key


def load(path):
    return json.loads(path.read_text())


def verify(path, fixture):
    raw = fixture.read_bytes()
    match = load(path)
    digest = hashlib.sha256(raw).hexdigest()
    if match['fixture_sha256'] != digest:
        raise ValueError(f'{path} belongs to a different fixture')
    config = json.loads(raw)
    if config.get('players', 1) != 1:
        raise ValueError(f'{fixture} is outside the single-team Practice scope')
    score_key(match['score'])
    proof = replay(config, match['rows'], match['roles'], final=match['score'], full_record=False)
    if proof != match['replay']:
        raise ValueError(f'{path} does not match its replay certificate')
    return {'path': str(path), 'score': match['score'], 'replay': proof}


def audit(directory):
    base = load(directory / 'baseline.json')
    practice = load(ROOT / 'configs/games.json')['practice']
    input_dir = ROOT / 'benchmarks/comparison-v1/inputs'
    fixtures = {name: input_dir / f'{game_id}.json' for name, game_id in practice.items()}
    digests = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in fixtures.items()}
    names = {}
    for name, digest in digests.items():
        names.setdefault(digest, name)
    if set(base['maps']) != set(names.values()):
        raise ValueError('Baseline does not cover exactly the distinct Practice maps')

    rows = {}
    for name, old in base['maps'].items():
        fixture = fixtures[name]
        incumbent = verify(Path(old['run']), fixture)
        if old['score'] != incumbent['score'] or old['replay'] != incumbent['replay']:
            raise ValueError(f'The frozen baseline score for {name} changed')
        candidates = [verify(path, fixture) for path in sorted(directory.glob(f'{name.lower()}-*.json'))]
        best = max([incumbent, *candidates], key=lambda row: score_key(row['score']))
        if best['score'][:2] != incumbent['score'][:2]:
            raise ValueError(f'The coverage baseline for {name} changed')
        rows[name] = {'baseline': incumbent, 'best': best, 'candidates': candidates,
                      'gain': best['score'][2] - incumbent['score'][2]}
    baseline = sum(row['baseline']['score'][2] for row in rows.values())
    total = sum(row['best']['score'][2] for row in rows.values())
    if base['baseline_total'] != baseline or base['minimum_target_total'] != baseline + 101:
        raise ValueError('The frozen goal target changed')
    duplicate_proofs = {}
    for name, digest in digests.items():
        if name not in rows:
            canonical = names[digest]
            best = rows[canonical]['best']
            duplicate_proofs[name] = {'identical_fixture': canonical, **verify(Path(best['path']), fixtures[name])}
    return {
        'scope': base['scope'], 'baseline_total': baseline, 'current_best_total': total,
        'minimum_target_total': base['minimum_target_total'], 'verified_gain': total - baseline,
        'remaining_to_target': max(0, base['minimum_target_total'] - total),
        'verified_distinct_maps': len(rows),
        'verified_days': sum(row['best']['replay']['days'] for row in rows.values()) +
                         sum(row['replay']['days'] for row in duplicate_proofs.values()),
        'rows': rows, 'duplicate_fixture_replays': duplicate_proofs,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study', type=Path, default=Path('artifacts/research-practice-goal'))
    args = parser.parse_args()
    summary = audit(args.study)
    output = args.study / 'summary.json'
    output.write_text(json.dumps(summary, indent=2) + '\n')
    for name, row in summary['rows'].items():
        print(name, row['baseline']['score'], '->', row['best']['score'], f"({row['gain']:+})",
              row['best']['path'])
    print('Practice verified', summary['current_best_total'], 'gain', summary['verified_gain'],
          'remaining', summary['remaining_to_target'])


if __name__ == '__main__':
    main()
