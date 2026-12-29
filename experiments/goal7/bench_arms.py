"""Run one solver arm over recorded PvP cases (frozen opponents) for paired multi-arm comparisons (24/11/2026).

Usage: python experiments/goal7/bench_arms.py --arm NAME --binary BIN [--park S] [--env K=V ...]
         --cases CASE.json[@roles] ... --seeds S ... [--actual-players] --out DIR
Writes DIR/NAME/<case>-<seed>/{summary.json, arm files}. Roles given after '@' (1 = tanker) are written into a
fixture copy under DIR/fixtures, so every arm uses the same fleet. Scoring and timing come from tools/benchmark_pvp.run_arm.
Compare arms with experiments/goal7/bench_arms_compare.py DIR BASE ARM...

--fixed-work (25/11/2026, deterministic evaluator): sets HEXUDON_FIXED_WORK=1 and PYTHONHASHSEED=0 for the solver
(a package that honours it, e.g. experiments/goal7/pkg-det), removes the replay's per-day kill timeout (monkeypatch of
maquy_replay's subprocess.run in this harness process; maquy_replay.py is unchanged) and keeps overrun days as
information (overrun_days, max wall) with status 'ok'. --workers N runs the cases of the arm in N parallel processes.
Every summary.json carries per-day action sha256 (from the DUMP replay file) and per-day wall seconds.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import multiprocessing
import importlib.util
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('benchmark_pvp', ROOT / 'tools/benchmark_pvp.py')
bench = importlib.util.module_from_spec(spec)
sys.path.insert(0, str(ROOT / 'experiments/goal7'))
spec.loader.exec_module(bench)


def fixture_for(spec_text, out):
    path, _, roles = spec_text.partition('@')
    path = (ROOT / path).resolve()
    case = json.loads(path.read_text())
    if not roles:
        return path, case
    case['roles'] = [int(ch) for ch in roles]
    if len(case['roles']) != len(case['config']['starts'] if 'starts' in case['config'] else case['roles']):
        raise ValueError(f'roles length mismatch for {path.name}')
    target = out / 'fixtures' / path.name
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(case)
    if not target.exists() or target.read_text() != text:
        tmp = target.with_suffix(f'.{os.getpid()}.tmp')
        tmp.write_text(text)
        tmp.replace(target)
    return target, case


def action_hashes(arm_dir, fixture):
    """Per-day sha256 of the submitted actions (canonical JSON) and of the whole match."""
    dump = arm_dir / fixture.name
    if not dump.exists():
        return None, None
    days = json.loads(dump.read_text())['days']
    per_day = [hashlib.sha256(json.dumps(d['actions'], separators=(',', ':')).encode()).hexdigest() for d in days]
    return per_day, hashlib.sha256(''.join(per_day).encode()).hexdigest()


def day_walls(arm_dir):
    path = arm_dir / 'days.jsonl'
    if not path.exists():
        return None
    return [round(json.loads(line)['validated_wall'], 3) for line in path.read_text().splitlines()]


def day_stages(arm_dir):
    """Solver-reported fixed-work stage seconds per day (pkg-det diagnostics), when present."""
    rows = []
    for f in sorted(arm_dir.glob('day*.stdout'), key=lambda p: int(p.stem[3:])):
        try:
            _lines = [l for l in f.read_text().splitlines() if l.strip() and '"actions"' in l]
            diag = json.loads(_lines[-1] if _lines else f.read_text()).get('diagnostics', {})
        except ValueError:
            rows.append(None)
            continue
        rows.append({'fixed_work': diag.get('fixed_work', False), 'seconds': round(diag.get('seconds', 0), 3),
                     'stages': diag.get('stages'), 'mc': (diag.get('mc') or {}).get('status'),
                     'tie': (diag.get('tie_rollout') or {}).get('status'),
                     'live_budget': diag.get('live_budget')})
    return rows


def no_kill_timeout():
    """Fixed-work mode: drop the replay's per-day solver kill timeout (harness-side monkeypatch only)."""
    import subprocess
    from types import SimpleNamespace
    import maquy_replay
    original = subprocess.run

    def run(*args, **kwargs):
        kwargs.pop('timeout', None)
        return original(*args, **kwargs)

    maquy_replay.subprocess = SimpleNamespace(run=run, TimeoutExpired=subprocess.TimeoutExpired)


