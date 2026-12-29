#!/usr/bin/env python3
"""Tiếp Sức (`tiepsuc`): room adapter for the bundled day planner in `solver/tiepsuc/`."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
from typing import Any


HERE = Path(__file__).resolve().parent
DEFAULT_PACKAGE = HERE / "tiepsuc"
DEFAULT_MEMORY = HERE.parent / "memory"

FAST = {'coverage_seeds': 6, 'alns_iterations': 96, 'prefix_points': 8, 'prefix_variants': 1, 'polish_rounds': 1,
        'swap_star_candidates': 32, 'master_columns': 64, 'master_work': 40000000, 'master_nodes': 3000000,
        'master_backbones': 1, 'patrol_beam_rounds': 1, 'patrol_beam_work': 2000000, 'patrol_local_iterations': 8,
        'exact_route_nodes': 500000, 'team_cover_states': 150000, 'team_cover_nodes': 100000, 'team_cover_tries': 12,
        'cover_handoff_keep': 24, 'cover_handoff_top_up': 3, 'cover_handoff_verify': 2, 'cover_handoff_rollout': 8,
        'final_restarts': 0, 'patrol_ils_iterations': 80, 'patrol_ils_final_iterations': 160}
FAST2 = {**FAST, 'coverage_seeds': 4, 'alns_iterations': 64, 'prefix_points': 0, 'cover_handoff_keep': 16,
         'cover_handoff_rollout': 4, 'master_work': 25000000, 'team_cover_states': 100000}
QUICK1 = {**FAST2, 'route_master': False, 'patrol_beam_rounds': 0, 'patrol_local_iterations': 0,
          'patrol_ils_iterations': 0, 'patrol_ils_final_iterations': 0, 'exact_route_steps': 0}
QUICK2 = {**QUICK1, 'coverage_seeds': 2, 'alns_iterations': 32, 'team_cover_states': 60000, 'team_cover_nodes': 60000,
          'team_cover_tries': 6, 'cover_handoff_keep': 12, 'cover_handoff_rollout': 4, 'cover_handoff_verify': 2}
QUICK3 = {**QUICK2, 'coverage_seeds': 1, 'alns_iterations': 16, 'team_cover_steps': 0, 'cover_handoff_keep': 8,
          'cover_handoff_rollout': 2, 'base_restarts': 0}
PROFILES = {'frozen': {}, 'fast2': FAST2, 'quick1': QUICK1, 'quick2': QUICK2, 'quick3': QUICK3}
SAFE_STAGES = {'greedy', 'continuation', 'coordinated', 'route_pool'}
DEFAULT_TIERS = 'quick3,quick1,frozen'


def should_emit(event: dict, tier_index: int, best_done_tier: int) -> bool:
    """Return whether a worker event is eligible for stdout."""
    if event.get('event') == 'done':
        return tier_index > best_done_tier
    return (event.get('event') == 'cp' and best_done_tier == -1 and tier_index == 0
            and event.get('stage') in SAFE_STAGES)


def agent_key(agents: list) -> list:
    """Agents as compared across days: kind and cell for all, fuel only for patrols (the refueler's reported
    fuel is not part of the rules, so the server and the planner may disagree on it)."""
    try:
        return [[int(k), int(p), int(f) if int(k) == 0 else 0] for k, p, f in agents]
    except (TypeError, ValueError):
        return []


def shared_memory_directory(explicit: Path | str | None = None) -> Path:
    """Use the same explicit/environment/room-directory precedence as sol.py."""
    root = str(HERE.parent.parent)
    if root not in sys.path:
        sys.path.insert(0, root)
    from room.gamelog import memory_directory
    return memory_directory(explicit)


def _gamelog_inputs(memory_dir: Path | None, game_id: str | None,
                    d: int) -> tuple[set[int], list[dict] | None, dict | None, str]:
    """Recover observations when another solver supplied the previous answer.

    Both simulators count all team agents occupying each road cell at the start
    of each step, including in-flight commands and refuelers. Thus replay
    road_stay is already the package's traffic Counter representation. Its
    next_roads consumer sums the last two days before averaging by players;
    these local observations remain a forecast, as with its own memory.
    """
    if memory_dir is None or not game_id:
        return set(), None, None, 'nomatch'
    # This adapter is also launched as an isolated standalone script.
    root = str(HERE.parent.parent)
    if root not in sys.path:
        sys.path.insert(0, root)
    from room.gamelog import prior_days

    days = prior_days(memory_dir, game_id, d)
    if not days:
        return set(), None, None, 'nomatch'
    brands = {int(brand) for record in days.values() for brand in record['brands']}
    slots = range(max(0, d - 2), d)
    history = ([{str(int(cell)): int(count) for cell, count in days.get(day, {}).get('road_stay', {}).items()}
                for day in slots] if any(day in days for day in slots) else None)
    return brands, history or None, None, 'nomatch→gamelog'


def memory_inputs(mem: dict, d: int, agents: list, *, memory_dir: Path | None = None,
                  game_id: str | None = None) -> tuple[set[int], list[dict] | None, dict | None, str]:
    """Recover prior-day planner state only when the observed agent state matches a predicted one."""
    if d == 0:
        return set(), [], None, 'day0'
    rec = mem.get('days', {}).get(str(d - 1))
    if not isinstance(rec, dict):
        return _gamelog_inputs(memory_dir, game_id, d)
    base = rec.get('base') if isinstance(rec.get('base'), dict) else {}
    observed = agent_key(agents)
    matches = [c for c in rec.get('candidates', [])
               if isinstance(c, dict) and observed and agent_key(c.get('end_agents') or []) == observed]
    if not matches:
        return _gamelog_inputs(memory_dir, game_id, d)
    picked = max(enumerate(matches), key=lambda pair: (
        pair[1].get('continuation') is not None, pair[1].get('tier', -1), pair[0]))[1]
    brands = set(base.get('brands') or []) | set(picked.get('brands') or [])
    base_history = base.get('history')
    history = ((base_history or []) + [picked.get('traffic', {})])[-2:]
    if base_history is None and d - 1 > 0:
        history = [picked.get('traffic', {})]
    continuation = picked.get('continuation')
    if not isinstance(continuation, dict) or continuation.get('day') != d:
        continuation = None
    if memory_dir is not None and game_id:
        from room.gamelog import prior_days
        previous = prior_days(memory_dir, game_id, d).get(d - 1)
        if previous is not None and previous['source'] != 'main':
            brands, history, _, _ = _gamelog_inputs(memory_dir, game_id, d)
            return brands, history, continuation, 'matched+gamelog'
    return brands, history, continuation, 'matched'


def config_digest(config: dict) -> str:
    raw = json.dumps(config, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


def memory_filename(game_id: str) -> str:
    return hashlib.sha256(game_id.encode('utf-8')).hexdigest()[:16] + '.json'


def empty_memory(game_id: str, config: dict) -> dict:
    return {'version': 1, 'game_id': game_id, 'config_sha': config_digest(config), 'days': {}}


def load_memory(path: Path, game_id: str, config: dict) -> dict:
    """Load matching planner memory, treating invalid files as empty."""
    try:
        mem = json.loads(Path(path).read_text(encoding='utf-8'))
        if (not isinstance(mem, dict) or mem.get('version') != 1 or mem.get('game_id') != game_id
                or mem.get('config_sha') != config_digest(config) or not isinstance(mem.get('days'), dict)):
            raise ValueError('memory identity mismatch')
        return mem
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return empty_memory(game_id, config)


def save_memory(path: Path, mem: dict) -> None:
    """Atomically replace a memory JSON file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(str(path) + '.tmp')
    tmp.write_text(json.dumps(mem, separators=(',', ':')), encoding='utf-8')
    os.replace(tmp, path)


