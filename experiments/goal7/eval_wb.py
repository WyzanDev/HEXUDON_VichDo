#!/usr/bin/env python3
"""Deterministic research evaluator on the pkg-wb baseline (25/11/2026).

usage: eval_wb.py PREFIX BINARY [--seedsets s1,s2,s29,s30,s31] [--workers 6] [--env K=V ...]
       eval_wb.py --compare PREFIX [--seedsets ...]
Runs a candidate package with --fixed-work and HEXUDON_WORK_BUDGET=1 (deterministic: one run per map-seed is enough,
load does not change actions) on the 160 map-seeds of det-eval-20261124 (32 maps x 5 seed sets), then compares it
with the pkg-wb baseline arms: per seed set and pooled W/T/L, sum dTC1/dTC2/dTC3, two-sided sign test, TC1 losses.
Acceptance follows TC1 > TC2 > TC3 (never trade TC2 for TC3). A candidate that changes timing must also pass a solo
budget check (bench_arms.py --workers 1, max day wall <= daySeconds - 3) before promotion.
Baseline identity check: eval_wb.py base-check experiments/goal7/pkg-wb/bin/c8_cluster_auto must tie 160/160."""
import json, subprocess, sys, math
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
D = ROOT / 'artifacts/live-maquy-20261119/runs/det-eval-20261124'
PY = str(ROOT / '.venv/bin/python')
SEEDS = {'s1': ('20261125', '20261127'), 's2': ('20261126', '20261128'), 's29': ('20261129', '20261129'),
         's30': ('20261130', '20261130'), 's31': ('20261131', '20261131'),
         's32': ('20261132', '20261132'), 's33': ('20261133', '20261133'), 's34': ('20261134', '20261134'), 's35': ('20261135', '20261135'), 's36': ('20261136', '20261136')}
BASE = {'s1': 'wb-solo-d99', 's2': 'wb-solo2-d99', 's29': 'wb-s29', 's30': 'wb-s30', 's31': 'wb-s31'}
FAMS = ['mq', 'br12', 'br18']


def opt(args, name, default):
    return args[args.index(name) + 1] if name in args else default


def run(prefix, binary, sets, workers, env):
    for s in sets:
        smq, sbr = SEEDS[s]
        for fam in FAMS:
            arm = f'{prefix}-{s}-{fam}'
            if (D / arm).exists():
                print('exists, skip', arm, flush=True)
                continue
            cmd = list(json.loads((D / f'aa1-{fam}/manifest.json').read_text())['command'])
            cmd[cmd.index('--arm') + 1] = arm
            cmd[cmd.index('--binary') + 1] = binary
            cmd[cmd.index('--seeds') + 1] = smq if fam == 'mq' else sbr
            cmd[cmd.index('--workers') + 1] = workers
            cmd += ['--env', 'HEXUDON_WORK_BUDGET=1', *env]
            with (D / f'{arm}.log').open('w') as out:
                rc = subprocess.run([PY, *cmd], cwd=ROOT, stdout=out, stderr=subprocess.STDOUT).returncode
            print(arm, 'rc', rc, flush=True)


def load(arm):
    return {r['case']: r for r in (json.loads(f.read_text()) for f in (D / arm).glob('*/summary.json'))}


def sign_p(w, l):
    n, k = w + l, min(w, l)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n) if n else 1.0


def compare(prefix, sets):
    pool = [0, 0, 0, 0, 0, 0, 0]
    for s in sets:
        t = [0, 0, 0, 0, 0, 0, 0]; diffs = []
        for fam in FAMS:
            b, c = load(f'{BASE[s]}-{fam}'), load(f'{prefix}-{s}-{fam}')
            for case in sorted(b):
                if case not in c or c[case]['status'] != 'ok':
                    diffs.append(f'{case}: MISSING/{c.get(case, {}).get("status")}'); continue
                sb, sc = b[case]['score'], c[case]['score']
                d = [x - y for x, y in zip(sc, sb)]
                t[0 if sc > sb else 1 if sc == sb else 2] += 1
                for i in range(3): t[3 + i] += d[i]
                t[6] += d[0] < 0
                if d != [0, 0, 0]: diffs.append(f'{case}: {d}')
        pool = [x + y for x, y in zip(pool, t)]
        print(f'== {s}: W/T/L {t[0]}/{t[1]}/{t[2]}  sum dTC1/dTC2/dTC3 {t[3]}/{t[4]}/{t[5]}  TC1 losses {t[6]}')
        for x in diffs: print('   ', x)
    print(f'== pooled {len(sets)} seed sets: W/T/L {pool[0]}/{pool[1]}/{pool[2]}  sum dTC1/dTC2/dTC3 '
          f'{pool[3]}/{pool[4]}/{pool[5]}  TC1 losses {pool[6]}  sign test p={sign_p(pool[0], pool[2]):.4f}')


if __name__ == '__main__':
    a = sys.argv[1:]
    env = a[a.index('--env') + 1:] if '--env' in a else []
    if '--env' in a: a = a[:a.index('--env')]
    sets = opt(a, '--seedsets', 's1,s2,s29,s30,s31').split(',')
    if a[0] == '--compare':
        compare(a[1], sets)
    else:
        run(a[0], a[1], sets, opt(a, '--workers', '6'), env)
        compare(a[0], sets)
