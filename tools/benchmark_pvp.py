"""Run paired packaged solvers on recorded Maquy fixtures and report official scores."""

import argparse
import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import sys
import traceback
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SNAPSHOT = '20261119'
sys.path.insert(0, str(ROOT / 'experiments/goal7'))
from maquy_replay import play


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def source_manifest(binary):
    runtime = binary.parent.parent / 'runtime'
    files = [binary, *(p for p in sorted(runtime.rglob('*'))
                       if p.is_file() and '__pycache__' not in p.parts)]
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def run_arm(binary, fixture, case, seed, arm_dir, park_share, *, actual_players=False):
    arm_dir.mkdir()
    diag = arm_dir / 'days.jsonl'
    env = {'EXTRA': f'--seed {seed}', 'DUMP': str(arm_dir), 'DIAG': str(diag)}
    if park_share is not None:
        env['HEXUDON_PARK'] = str(park_share)
    if actual_players:
        env['SERVED'] = '0'
    try:
        with patch.dict(os.environ):
            for key in ('NO_STATE', 'OWN_TRAFFIC', 'SERVED', 'OTHERS', 'HEXUDON_FLEET_RULES', 'HEXUDON_PARK'):
                os.environ.pop(key, None)
            os.environ.update(env)
            label = str(fixture.relative_to(ROOT).with_suffix(''))
            _, score, _, solver = play(binary, label, 999, log_dir=arm_dir)
        days = [json.loads(line) for line in diag.read_text().splitlines()]
        replay = json.loads((arm_dir / fixture.name).read_text())['days']
        budgets = [v - 3 for v in case['config']['daySeconds']]
        if len(days) != len(replay) or len(days) != len(budgets) or len(days) != len(case['config']['daySteps']):
            raise ValueError('Incomplete replay')
        cap = len({s['brand'] for s in case['config']['spots'] if s['stocks'] > 0})
        slack = [budget - day['validated_wall'] for budget, day in zip(budgets, days, strict=True)]
        late = [day['day'] for day, left in zip(days, slack, strict=True) if left < 0]
        return {'score': score, 'solver': solver, 'status': 'late' if late else 'ok',
                'late_days': late, 'min_slack_s': round(min(slack), 3),
                'max_validated_wall_s': round(max(d['validated_wall'] for d in days), 3),
                'gap': [cap - score[0], cap * len(days) - score[1]],
                'missing_daily': [cap - day['types'] for day in replay]}
    except Exception as error:
        (arm_dir / 'error.log').write_text(traceback.format_exc())
        if isinstance(error, (ValueError, RuntimeError)):
            detail = str(error).splitlines()[0][:160]
        else:
            detail = type(error).__name__
        return {'status': 'error', 'error': detail, 'log': str(arm_dir / 'error.log')}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', required=True, type=Path)
    parser.add_argument('--candidate', required=True, type=Path)
    parser.add_argument('--snapshot', choices=('20261117', DEFAULT_SNAPSHOT), default=DEFAULT_SNAPSHOT)
    parser.add_argument('--actual-players', action='store_true',
                        help='Use the replay-validated team count in both solver payloads')
    parser.add_argument('--baseline-park', type=float)
    parser.add_argument('--candidate-park', type=float)
    parser.add_argument('--maps', nargs='+', default=[f'x{i:02}' for i in range(1, 11)])
    parser.add_argument('--seeds', nargs='+', type=int, default=[20261108])
    parser.add_argument('--opponents', nargs='+', default=['vu', 'luc'],
                        help='Historical team names used as score references')
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    binaries = {arm: getattr(args, arm).resolve() for arm in ('baseline', 'candidate')}
    parks = {arm: getattr(args, f'{arm}_park') for arm in binaries}
    for binary in binaries.values():
        if not binary.is_file() or not os.access(binary, os.X_OK):
            parser.error(f'Executable required: {binary}')
    if any(share is not None and not 0 <= share <= 1 for share in parks.values()):
        parser.error('Park shares must be between 0 and 1')
    inputs = ROOT / f'artifacts/live-maquy-{args.snapshot}/inputs'
    prefix = 'maquy19' if args.snapshot == '20261119' else 'maquy'
    fixtures = {}
    for key in dict.fromkeys(args.maps):
        if not re.fullmatch(r'x(?:0[1-9]|10)', key):
            parser.error(f'Unknown map: {key}')
        matches = list(inputs.glob(f'{prefix}_{key}_*.json'))
        if len(matches) != 1:
            parser.error(f'Expected one fixture for {key}, found {len(matches)}')
        fixtures[key] = matches[0]
    cases = {key: json.loads(p.read_text()) for key, p in fixtures.items()}
    for key, case in cases.items():
        if not set(args.opponents) <= case['live_score'].keys():
            parser.error(f'Missing historical opponent on {key}')
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    write_json(out / 'manifest.json', {
        'command': sys.argv, 'traffic': 'frozen opponents', 'execution': 'serial',
        'snapshot': args.snapshot, 'actual_players': args.actual_players,
        'solver_players': {key: case['config']['players'] if args.actual_players
                           else case.get('served_players', case['config']['players'])
                           for key, case in cases.items()},
        'sources': {arm: source_manifest(binary) for arm, binary in binaries.items()},
        'evaluator': {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in (
            Path(__file__), ROOT / 'experiments/goal7/maquy_replay.py',
            ROOT / 'experiments/goal7/pvp-workspace/hexudon/simulator.py',
            ROOT / 'experiments/goal7/pvp-workspace/hexudon/models.py')},
        'fixtures': {key: hashlib.sha256(p.read_bytes()).hexdigest() for key, p in fixtures.items()},
        'park': parks,
    })
    print(f'Logs {out}', flush=True)
    print('Map | Seed | Baseline | Candidate | Candidate vs baseline | Historical rival | Candidate vs rival | Status', flush=True)
    failed = False
    for i, (key, seed) in enumerate(itertools.product(fixtures, dict.fromkeys(args.seeds))):
        case = cases[key]
        rival = max(args.opponents, key=case['live_score'].__getitem__)
        rival_score = case['live_score'][rival]
        pair_dir = out / f'{key}-{seed}'
        pair_dir.mkdir()
        order = tuple(binaries) if i % 2 == 0 else tuple(reversed(binaries))
        results = {arm: run_arm(binaries[arm], fixtures[key], case, seed, pair_dir / arm, parks[arm],
                                actual_players=args.actual_players) for arm in order}
        base, cand = (results[arm].get('score') for arm in binaries)
        valid = all(row['status'] == 'ok' for row in results.values())
        delta = [b - a for a, b in zip(base, cand, strict=True)] if valid else None
        versus_base = compare(cand, base) if valid else '—'
        versus_rival = compare(cand, rival_score) if results['candidate']['status'] == 'ok' else '—'
        write_json(pair_dir / 'summary.json', {'seed': seed, 'roles': case['roles'], 'results': results,
                                                'delta': delta, 'vs_baseline': versus_base, 'rival': rival,
                                                'rival_score': rival_score, 'vs_rival': versus_rival})
        status = ', '.join(f'{arm} {row["status"]}' for arm, row in results.items() if row['status'] != 'ok')
        print(f'{key} | {seed} | {base} | {cand} | {versus_base} | {rival} {rival_score} | {versus_rival} | {status or "ok"}', flush=True)
        for row in results.values():
            if row['status'] == 'error':
                print(f'{row["error"]} ({row["log"]})', flush=True)
        failed |= not valid
    return int(failed)


def compare(a, b):
    return 'win' if a > b else 'loss' if a < b else 'tie'


if __name__ == '__main__':
    raise SystemExit(main())