def _windows_shim() -> None:
    """Apply the package's Windows native compilation compatibility shim."""
    if os.name != 'nt':
        return
    import shutil
    _orig = subprocess.run
    PYLIB = Path(sys.base_prefix) / 'libs'
    PYVER = f'python{sys.version_info.major}{sys.version_info.minor}'

    def _run(cmd, *a, **k):
        if isinstance(cmd, list) and cmd:
            c0 = str(cmd[0])
            if c0.lower().endswith(('g++', 'g++.exe')):
                cmd = list(cmd)
                if '-shared' in cmd:
                    cmd += ['-DMS_WIN64', '-static-libgcc', '-static-libstdc++', '-static', f'-L{PYLIB}', f'-l{PYVER}']
                r = _orig(cmd, *a, **k)
                if '-o' in cmd:
                    o = Path(cmd[cmd.index('-o') + 1])
                    if not o.exists() and Path(str(o) + '.exe').exists():
                        Path(str(o) + '.exe').replace(o)
                return r
            p = Path(c0)
            if p.is_file() and p.suffix.lower() != '.exe' and os.sep in str(p.resolve()):
                e = Path(str(p) + '.exe')
                if not e.exists() or e.stat().st_mtime < p.stat().st_mtime:
                    shutil.copy2(p, e)
                cmd = [str(e)] + list(cmd[1:])
        return _orig(cmd, *a, **k)
    subprocess.run = _run


