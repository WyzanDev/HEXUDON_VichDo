"""Replay the local benchmark catalog and report the first two scoring criteria."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from compare_current_best import replay
from hexudon.core.models import Board
from hexudon.solvers.planning import seed_fingerprint
from hexudon.core.records import read, save
from hexudon.core.simulator import next_roads, simulate_day


def current_coverage(board, match, roles, full):
    agents = board.initial_agents(roles)
    traffic, counts, brands = [], [], set()
    portions = 0
    for day, row in enumerate(match['rows']):
        actions = row['plan']['actions'] if full else row['actions']
        actual = simulate_day(board, agents, next_roads(board, traffic), actions, board.day_steps[day])
        saved = row['result'] if full else row
        brands.update(actual.brands)
        counts.append(len(actual.brands))
        portions += actual.servings
        if set(saved['daily_brands']) != actual.brands or saved['score'] != [len(brands), sum(counts), portions]:
            raise ValueError(f'Current simulator disagrees with saved coverage or score on day {day + 1}')
        agents = actual.agents
        traffic.append(actual.traffic)
    return counts


def run_catalog(research):
    entries = {}
    controls = read(ROOT / 'artifacts/goal4/g4eval3.json')['results']
    for item in controls:
        group, question = item['label'].split('-', 1)
        group = {'prac': 'practice', 'mock': 'mock_test'}[group]
        entries['comparison-v1', group, question] = [(ROOT / item['run'] / 'result.json', True)]
    indexes = [ROOT / 'artifacts/map-verification-20261114/offline.json',
               research / 'current-mock-control.json']
    for name in ('practice-role-controls.json', 'solver-trials.json'):
        index = research / name
        if index.exists():
            indexes.append(index)
    for index in indexes:
        for item in read(index):
            key = item['dataset'], item['group'], item['question']
            entries.setdefault(key, []).append((ROOT / item['run'] / 'result.json', True))

    old_practice = ('comparison-v1', 'practice')
    entries[(*old_practice, 'Q02')] = entries[(*old_practice, 'Q01')].copy()
    for path in sorted(research.glob('Q*.json')):
        match = read(path)
        if not isinstance(match, dict) or not {'fixture', 'roles', 'score', 'replay', 'rows'} <= match.keys():
            continue
        question = path.name.split('-', 1)[0]
        key = ('maps-20261114', 'practice', question)
        if key in entries:
            entries[key].append((path, False))
    return entries


def audit(research):
    runs = run_catalog(research)
    result = []
    for snapshot in ('comparison-v1', 'maps-20261114'):
        directory = ROOT / 'benchmarks' / snapshot
        for item in read(directory / 'dataset.json'):
            group, question = item['group'], item['question']
            fixture = directory / item['input']
            digest = sha256(fixture.read_bytes()).hexdigest()
            if digest != item['sha256']:
                raise ValueError(f'Fixture hash mismatch for {fixture}')
            config = read(fixture)
            board = Board.from_json(config)
            available = {spot.brand for spot in board.spots.values() if spot.stocks > 0}
            ceiling = len(available), len(available) * len(board.day_steps)
            audited = []
            for path, full in runs.get((snapshot, group, question), []):
                match = read(path)
                if full and match['config'] != config:
                    raise ValueError(f'Config mismatch for {path}')
                if not full and (ROOT / match['fixture']).resolve() != fixture.resolve():
                    raise ValueError(f'Fixture path mismatch for {path}')
                if not full and match.get('fixture_sha256', digest) != digest:
                    raise ValueError(f'Research fixture hash mismatch for {path}')
                roles = match['agent_types'] if full else match['roles']
                score = match['final'] if full else match['score']
                proof = replay(config, match['rows'], roles, final=score, full_record=full)
                if not full and proof != match['replay']:
                    raise ValueError(f'Replay proof mismatch for {path}')
                counts = current_coverage(board, match, roles, full)
                audited.append((score, counts, roles, proof, path))
            row = {'snapshot': snapshot, 'group': group, 'question': question, 'game_id': item['game_id'],
                   'fixture': str(fixture.relative_to(ROOT)), 'fixture_sha256': digest,
                   'simulation_sha256': seed_fingerprint(board), 'ceiling': ceiling}
            if audited:
                score, daily, roles, proof, path = max(audited, key=lambda evidence: evidence[0])
                row.update(score=score, daily_types=daily, roles=roles, replay=proof,
                           gap=[limit - actual for limit, actual in zip(ceiling, score[:2], strict=True)],
                           run=str(path.resolve().relative_to(ROOT)))
            result.append(row)
    takamatsu = ROOT / 'benchmarks/takamatsu-2026'
    control_index = research / 'takamatsu-coverage-control.json'
    control_by_id = {item['id']: item for item in read(control_index)} if control_index.exists() else {}
    role_index = research / 'takamatsu-round1-role-controls.json'
    role_trials = read(role_index) if role_index.exists() else []
    solver_index = research / 'solver-trials.json'
    solver_trials = read(solver_index) if solver_index.exists() else []
    research_matches = []
    for path in sorted(research.glob('takamatsu-*.json')):
        match = read(path)
        if isinstance(match, dict) and {'fixture', 'fixture_sha256', 'roles', 'score', 'replay', 'rows'} <= match.keys():
            research_matches.append((path, match))
    for item in read(takamatsu / 'manifest.json')['fixtures']:
        fixture = takamatsu / item['input']
        digest = sha256(fixture.read_bytes()).hexdigest()
        if digest != item['input_sha256']:
            raise ValueError(f'Fixture hash mismatch for {fixture}')
        config = read(fixture)
        board = Board.from_json(config)
        available = {spot.brand for spot in board.spots.values() if spot.stocks > 0}
        ceiling = len(available), len(available) * len(board.day_steps)
        control = control_by_id.get(item['id'])
        row = {'snapshot': 'takamatsu-2026', 'group': 'external', 'question': item['id'],
               'game_id': item['id'], 'fixture': str(fixture.relative_to(ROOT)), 'fixture_sha256': digest,
               'simulation_sha256': seed_fingerprint(board), 'ceiling': ceiling}
        candidates = [control] if control else []
        if item['id'] == 'takamatsu-round1-match1':
            candidates.extend(role_trials)
        candidates.extend(trial for trial in solver_trials if trial['dataset'] == 'takamatsu-2026'
                          and trial['question'] == item['id'])
        verified = []
        for trial in candidates:
            path = ROOT / trial['run'] / 'result.json'
            match = read(path)
            score = trial.get('final', trial.get('score'))
            if match['config'] != config or score != match['final']:
                raise ValueError(f'Takamatsu control mismatch for {path}')
            proof = replay(config, match['rows'], match['agent_types'], final=score, full_record=True)
            daily = current_coverage(board, match, match['agent_types'], True)
            verified.append((score, daily, match['agent_types'], path, proof))
        for path, match in research_matches:
            if (ROOT / match['fixture']).resolve() != fixture.resolve():
                continue
            if match['fixture_sha256'] != digest:
                raise ValueError(f'Takamatsu research fixture hash mismatch for {path}')
            proof = replay(config, match['rows'], match['roles'], final=match['score'], full_record=False)
            if proof != match['replay']:
                raise ValueError(f'Takamatsu research replay proof mismatch for {path}')
            daily = current_coverage(board, match, match['roles'], False)
            verified.append((match['score'], daily, match['roles'], path, proof))
        if verified:
            score, daily, roles, path, proof = max(verified, key=lambda trial: trial[0])
            row.update(score=score, daily_types=daily,
                       roles=roles, replay=proof, run=str(path.relative_to(ROOT)),
                       gap=[limit - actual for limit, actual in zip(ceiling, score[:2], strict=True)])
        bounds_path = research / 'takamatsu-round1-brand-bounds.json'
        if item['id'] == 'takamatsu-round1-match1' and bounds_path.exists():
            bounds = read(bounds_path)
            bounds_source = bounds_path.with_suffix('.py')
            if bounds['fixture_sha256'] != digest or sha256(bounds_source.read_bytes()).hexdigest() != bounds['source_sha256']:
                raise ValueError('Takamatsu bound fixture or source fingerprint mismatch')
            with_tanker = max(case['time_upper'] for case in bounds['first_day_clear_roads']
                              if case['tanker_start_positions']) + ceiling[0] * (len(board.day_steps) - 1)
            without_tanker = bounds['no_tanker_full_coverage_fuel_lower_bound']['whole_match_coverage_upper']
            upper = [ceiling[0], max(with_tanker, without_tanker)]
            row.update(certified_upper=upper, certified_upper_source=str(bounds_path.relative_to(ROOT)))
            if verified:
                row['gap_to_certified_upper'] = [limit - actual for limit, actual in zip(upper, row['score'][:2], strict=True)]
        result.append(row)
    return result


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--research-dir', type=Path, default=ROOT / 'artifacts/coverage-20261114')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    rows = audit(args.research_dir.resolve())
    if args.output:
        save(args.output, {'traffic': 'Own-team traffic under each archived fixture', 'cases': rows})
    for row in rows:
        print(row['snapshot'], row['group'], row['question'], row.get('score'),
              'gaps', row.get('gap', 'unverified'))


if __name__ == '__main__':
    main()
