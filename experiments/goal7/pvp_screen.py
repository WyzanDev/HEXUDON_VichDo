"""Run harness arms on the nine recorded three-team maps (frozen opponent occupancy) and audit each result.

Usage: WORKERS=4 python experiments/goal7/pvp_screen.py <arm>=<flags...> [<arm>=<flags...> ...]
Flags are passed to experiments/goal7/pvp-workspace/experiments/pvp_eval.py, comma separated, e.g.
  topup-x4=--native-router,--multiplayer-topup,--unbounded,--seconds,900,--scale,4
Outputs: artifacts/goal7/pvp-screen/<case>-<arm>.json/.log and summary.json (audited scores).
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
CODEX = ROOT / 'artifacts/pvp-research-20261116'
WORK = ROOT / 'experiments/goal7/pvp-workspace'
OUT = Path(os.environ.get('OUT', ROOT / 'artifacts/goal7/pvp-screen'))
PLAN = Path(os.environ.get('PLAN', CODEX / 'nine-map-topup-plan.json'))
sys.path.insert(0, str(CODEX))
from audit_fullmatch import audit  # noqa: E402


def run(case, arm, flags):
    target = OUT / f"{case['label']}-{arm}{os.environ.get('SUFFIX', '')}.json"
    if not target.exists():
        with target.with_suffix('.log').open('w') as log:
            subprocess.run([sys.executable, 'experiments/pvp_eval.py', '--case', case['path'], '--output', str(target),
                            '--seed', os.environ.get('SEED', '20261108'), *flags], cwd=WORK, stdout=log, stderr=subprocess.STDOUT)
    if not target.exists():
        return case['label'], arm, None
    return case['label'], arm, audit(Path(case['path']), target)


def main(argv):
    OUT.mkdir(parents=True, exist_ok=True)
    arms = dict((a.split('=', 1)[0], a.split('=', 1)[1].split(',')) for a in argv)
    cases = json.loads(PLAN.read_text())['cases']
    if os.environ.get('ONLY'):
        cases = [c for c in cases if any(key in c['label'] for key in os.environ['ONLY'].split(','))]
    summary_path = OUT / 'summary.json'
    summary = json.loads(summary_path.read_text()) if summary_path.exists() else {}
    with ThreadPoolExecutor(int(os.environ.get('WORKERS', '4'))) as pool:
        jobs = [pool.submit(run, c, a, f) for a, f in arms.items() for c in cases]
        for job in jobs:
            label, arm, result = job.result()
            summary.setdefault(arm + os.environ.get('SUFFIX', ''), {})[label] = result and {k: result[k] for k in
                                                             ('score', 'max_seconds', 'verified_days', 'overruns')}
            print(arm, label, result and result['score'], result and round(result['max_seconds'], 1), flush=True)
            summary_path.write_text(json.dumps(summary, indent=1))


if __name__ == '__main__':
    main(sys.argv[1:])
