"""H-MC (section 23): run --multi 4 matches on Modal and collect results plus candidate logs.

Usage: modal run experiments/goal7/mc_modal.py --jobs <jobs.json> --out <dir>
jobs: [[case_path, tag, seed], ...]; writes <tag>.json (pvp_eval result), <tag>.jsonl (candidate log), <tag>.log.
"""
import json
from pathlib import Path

import modal

BUNDLE = (Path(__file__).resolve().parents[2] / 'artifacts/br12-20261116/modal/bundle') if modal.is_local() else None
B = ['--native-router', '--multiplayer-topup', '--set', 'topup_floor=0.5', '--mp-handoff', '--history', 'inferred']

image = modal.Image.debian_slim(python_version='3.13').apt_install('g++').pip_install('requests')
if BUNDLE is not None:
    image = image.add_local_dir(str(BUNDLE), '/root/br12', copy=True)
app = modal.App('h-mc', image=image)


@app.function(cpu=2.0, memory=4096, timeout=6 * 3600)
def run(case_json, tag, seed):
    import subprocess
    work = Path('/root/br12/experiments/goal7/pvp-workspace')
    case = Path('/tmp/case.json')
    case.write_text(case_json)
    out, log = Path('/tmp/out.json'), Path('/tmp/log.jsonl')
    proc = subprocess.run(['python3', 'experiments/pvp_eval.py', '--case', str(case), '--output', str(out),
                           '--seed', str(seed), *B, '--multi', '4', '--multi-log', str(log)], cwd=work,
                          capture_output=True, text=True, env={'OMP_NUM_THREADS': '1', 'PATH': '/usr/local/bin:/usr/bin:/bin'})
    return (tag, out.read_text() if out.exists() else None, log.read_text() if log.exists() else '',
            proc.stdout[-4000:] + proc.stderr[-4000:])


@app.local_entrypoint()
def main(jobs: str, out: str):
    todo = json.loads(Path(jobs).read_text())
    dest = Path(out)
    dest.mkdir(parents=True, exist_ok=True)
    args = [(Path(c).read_text(), tag, seed) for c, tag, seed in todo if not (dest / f'{tag}.json').exists()]
    for tag, result, log, text in run.starmap(args):
        (dest / f'{tag}.log').write_text(text)
        (dest / f'{tag}.jsonl').write_text(log)
        if result:
            (dest / f'{tag}.json').write_text(result)
        print(tag, json.loads(result)['score'] if result else 'FAILED', flush=True)