def run_case(job):
    binary, fixture, case, seed, run_dir, park, actual_players, fixed_work, env = job
    for key, value in env.items():
        os.environ[key] = value
    if fixed_work:
        no_kill_timeout()
    run_dir.mkdir()
    row = bench.run_arm(binary, fixture, case, seed, run_dir / 'arm', park, actual_players=actual_players)
    row.update(case=fixture.stem, seed=seed, roles=case['roles'],
               fixture_sha256=hashlib.sha256(fixture.read_bytes()).hexdigest())
    row['day_action_sha256'], row['match_action_sha256'] = action_hashes(run_dir / 'arm', fixture)
    row['day_wall_s'] = day_walls(run_dir / 'arm')
    if fixed_work:
        row['fixed_work'] = True
        row['day_solver'] = day_stages(run_dir / 'arm')
        if row['status'] == 'late':  # overrunning daySeconds - 3 is allowed in fixed-work mode: info only
            row['status'] = 'ok'
        if 'late_days' in row:
            row['overrun_days'] = row.pop('late_days')
    (run_dir / 'summary.json').write_text(json.dumps(row, indent=2) + '\n')
    return row


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--arm', required=True)
    p.add_argument('--binary', required=True, type=Path)
    p.add_argument('--park', type=float)
    p.add_argument('--env', nargs='*', default=[])
    p.add_argument('--cases', nargs='+', required=True)
    p.add_argument('--seeds', nargs='+', type=int, required=True)
    p.add_argument('--actual-players', action='store_true')
    p.add_argument('--out', required=True, type=Path)
    p.add_argument('--fixed-work', action='store_true',
                   help='deterministic fixed-work replay: HEXUDON_FIXED_WORK=1, PYTHONHASHSEED=0, no kill timeout')
    p.add_argument('--workers', type=int, default=1, help='cases of this arm run in parallel processes')
    a = p.parse_args()
    out = a.out.resolve()
    arm_root = out / a.arm
    arm_root.mkdir(parents=True, exist_ok=False)
    env = {}
    for item in a.env:
        key, _, value = item.partition('=')
        env[key] = value
    if a.fixed_work:
        env.update(HEXUDON_FIXED_WORK='1', PYTHONHASHSEED='0')
    os.environ.update(env)
    binary = a.binary.resolve()
    (arm_root / 'manifest.json').write_text(json.dumps({
        'command': sys.argv, 'binary': str(binary), 'park': a.park, 'env': a.env, 'seeds': a.seeds,
        'actual_players': a.actual_players, 'fixed_work': a.fixed_work, 'workers': a.workers,
        'sources': bench.source_manifest(binary)}, indent=2) + '\n')
    print(f'arm {a.arm} -> {arm_root}', flush=True)
    jobs = []
    for spec_text in a.cases:
        fixture, case = fixture_for(spec_text, out)
        for seed in a.seeds:
            jobs.append((binary, fixture, case, seed, arm_root / f'{fixture.stem}-{seed}', a.park,
                         a.actual_players, a.fixed_work, env))

    def report(row):
        extra = f" overrun {row.get('overrun_days')}" if a.fixed_work else ''
        print(f"{a.arm} | {row.get('case')} | {row.get('seed')} | {row.get('score')} | {row['status']} | "
              f"max {row.get('max_validated_wall_s')} slack {row.get('min_slack_s')}{extra}", flush=True)

    if a.workers <= 1:
        for job in jobs:
            report(run_case(job))
        return
    # Separate processes: run_arm edits os.environ per case, so threads cannot share one interpreter.
    with ProcessPoolExecutor(a.workers, mp_context=multiprocessing.get_context('spawn')) as pool:
        for row in pool.map(run_case, jobs):
            report(row)


if __name__ == '__main__':
    main()
