#!/usr/bin/env python3
"""Frozen Stage 4 single-source (W95), offline and independent of project configuration.

    python3 solve.py --prepare-only
    python3 solve.py --board /path/to/map.json --output result.json --check
    python3 solve.py --doctor

Linux reference environment and source hashes are recorded in release.py. CPython >=3.11, g++ with
C++17 and the matching CPython development headers are required. All Python imports are stdlib-only.
Maps are supplied externally. No credentials, API client, network operations or config files are used.

Default reproduction mode retains the solver's fixed iteration/node/work limits and removes native
helper wall timeouts, so a slower computer does not silently select a fallback. It is NOT a deadline
measurement. --runtime-guards restores the original 5-30 second helper guards for competition profiling.
Run matches serially. Exact replication also depends on the recorded Python/compiler environment.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import time
from types import SimpleNamespace

from hexudon.greedy import select_kinds
from hexudon.models import Board
from hexudon.planning import day_seed, plan, prepare_solver, seed_fingerprint
from hexudon.simulator import next_roads, simulate_day

# Algorithm parameters from the latest fully validated W95 profile are inserted below.
FROZEN_PROFILE = {'solver': 'portfolio',
 'seed': 20261108,
 'planner': {'refuelers': 1,
             'refuel_threshold': 0.25,
             'role_policy': 'first',
             'search': {'coverage_seeds': 12,
                        'alns_iterations': 256,
                        'coverage_beam_width': 96,
                        'coverage_beam_branches': 16,
                        'destroy_fraction': 0.2,
                        'local_candidates': 32,
                        'rescue_candidates': 48,
                        'exchange_candidates': 48,
                        'exchange_rounds': 3,
                        'alns_acceptance': 'sa',
                        'alns_temperature': 3,
                        'alns_weight_decay': 0.08,
                        'alns_adaptive_destroy': True,
                        'polish_rounds': 3,
                        'swap_star_candidates': 64,
                        'swap_star_insertions': 2,
                        'cluster_optimization': True,
                        'route_master': True,
                        'master_columns': 128,
                        'master_nodes': 8000000,
                        'master_work': 120000000,
                        'prefix_points': 32,
                        'prefix_variants': 2,
                        'solo_columns': 12,
                        'patrol_dp_rounds': 0,
                        'patrol_dp_targets': 14,
                        'patrol_dp_variants': 2,
                        'patrol_dp_keep': 4,
                        'patrol_dp_work': 20000000,
                        'fragment_windows': 0,
                        'fragment_steps': 80,
                        'base_restarts': 1,
                        'patrol_beam_rounds': 2,
                        'patrol_beam_width': 1024,
                        'patrol_beam_keep': 16,
                        'patrol_beam_work': 5000000,
                        'terminal_access': True,
                        'master_backbones': 2,
                        'pareto_routes': False,
                        'master_terminal': False,
                        'post_beam_master': 0,
                        'refuel_points': 6,
                        'beam_pareto_edges': 0,
                        'beam_all_refuel_prefixes': True,
                        'tail_reposition_rounds': 0,
                        'lookahead_candidates': 0,
                        'lookahead_slack': 2,
                        'patrol_local_iterations': 16,
                        'native_search': True,
                        'patrol_select_orders': 0,
                        'patrol_select_width': 128,
                        'patrol_select_keep': 4,
                        'beam_forecast': 4,
                        'beam_quota': True,
                        'lookahead_strength': 0,
                        'lookahead_horizon': 1,
                        'lookahead_state_diversity': False,
                        'rendezvous_width': 0,
                        'rendezvous_keep': 8,
                        'rendezvous_service_points': 12,
                        'alns_legacy_seed': False,
                        'beam_portfolio': False,
                        'short_route_steps': 105,
                        'short_route_work': 4000000,
                        'handoff_candidates': 5,
                        'handoff_steps': 105,
                        'handoff_slack': 0,
                        'handoff_work': 300000,
                        'joint_tanker_alternatives': 0,
                        'joint_tanker_max_fuel': 96,
                        'joint_tanker_width': 128,
                        'patrol_ils_iterations': 160,
                        'patrol_ils_min_steps': 106,
                        'patrol_ils_relocate': False,
                        'handoff_reuse': True,
                        'handoff_single_player': True,
                        'route_polish_last_day': False,
                        'route_polish_guard': True,
                        'patrol_ils_final_iterations': 480,
                        'route_polish_guard_selective': True,
                        'final_restarts': 1,
                        'timeline_tanker': False,
                        'exact_route_steps': 140,
                        'exact_route_nodes': 1500000,
                        'exact_route_slack': 1,
                        'exact_route_top': 3,
                        'exact_route_unguarded': True,
                        'coverage_repair_rounds': 0,
                        'refuel_boundary_detection': False,
                        'team_cover_steps': 105,
                        'team_cover_states': 400000,
                        'team_cover_nodes': 300000,
                        'team_cover_solutions': 12,
                        'team_cover_tries': 24,
                        'team_cover_levels': 3,
                        'cover_handoff_steps': 95,
                        'cover_handoff_keep': 96,
                        'cover_handoff_top_up': 6,
                        'cover_handoff_verify': 4,
                        'cover_handoff_rollout': 32,
                        'single_source_skips_short_routes': True}}}


def digest(value):
    data = json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    return hashlib.sha256(data).hexdigest()


def verify_sources():
    import release
    root = Path(__file__).resolve().parent
    bad = [name for name, expected in release.SOURCE_SHA256.items()
           if not (root/name).is_file() or hashlib.sha256((root/name).read_bytes()).hexdigest() != expected]
    if bad:
        raise RuntimeError('Release source mismatch: ' + ', '.join(bad))


def doctor():
    compiler = shutil.which('g++')
    return dict(python=sys.version, executable=sys.executable, compiler=compiler,
                compiler_version=None if not compiler else subprocess.run(
                    [compiler, '--version'], capture_output=True, text=True, check=True).stdout.splitlines()[0],
                python_headers=(Path(sysconfig.get_paths()['include'])/'Python.h').exists())


@contextmanager
def helper_policy(runtime_guards):
    if runtime_guards:
        yield
        return
    original = subprocess.run

    def fixed_work_run(*args, **kwargs):
        kwargs.pop('timeout', None)
        return original(*args, **kwargs)

    subprocess.run = fixed_work_run
    try:
        yield
    finally:
        subprocess.run = original


def settings(seed=None):
    profile = deepcopy(FROZEN_PROFILE)
    if seed is not None:
        profile['seed'] = seed
    return SimpleNamespace(**profile)


def run_match(board, selected, days=None):
    kinds = select_kinds(board, selected.planner['refuelers'], selected.planner['role_policy'])
    count = len(board.day_steps) if days is None else days
    if not 1 <= count <= len(board.day_steps):
        raise ValueError('--days must be within the map day count')
    agents = board.initial_agents(kinds)
    history, brands, continuation, daily_types, servings, rows, trajectory = [], set(), None, 0, 0, [], []
    for day, steps in enumerate(board.day_steps[:count]):
        roads = next_roads(board, history)
        started = time.perf_counter()
        candidate = plan(selected, board, agents, roads, steps, day=day, collected_brands=brands,
                         traffic_history=history, continuation=continuation)
        planned = time.perf_counter() - started
        started = time.perf_counter()
        replay = simulate_day(board, agents, roads, candidate.actions, steps)
        validated = time.perf_counter() - started
        expected = candidate.result
        if ((replay.brands, replay.servings, replay.agents, replay.traffic)
                != (expected.brands, expected.servings, expected.agents, expected.traffic)):
            raise RuntimeError(f'Planner/replay mismatch at day {day}')
        cars = [dict(kind=int(a.kind), pos=a.pos, fuel=a.fuel) for a in replay.agents]
        traffic = {str(k): v for k, v in replay.traffic.items()}
        trajectory.append(dict(day=day, actions=candidate.actions, agents=cars, traffic=traffic))
        brands.update(replay.brands)
        daily_types += len(replay.brands)
        servings += replay.servings
        rows.append(dict(day=day, steps=steps, day_seed=day_seed(selected.seed, board, day),
                         actions=candidate.actions, daily_brands=sorted(replay.brands),
                         daily_types=len(replay.brands), servings=replay.servings, end_agents=cars,
                         traffic_counts=traffic, runtime=dict(planning_seconds=planned, validation_seconds=validated),
                         diagnostics=getattr(candidate, 'diagnostics', {})))
        agents = replay.agents
        history.append(replay.traffic)
        continuation = getattr(candidate, 'continuation', None)
        print(f'Day {day}: {len(replay.brands)} types, {replay.servings} servings, '
              f'{planned + validated:.2f}s', file=sys.stderr, flush=True)
    return dict(solver=selected.solver, seed=selected.seed, profile_sha256=digest(FROZEN_PROFILE),
                seed_config_sha256=seed_fingerprint(board), agent_types=kinds,
                complete_match=count == len(board.day_steps), traffic_note='Own-team traffic forecast.',
                final=[len(brands), daily_types, servings], trajectory_sha256=digest(trajectory), rows=rows)


def check_reference(result):
    import release
    cases = [case for case in release.CASES
             if case['seed_config_sha256'] == result['seed_config_sha256'] and case['seed'] == result['seed']]
    if not cases:
        return dict(status='unknown input', matched=False, message='No recorded reference for this board/seed.')
    if not result['complete_match']:
        return dict(status='partial match', matched=False)
    scores = [case['score'] for case in cases]
    same_score = any(result['final'] == score for score in scores)
    same_trace = any(result['trajectory_sha256'] == case['trajectory_sha256'] for case in cases)
    return dict(status='match' if same_score and same_trace else 'mismatch', matched=same_score and same_trace,
                labels=[case['label'] for case in cases], expected_scores=scores,
                score_matches=same_score, trajectory_matches=same_trace)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--board', help='External HEXUDON map JSON')
    parser.add_argument('--output', help='Write the full offline result here')
    parser.add_argument('--seed', type=int, default=FROZEN_PROFILE['seed'])
    parser.add_argument('--days', type=int, help='First N days, for a partial smoke check only')
    parser.add_argument('--check', action='store_true', help='Compare full score AND trajectory with release references')
    parser.add_argument('--prepare-only', action='store_true', help='Compile active kernels and exit')
    parser.add_argument('--doctor', action='store_true', help='Print reference/local prerequisites and exit')
    parser.add_argument('--runtime-guards', action='store_true', help='Restore native helper wall guards; may affect scores')
    args = parser.parse_args(argv)
    verify_sources()
    if args.doctor:
        import release
        print(json.dumps(dict(local=doctor(), reference=release.REFERENCE_ENV), indent=2))
        return 0
    if not args.prepare_only and (not args.board or not args.output):
        parser.error('--board and --output are required unless --prepare-only or --doctor is used')
    selected = settings(args.seed)
    with helper_policy(args.runtime_guards):
        kernels = prepare_solver(selected)
        if args.prepare_only:
            print(json.dumps(dict(solver=selected.solver, kernels=kernels), indent=2))
            return 0
        board = Board.from_json(json.loads(Path(args.board).read_text()))
        result = run_match(board, selected, args.days)
    result['native_helper_policy'] = 'original wall guards' if args.runtime_guards else 'fixed work, no wall guards'
    result['environment'] = doctor()
    result['reference_check'] = check_reference(result) if args.check else None
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(dict(output=str(output), final=result['final'], reference_check=result['reference_check'])))
    return 2 if args.check and not result['reference_check']['matched'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
