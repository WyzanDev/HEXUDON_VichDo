"""Serial, replay-checked evaluation of isolated balanced-handoff candidates.

Supply fixtures explicitly. Saved prefix actions may initialize a diagnostic
window, but actions/observations after that window starts never enter planning.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hexudon.api import Settings
from hexudon.greedy import select_kinds
from hexudon.models import Board, road_statuses
from hexudon.planning import day_seed, plan, prepare_solver, seed_fingerprint
from hexudon.simulator import next_roads, simulate_day


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def source_hashes():
    paths = [*ROOT.glob('hexudon/*.py'), *ROOT.glob('experiments/native/*.cpp'), Path(__file__)]
    return {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}


def replay_equal(actual, expected):
    return ((actual.brands, actual.servings, actual.agents, actual.traffic, actual.stock)
            == (expected.brands, expected.servings, expected.agents, expected.traffic, expected.stock))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--board', type=Path, required=True)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--start-day', type=int, default=0)
    parser.add_argument('--days', type=int)
    parser.add_argument('--prefix-run', type=Path)
    parser.add_argument('--seed', type=int)
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--verbose', action='store_true')
    args = parser.parse_args()
    settings = Settings.load(args.config.resolve())
    if args.seed is not None:
        settings.seed = args.seed
    fixture = json.loads(args.board.read_text())
    board = Board.from_json(fixture)
    stop = len(board.day_steps) if args.days is None else args.start_day + args.days
    if not 0 <= args.start_day < stop <= len(board.day_steps):
        parser.error('Invalid evaluation window')
    if args.start_day and args.prefix_run is None:
        parser.error('--prefix-run required for a nonzero start day')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    hashes = source_hashes()
    prefix_hashes = {}
    if args.start_day:
        prefix_inputs = [args.prefix_run/f'days/day{day:02d}/plan.json'
                         for day in range(args.start_day)]
        prefix_inputs.append(args.prefix_run/f'days/day{args.start_day:02d}/observation.json')
        prefix_hashes = {str(p.resolve()): hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in prefix_inputs}
    manifest = dict(started_at=datetime.now(timezone.utc).isoformat(), source_sha256=hashes,
                    config_sha256=hashlib.sha256(args.config.read_bytes()).hexdigest(),
                    fixture_sha256=hashlib.sha256(args.board.read_bytes()).hexdigest(),
                    seed_config_sha256=seed_fingerprint(board), seed=settings.seed,
                    solver=settings.solver, planner=settings.planner,
                    start_day=args.start_day, stop_day=stop, solo=True,
                    traffic_model='own-team simulated traffic; no opponent policy',
                    prefix_run=None if args.prefix_run is None else str(args.prefix_run.resolve()),
                    prefix_sha256=prefix_hashes)
    args.output.with_suffix('.manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
    kernels = prepare_solver(settings)
    if args.prepare_only:
        print(json.dumps(kernels))
        return 0
    kinds = select_kinds(board, settings.planner.get('refuelers', 1),
                         settings.planner.get('role_policy', 'first'))
    agents = board.initial_agents(kinds)
    history, brands, rows, parts, daily_types, continuation = [], set(), [], 0, 0, None
    for day in range(args.start_day):
        actions = json.loads((args.prefix_run/f'days/day{day:02d}/plan.json').read_text())['actions']
        result = simulate_day(board, agents, next_roads(board, history), actions, board.day_steps[day])
        agents = result.agents
        history.append(result.traffic)
        brands.update(result.brands)
        parts += result.servings
        daily_types += len(result.brands)
    if args.start_day:
        observed = json.loads((args.prefix_run/f'days/day{args.start_day:02d}/observation.json').read_text())
        assert [asdict(a) for a in agents] == observed['agents'], 'Saved prefix state mismatch'
        assert next_roads(board, history) == road_statuses(observed), 'Saved prefix roads mismatch'
    manifest['initial_state'] = dict(agents=[asdict(a) for a in agents],
                                    roads=next_roads(board, history),
                                    history=[dict(row) for row in history], brands=sorted(brands),
                                    prefix_score=[len(brands), daily_types, parts], continuation=None)
    args.output.with_suffix('.manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
    for day in range(args.start_day, stop):
        steps = board.day_steps[day]
        roads = next_roads(board, history)
        start = time.perf_counter()
        candidate = plan(settings, board, agents, roads, steps, day=day, collected_brands=brands,
                         traffic_history=history, continuation=continuation)
        planned = time.perf_counter()-start
        start = time.perf_counter()
        result = simulate_day(board, agents, roads, candidate.actions, steps)
        validated = time.perf_counter()-start
        assert replay_equal(result, candidate.result), f'Planner replay mismatch day{day}'
        budgets = fixture.get('daySeconds')
        budget = budgets[day] - 3 if budgets else None
        labels = {spot.brand for spot in board.spots.values() if spot.stocks > 0}
        rows.append(dict(day=day, day_seed=day_seed(settings.seed, board, day), steps=steps,
                         start_agents=[asdict(a) for a in agents], roads=roads, actions=candidate.actions,
                         brands=sorted(result.brands), missing_brands=sorted(labels-result.brands),
                         parts=result.servings,
                         agents=[asdict(a) for a in result.agents], traffic=dict(result.traffic),
                         planning_seconds=planned, validation_seconds=validated, budget=budget,
                         exceeded=budget is not None and planned+validated>budget,
                         diagnostics=getattr(candidate, 'diagnostics', {})))
        agents = result.agents
        history.append(result.traffic)
        continuation = getattr(candidate, 'continuation', None)
        brands.update(result.brands)
        parts += result.servings
        daily_types += len(result.brands)
        report = dict(manifest=manifest, kernels=kernels, complete=day+1==stop,
                      complete_match=day+1==stop and args.start_day==0 and stop==len(board.day_steps),
                      final=[len(brands), daily_types, parts],
                      window_score=[len(set().union(*(set(r['brands']) for r in rows))),
                                    sum(len(r['brands']) for r in rows), sum(r['parts'] for r in rows)],
                      rows=rows)
        args.output.write_text(json.dumps(report, indent=2)+'\n')
        diagnostic = rows[-1]['diagnostics'].get('balanced_handoff', {})
        compact = {key: diagnostic[key] for key in ('calls', 'selected', 'distinct', 'proposal_count',
                                                   'elapsed_seconds') if key in diagnostic}
        print(json.dumps(dict(day=day, types=len(result.brands), parts=result.servings,
                              seconds=round(planned+validated, 3), budget=budget,
                              balanced=diagnostic if args.verbose else compact)), flush=True)
    assert hashes == source_hashes(), 'Sources changed during run'
    assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest() == sha
               for p, sha in prefix_hashes.items()), 'Prefix changed during run'
    print(json.dumps(dict(final=report['final'], window_score=report['window_score'],
                         complete_match=report['complete_match'], output=str(args.output))))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
