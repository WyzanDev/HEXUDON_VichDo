"""Run held-out lab matches on Modal (base / W95-H1 flags), one container (2 CPU) per case.

Usage: modal run experiments/goal7/holdout_modal.py --seed 777 --tag opp777 --out artifacts/holdout-lab/opp777
Reads every artifacts/holdout-lab/cases/ho_*.json locally, sends the case JSON to the container, writes
<label>-<tag>.json/.log into --out.
"""
import json
from pathlib import Path

import modal

BUNDLE = (Path(__file__).resolve().parents[2] / 'artifacts/br12-20261116/modal/bundle') if modal.is_local() else None
B = ['--native-router', '--multiplayer-topup', '--set', 'topup_floor=0.5', '--mp-handoff', '--history', 'inferred']
ARMS = {'base': B, 'st1': B + ['--station-weight', '1'], 'ler': B + ['--lambda-rollout']}

image = modal.Image.debian_slim(python_version='3.13').apt_install('g++').pip_install('requests')
if BUNDLE is not None:
    image = image.add_local_dir(str(BUNDLE), '/root/br12', copy=True)
app = modal.App('holdout-lab', image=image)


@app.function(cpu=2.0, memory=4096, timeout=2400)
def run_case(case_json, label, seed, arm):
    import subprocess
    work = Path('/root/br12/experiments/goal7/pvp-workspace')
    case = Path('/tmp') / f'{label}.json'
    case.write_text(case_json)
    out = Path('/tmp') / f'{label}-out.json'
    proc = subprocess.run(['python3', 'experiments/pvp_eval.py', '--case', str(case), '--output', str(out),
                           '--seed', str(seed), *ARMS[arm]], cwd=work, capture_output=True, text=True,
                          env={'OMP_NUM_THREADS': '1', 'PATH': '/usr/local/bin:/usr/bin:/bin'})
    return label, out.read_text() if out.exists() else None, proc.stdout + proc.stderr


@app.local_entrypoint()
def main(seed: int, tag: str, out: str, arm: str = 'base', only: str = ''):
    cases = sorted(Path('artifacts/holdout-lab/cases').glob('ho_*.json'))
    if only:
        cases = [c for c in cases if any(k in c.name for k in only.split(','))]
    dest = Path(out)
    dest.mkdir(parents=True, exist_ok=True)
    jobs = [(c.read_text(), c.stem, seed, arm) for c in cases]
    for label, result, log in run_case.starmap(jobs):
        (dest / f'{label}-{tag}.log').write_text(log)
        if result:
            (dest / f'{label}-{tag}.json').write_text(result)
        print(label, tag, json.loads(result)['score'] if result else 'FAILED', flush=True)
