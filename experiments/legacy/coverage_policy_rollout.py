"""Offline match beam using the normal planner under several configurations."""
from argparse import ArgumentParser
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'experiments/legacy')]

from compare_current_best import replay
from coverage_rollout import load_prefix
from hexudon.app.api import Settings
from hexudon.solvers.greedy import plan_day as greedy_day
from hexudon.core.models import Board, Kind
from hexudon.solvers.planning import plan, prepare_solver
from hexudon.core.records import read, save
from hexudon.core.simulator import next_roads
from practice_rollout import shortlist
from practice_trajectory import State, extend, load_hints, signature


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--fixture', required=True)
    parser.add_argument('--warm-run', action='append', required=True)
    parser.add_argument('--config', action='append', required=True)
    parser.add_argument('--prefix', action='append', default=[])
    parser.add_argument('--output', required=True)
    parser.add_argument('--width', type=int, default=2)
    parser.add_argument('--max-plans', type=int, default=24)
    args = parser.parse_args()
    if args.width < 1 or args.max_plans < 1:
        parser.error('Beam width and normal-planner call budget must be positive')
    fixture = Path(args.fixture)
    config = read(fixture)
    board = Board.from_json(config)
    digest = sha256(fixture.read_bytes()).hexdigest()
    matches = [read(path) for path in args.warm_run]
    roles = matches[0].get('agent_types', matches[0].get('roles'))
    if roles is None:
        parser.error('Warm matches must record vehicle roles')
    archives = []
    for match in matches:
        if match.get('agent_types', match.get('roles')) != roles:
            parser.error('Warm matches must use the same vehicle roles')
        if match.get('config', config) != config or match.get('fixture_sha256', digest) != digest:
            parser.error('Warm match fixture differs from the selected snapshot')
        archives.append(load_hints(board, roles, match)[1])
    beam = []
    for path in args.prefix:
        payload = read(path)
        beam.extend(load_prefix(board, roles, entry) for entry in (payload if isinstance(payload, list) else [payload]))
    if not beam:
        beam = [State(board.initial_agents(roles), (), frozenset(), 0, 0, ())]
    lengths = {len(state.rows) for state in beam}
    if len(lengths) != 1 or not 0 <= next(iter(lengths)) < len(board.day_steps):
        parser.error('Prefixes must end on the same day before the match finishes')
    first_day = len(beam[0].rows)
    settings = [Settings.load(path) for path in args.config]
    kernels = [prepare_solver(setting) for setting in settings]
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    snapshot = output.with_suffix('.source.py')
    snapshot.write_bytes(Path(__file__).read_bytes())
    fingerprints = {str(path.relative_to(ROOT)): sha256(path.read_bytes()).hexdigest()
                    for path in sorted((ROOT / 'hexudon').glob('*.py'))}
    metadata = dict(fixture=str(fixture), fixture_sha256=digest, roles=roles, parameters=vars(args),
                    source_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                    source_snapshot=str(snapshot), source_fingerprints=fingerprints,
                    configurations=[dict(path=path, seed=setting.seed, solver=setting.solver,
                                         planner=setting.planner, native_kernels=native)
                                    for path, setting, native in zip(args.config, settings, kernels)],
                    traffic='Own-team traffic scaled by fixture players', deadline_claim=False)
    print('experiment', vars(args), flush=True)
    pending, history = {}, []
    calls = 0
    began = monotonic()
    for day in range(first_day, len(board.day_steps)):
        expanded = [archive[day] for archive in archives]
        for slot, state in enumerate(beam):
            roads = next_roads(board, state.traffic)
            hints = []
            for continuation in pending.get(signature(state), []):
                if continuation['day'] == day:
                    candidate = extend(board, state, continuation['actions'], day)
                    if candidate is not None:
                        expanded.append(candidate)
                        hints.append((candidate.score(), continuation))
            continuation = max(hints, key=lambda entry: entry[0])[1] if hints else None
            greedy = greedy_day(board, state.agents, roads, board.day_steps[day], collected_brands=state.brands)
            fallback = extend(board, state, greedy.actions, day)
            if fallback is not None:
                expanded.append(fallback)
            for policy, setting in enumerate(settings):
                if calls >= args.max_plans:
                    break
                started = monotonic()
                calls += 1
                record = dict(day=day, slot=slot, policy=policy, input_score=list(state.score()))
                try:
                    result = plan(setting, board, [agent.copy() for agent in state.agents], roads,
                                  board.day_steps[day], day=day, collected_brands=state.brands,
                                  traffic_history=[Counter(counts) for counts in state.traffic],
                                  continuation=deepcopy(continuation))
                except subprocess.TimeoutExpired:
                    record.update(status='timeout', planning_seconds=monotonic() - started)
                    history.append(record)
                    continue
                candidate = extend(board, state, result.actions, day)
                record.update(planning_seconds=monotonic() - started,
                              status='valid' if candidate is not None else 'invalid')
                if candidate is not None:
                    expanded.append(candidate)
                    record['score'] = list(candidate.score())
                    future = getattr(result, 'continuation', None)
                    if future is not None:
                        pending.setdefault(signature(candidate), []).append(deepcopy(future))
                history.append(record)
                print('planned', record, flush=True)
        unique = {}
        for candidate in expanded:
            key = signature(candidate)
            if key not in unique or candidate.score() > unique[key].score():
                unique[key] = candidate
        candidates = list(unique.values())
        if day + 1 == len(board.day_steps):
            best = max(candidates, key=State.score)
            proof = replay(config, best.rows, roles, final=list(best.score()), full_record=False)
            save(output, {**metadata, 'score': list(best.score()), 'rows': best.rows, 'replay': proof,
                          'planner_calls': calls, 'history': history, 'elapsed_seconds': monotonic() - began})
            print('verified', best.score(), proof, flush=True)
            return
        forecasts = {}
        for candidate in candidates:
            next_day = day + 1
            roads = next_roads(board, candidate.traffic)
            greedy = greedy_day(board, candidate.agents, roads, board.day_steps[next_day],
                                collected_brands=candidate.brands)
            future = extend(board, candidate, greedy.actions, next_day)
            fuel = sum(agent.fuel for agent in candidate.agents if agent.kind == Kind.PATROL)
            forecasts[id(candidate)] = (*future.score()[:2], *candidate.score()[:2], fuel, future.portions)
        projected = sorted(candidates, key=lambda candidate: forecasts[id(candidate)], reverse=True)
        current = sorted(candidates, key=State.score, reverse=True)
        beam = shortlist([projected, current], args.width)
        save(output.with_suffix('.checkpoint.json'), {**metadata, 'next_day': day + 1,
             'beam': [dict(score=list(state.score()), rows=state.rows) for state in beam],
             'planner_calls': calls, 'history': history})
        print('retained', day + 1, [state.score() for state in beam], flush=True)


if __name__ == '__main__':
    main()
