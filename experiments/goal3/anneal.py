"""Annealed suffix-LNS over whole Practice trajectories (Metropolis acceptance).

One chain per process. Each step destroys the match from a random day onward and rebuilds it with
traj3.py (trajectory beam + exact orienteering columns, no archived trajectory, random seed, random
base toll and an optional random road-rest toll pattern). The rebuilt match replaces the current one if
it keeps both coverage criteria at their maximum and passes Metropolis acceptance on total parts at
temperature T (T=0: accept only equal or better). The best match seen is kept and independently
verified at the end.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments'))
from audit_practice_goal import verify  # noqa: E402

GAMES = json.loads((ROOT / 'configs/games.json').read_text())['practice']
TRAJ = ROOT / 'experiments/goal3/traj3.py'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('question')
    p.add_argument('--start', type=Path, required=True, help='Initial verified match')
    p.add_argument('--temperature', type=float, required=True)
    p.add_argument('--minutes', type=float, required=True)
    p.add_argument('--seed', type=int, required=True)
    p.add_argument('--output-dir', type=Path, required=True)
    args = p.parse_args()
    q = args.question
    fixture = ROOT / f'benchmarks/comparison-v1/inputs/{GAMES[q]}.json'
    days = len(json.loads(fixture.read_text())['daySteps'])
    rng = random.Random(args.seed)
    out = args.output_dir
    out.mkdir(parents=True, exist_ok=True)
    current = out / 'current.json'
    shutil.copy(args.start, current)
    cur_score = json.loads(current.read_text())['score']
    best_score, best_path = list(cur_score), out / 'best.json'
    shutil.copy(current, best_path)
    target_types = cur_score[:2]
    deadline = time.time() + 60 * args.minutes
    step, log = 0, (out / 'chain.jsonl').open('a')
    while time.time() < deadline:
        step += 1
        start_day = rng.choice(range(1, days)) if rng.random() < 0.9 else 0
        params = ['--width', str(rng.choice((4, 5, 6))), '--iterations', '90', '--combinations', '10',
                  '--toll', str(rng.choice((3, 5, 8))), '--seed', str(rng.randrange(1 << 30)),
                  '--start-day', str(start_day), '--no-archive']
        rest = None
        if rng.random() < 0.6:
            rest = f"{rng.randrange(1 << 30)},{rng.choice((0.1, 0.2, 0.35))},{rng.choice((6, 12, 24))}"
            params += ['--rest', rest]
        proposal = out / f'proposal-{step}.json'
        began = time.time()
        try:
            subprocess.run([sys.executable, str(TRAJ), '--fixture', str(fixture), '--warm-run', str(current),
                            '--output', str(proposal), *params], check=True, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=1200)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            log.write(json.dumps({'step': step, 'error': type(exc).__name__}) + '\n')
            log.flush()
            continue
        new = json.loads(proposal.read_text())['score']
        delta = new[2] - cur_score[2]
        valid = new[:2] == target_types
        accept = valid and (delta >= 0 or (args.temperature > 0 and
                                           rng.random() < math.exp(delta / args.temperature)))
        row = {'step': step, 'start_day': start_day, 'rest': rest, 'proposal': new, 'current': cur_score,
               'accepted': accept, 'seconds': round(time.time() - began, 1)}
        if accept:
            shutil.copy(proposal, current)
            cur_score = new
            if tuple(new) > tuple(best_score):
                best_score = list(new)
                shutil.copy(proposal, best_path)
                row['new_best'] = True
        proposal.unlink()
        log.write(json.dumps(row) + '\n')
        log.flush()
    proof = verify(best_path, fixture)
    summary = {'question': q, 'temperature': args.temperature, 'steps': step, 'start_score': json.loads(
        args.start.read_text())['score'], 'best': proof}
    (out / 'summary.json').write_text(json.dumps(summary, indent=1) + '\n')
    print(json.dumps(summary), flush=True)


if __name__ == '__main__':
    main()
