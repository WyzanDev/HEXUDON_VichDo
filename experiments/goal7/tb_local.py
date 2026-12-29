"""Local runner for H-TB jobs (BR12_DIAGNOSIS.md 23.10), real deadline, WORKERS processes, skips finished tags."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / os.environ.get('WORKSPACE', 'experiments/goal7/pvp-workspace-tb')
B = ['--native-router', '--multiplayer-topup', '--set', 'topup_floor=0.5', '--mp-handoff', '--history', 'inferred']


def run(job, dest):
    case, tag, seed = job
    out = dest / f'{tag}.json'
    if out.exists():
        return tag, 'skip'
    tmp, log = dest / f'{tag}.partial.json', dest / f'{tag}.jsonl'
    for p in (tmp, log):
        p.unlink(missing_ok=True)
    with (dest / f'{tag}.log').open('w') as fh:
        subprocess.run([sys.executable, 'experiments/pvp_eval.py', '--case', str(ROOT / case), '--output', str(tmp),
                        '--seed', str(seed), *B, *os.environ.get('EXTRA', '--set tie_rollout=true').split()], cwd=WORK, stdout=fh,
                       stderr=subprocess.STDOUT, env={**os.environ, 'OMP_NUM_THREADS': '1'})
    if tmp.exists() and json.loads(tmp.read_text()).get('complete_match'):
        tmp.replace(out)
        return tag, json.loads(out.read_text())['score']
    return tag, 'FAILED'


def main(jobs, out):
    dest = Path(out).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    todo = json.loads(Path(jobs).read_text())
    with ThreadPoolExecutor(int(os.environ.get('WORKERS', '3'))) as pool:
        for tag, res in pool.map(lambda j: run(j, dest), todo):
            print(tag, res, flush=True)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