def _import_package(package: Path):
    sys.path.insert(0, str(package.resolve()))
    _windows_shim()
    import solve
    return solve


def _settings(solve, profile: str):
    settings = solve.settings(None)
    settings.planner['search'].update(PROFILES[profile])
    return settings


def _types(state: dict, package: Path) -> int:
    solve = _import_package(package)
    from hexudon.models import Board
    from hexudon.greedy import select_kinds
    config = state['responses']['config']['data']
    board = Board.from_json(config)
    settings = solve.settings(None)
    kinds = select_kinds(board, settings.planner['refuelers'], settings.planner['role_policy'])
    print(json.dumps({'game_id': state['game_id'], 'types': kinds}, separators=(',', ':')), flush=True)
    return 0


def _prepare(package: Path, tiers: list[str]) -> int:
    solve = _import_package(package)
    started = time.monotonic()
    with solve.helper_policy(False):
        for tier in tiers:
            kernels = solve.prepare_solver(_settings(solve, tier))
            print(f'tiepsuc prepare: {tier} {time.monotonic() - started:.2f}s {kernels}', file=sys.stderr, flush=True)
    return 0


def _worker(profile: str, package: Path) -> int:
    solve = _import_package(package)
    from hexudon.models import Agent, Board, road_statuses
    from hexudon.planning import plan
    from hexudon.simulator import InvalidPlan, pad_day_actions, simulate_day

    job = json.load(sys.stdin)
    board = Board.from_json(job['config'])
    agents = [Agent.from_json({'kind': a[0], 'pos': a[1], 'fuel': a[2]}) for a in job['agents']]
    roads = {int(k): int(v) for k, v in job['roads'].items()}
    history = job.get('history')
    history = None if history is None else [Counter({int(k): int(v) for k, v in item.items()}) for item in history]
    started = time.monotonic()
    settings = _settings(solve, profile)

    def emit(candidate, stage: str, final: bool = False) -> None:
        try:
            padded = pad_day_actions(board, agents, roads, candidate.actions, job['steps'])
            result = simulate_day(board, agents, roads, padded, job['steps'])
        except InvalidPlan:
            return
        event = {'event': 'done' if final else 'cp', 'stage': 'done' if final else stage,
                 't': time.monotonic() - started, 'actions': padded,
                 'end_agents': [[int(a.kind), a.pos, a.fuel] for a in result.agents],
                 'brands': sorted(result.brands), 'servings': result.servings,
                 'traffic': {str(k): v for k, v in result.traffic.items()},
                 'continuation': getattr(candidate, 'continuation', None) if final else None}
        print(json.dumps(event, separators=(',', ':')), flush=True)

    try:
        with solve.helper_policy(False):
            cand = plan(settings, board, agents, roads, job['steps'], day=job['day'],
                        collected_brands=set(job['brands']), traffic_history=history,
                        continuation=job.get('continuation'), checkpoint=emit)
        emit(cand, 'done', final=True)
    except Exception as exc:
        print(f'tiepsuc worker error: {type(exc).__name__}: {exc}', file=sys.stderr, flush=True)
        return 1
    return 0


def _parse_tiers(value: str) -> list[str]:
    tiers = [part.strip() for part in value.split(',') if part.strip()]
    if not tiers or any(tier not in PROFILES for tier in tiers):
        raise argparse.ArgumentTypeError('tiers must be comma-separated profile names')
    return tiers


