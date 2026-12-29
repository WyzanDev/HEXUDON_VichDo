"""Run BR12 frozen-opponent matches on Modal, one container (2 CPU) per match.

Usage: modal run experiments/goal7/br12_modal.py --jobs artifacts/br12-20261116/modal-jobs.json --out <dir>
jobs: JSON list of [label, arm, seed]. Each result <label>-<arm>-<seed>.json/.log is written to <dir>.
The image contains the unpacked bundle (artifacts/br12-20261116/modal/bundle = colab/br12-colab.tar.gz).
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
app = modal.App('br12-phase-b', image=image)


@app.function(cpu=2.0, memory=4096, timeout=1800)
def run_match(label, arm, seed):
    import subprocess
    work = Path('/root/br12/experiments/goal7/pvp-workspace')
    case = Path('/root/br12/artifacts/br12-20261116/inputs') / f'{label}.json'
    out = Path('/tmp') / f'{label}-{arm}-{seed}.json'
    env = {'OMP_NUM_THREADS': '1', 'PATH': '/usr/local/bin:/usr/bin:/bin'}
    proc = subprocess.run(['python3', 'experiments/pvp_eval.py', '--case', str(case), '--output', str(out),
                           '--seed', str(seed), *ARMS[arm]], cwd=work, capture_output=True, text=True, env=env)
    return label, arm, seed, out.read_text() if out.exists() else None, proc.stdout + proc.stderr


@app.local_entrypoint()
def main(jobs: str, out: str):
    todo = [tuple(j) for j in json.loads(Path(jobs).read_text())]
    dest = Path(out)
    dest.mkdir(parents=True, exist_ok=True)
    for label, arm, seed, result, log in run_match.starmap(todo, return_exceptions=False):
        (dest / f'{label}-{arm}-{seed}.log').write_text(log)
        if result:
            (dest / f'{label}-{arm}-{seed}.json').write_text(result)
        print(label, arm, seed, 'ok' if result else 'FAILED', flush=True)
