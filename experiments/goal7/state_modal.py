"""Step 2 (section 20): run single days from base's day-start states on Modal at x1 and x8 budgets.

Usage: modal run experiments/goal7/state_modal.py --jobs artifacts/holdout-lab/step2/jobs.json --out artifacts/holdout-lab/step2
jobs: [[case_path, tag, seed, day, scale], ...] where case_path is a state case written by holdout_state_cases().
"""
import json
from pathlib import Path

import modal

BUNDLE = (Path(__file__).resolve().parents[2] / 'artifacts/br12-20261116/modal/bundle') if modal.is_local() else None
B = ['--native-router', '--multiplayer-topup', '--set', 'topup_floor=0.5', '--mp-handoff', '--history', 'inferred']

image = modal.Image.debian_slim(python_version='3.13').apt_install('g++').pip_install('requests')
if BUNDLE is not None:
    image = image.add_local_dir(str(BUNDLE), '/root/br12', copy=True)
app = modal.App('holdout-step2', image=image)


@app.function(cpu=2.0, memory=4096, timeout=3600)
def run_day(case_json, tag, seed, day, scale):
    import subprocess
    work = Path('/root/br12/experiments/goal7/pvp-workspace')
    case = Path('/tmp/case.json')
    case.write_text(case_json)
    out = Path('/tmp/out.json')
    extra = [] if scale == 1 else ['--unbounded', '--seconds', '900', '--scale', str(scale)]
    proc = subprocess.run(['python3', 'experiments/pvp_eval.py', '--case', str(case), '--output', str(out),
                           '--seed', str(seed), '--state-day', str(day), *B, *extra], cwd=work,
                          capture_output=True, text=True, env={'OMP_NUM_THREADS': '1', 'PATH': '/usr/local/bin:/usr/bin:/bin'})
    return tag, out.read_text() if out.exists() else None, proc.stdout + proc.stderr


@app.local_entrypoint()
def main(jobs: str, out: str):
    todo = json.loads(Path(jobs).read_text())
    dest = Path(out)
    dest.mkdir(parents=True, exist_ok=True)
    args = [(Path(c).read_text(), tag, seed, day, scale) for c, tag, seed, day, scale in todo]
    for tag, result, log in run_day.starmap(args):
        (dest / f'{tag}.log').write_text(log)
        if result:
            (dest / f'{tag}.json').write_text(result)
            r = json.loads(result)['rows'][0]
            print(tag, 'types', len(r['brands']), 'parts', r['portions'], 'seconds', round(r['seconds'], 1), flush=True)
        else:
            print(tag, 'FAILED', flush=True)