def _kill(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == 'nt':
        subprocess.run(['taskkill', '/F', '/T', '/PID', str(proc.pid)], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=False)
    else:
        proc.kill()


def _day(state: dict, tiers: list[str], memory_dir: Path, package: Path) -> int:
    config = state['responses']['config']['data']
    day_data = state['responses']['day']['data']
    d = int(day_data['day'])
    steps = int(config['daySteps'][d])
    game_id = state['game_id']
    agents = [[int(a.get('kind', a.get('type'))), int(a['pos']), int(a.get('fuel') or 0)] for a in day_data['agents']]
    roads = {str(int(t['pos'])): int(t['status']) for t in day_data.get('traffics', [])}
    path = memory_dir / memory_filename(game_id)
    mem = load_memory(path, game_id, config)
    brands, history, continuation, note = memory_inputs(mem, d, agents, memory_dir=memory_dir, game_id=game_id)
    print(f'tiepsuc memory: {note}', file=sys.stderr, flush=True)
    rec = {'base': {'brands': sorted(brands), 'history': history}, 'candidates': []}
    mem['days'][str(d)] = rec

    def remember() -> None:
        # Memory only improves later days; a write failure must never cost today's answer.
        try:
            save_memory(path, mem)
        except OSError as exc:
            print(f'tiepsuc memory: not saved ({type(exc).__name__})', file=sys.stderr, flush=True)

    remember()
    job = json.dumps({'config': config, 'agents': agents, 'roads': roads, 'steps': steps, 'day': d,
                      'brands': sorted(brands), 'history': history, 'continuation': continuation},
                     separators=(',', ':'))

    def feed(p: subprocess.Popen) -> None:
        # Written from a thread: a pipe write blocks until the worker has imported its package and reads stdin,
        # and the workers must start together.
        try:
            p.stdin.write(job)
            p.stdin.close()
        except OSError:
            pass

    workq: queue.Queue = queue.Queue()
    processes: list[subprocess.Popen] = []
    for index, tier in enumerate(tiers):
        cmd = [sys.executable, '-I', str(Path(__file__).resolve()), '_worker', '--profile', tier,
               '--package', str(package.resolve())]
        proc = subprocess.Popen(cmd, cwd=str(HERE.parent), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=None, text=True, encoding='utf-8', bufsize=1)
        processes.append(proc)
        threading.Thread(target=feed, args=(proc,), daemon=True).start()

        def reader(p=proc, i=index):
            try:
                for line in p.stdout:
                    try:
                        event = json.loads(line)
                        if isinstance(event, dict):
                            workq.put((i, event))
                    except json.JSONDecodeError:
                        continue
            finally:
                workq.put((i, None))
        threading.Thread(target=reader, daemon=True).start()

    best_done_tier = -1
    printed = 0
    finished = 0
    try:
        while finished < len(processes):
            index, event = workq.get()
            if event is None:
                finished += 1
                continue
            if not should_emit(event, index, best_done_tier):
                continue
            rec['candidates'].append({key: event.get(key) for key in
                                      ('end_agents', 'brands', 'traffic', 'continuation')} |
                                     {'tier': index, 'stage': event.get('stage')})
            remember()
            print(json.dumps({'game_id': game_id, 'day': d, 'actions': event['actions']}, separators=(',', ':')), flush=True)
            printed += 1
            if event.get('event') == 'done':
                best_done_tier = index
                if index == len(tiers) - 1:
                    break
    finally:
        for proc in processes:
            _kill(proc)
        for proc in processes:
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                _kill(proc)
    return 0 if printed else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    subs = parser.add_subparsers(dest='mode', required=True)
    for name in ('types', 'day', 'prepare', '_worker'):
        sub = subs.add_parser(name)
        if name in ('day', 'prepare'):
            sub.add_argument('--tiers', type=_parse_tiers, default=_parse_tiers(DEFAULT_TIERS))
        if name == 'day':
            sub.add_argument('--memory', type=Path)
        if name == '_worker':
            sub.add_argument('--profile', choices=PROFILES, required=True)
        sub.add_argument('--package', type=Path, default=DEFAULT_PACKAGE)
    args = parser.parse_args(argv)
    try:
        if args.mode == 'prepare':
            return _prepare(args.package, args.tiers)
        if args.mode == '_worker':
            return _worker(args.profile, args.package)
        state = json.load(sys.stdin)
        if args.mode == 'types':
            return _types(state, args.package)
        return _day(state, args.tiers, shared_memory_directory(args.memory), args.package)
    except Exception as exc:
        print(f'tiepsuc {args.mode} error: {type(exc).__name__}: {exc}', file=sys.stderr, flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
