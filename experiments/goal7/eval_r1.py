#!/usr/bin/env python3
"""E4/E1 wrapper around eval_wb.py (iter4): same commands/baselines as eval_wb, but restricted to a subset of maps and
with a selectable baseline arm family.
usage: eval_r1.py run PREFIX BINARY --maps x02,x03,... [--seedsets ..] [--workers N] [--env K=V ...]
       eval_r1.py run PREFIX BINARY --exclude-maps x02,... (the other maps)
       eval_r1.py cmp PREFIX[,PREFIX2..] [--base wb|p3h] [--maps ..] [--seedsets ..]   (per map + pooled W/T/L, sums, sign test)
Arm dirs are PREFIX-<seedset>-<fam>; a prefix that already exists for a (seedset, fam) is skipped, so use a new prefix per batch."""
import json, subprocess, sys, re
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_wb as E

TAG = {'x': 'maquy19_x%02d_', 'm': 'br12_m%d_', 'y': 'br18_y%02d_'}


def tag(m):
    n = int(m[1:]); return TAG[m[0]] % n


def case_map(case):
    mm = re.match(r'maquy19_x(\d+)_', case)
    if mm: return 'x%02d' % int(mm.group(1))
    mm = re.match(r'br12_m(\d+)_', case)
    if mm: return 'm%d' % int(mm.group(1))
    mm = re.match(r'br18_y(\d+)_', case)
    return 'y%02d' % int(mm.group(1))


def opt(a, n, d): return a[a.index(n) + 1] if n in a else d


def run(prefix, binary, sets, workers, env, maps, exclude):
    D = E.D
    for s in sets:
        smq, sbr = E.SEEDS[s]
        for fam in E.FAMS:
            arm = f'{prefix}-{s}-{fam}'
            if (D / arm).exists(): print('exists, skip', arm, flush=True); continue
            cmd = list(json.loads((D / f'aa1-{fam}/manifest.json').read_text())['command'])
            i = cmd.index('--cases'); j = i + 1
            while not cmd[j].startswith('--'): j += 1
            cases = cmd[i + 1:j]
            if maps: cases = [c for c in cases if any(Path(c).name.startswith(tag(m)) for m in maps)]
            if exclude: cases = [c for c in cases if not any(Path(c).name.startswith(tag(m)) for m in exclude)]
            if not cases: continue
            cmd[i + 1:j] = cases
            cmd[cmd.index('--arm') + 1] = arm
            cmd[cmd.index('--binary') + 1] = binary
            cmd[cmd.index('--seeds') + 1] = smq if fam == 'mq' else sbr
            cmd[cmd.index('--workers') + 1] = workers
            cmd[cmd.index('--out') + 1] = str(D)
            cmd += ['--env', 'HEXUDON_WORK_BUDGET=1', *env]
            with (D / f'{arm}.log').open('w') as out:
                rc = subprocess.run([E.PY, *cmd], cwd=E.ROOT, stdout=out, stderr=subprocess.STDOUT).returncode
            print(arm, 'rc', rc, flush=True)


def base_arm(base, s, fam):
    return f'{E.BASE[s]}-{fam}' if base == 'wb' else f'p3h-{s}-{fam}'


def cmp(prefixes, sets, base, maps):
    rows = {}  # map -> [W,T,L,d1,d2,d3,tc1loss]
    pool = [0] * 7; detail = []
    for s in sets:
        for fam in E.FAMS:
            b = E.load(base_arm(base, s, fam))
            c = {}
            for p in prefixes: c.update(E.load(f'{p}-{s}-{fam}'))
            for case in sorted(c):
                m = case_map(case)
                if maps and m not in maps: continue
                if case not in b: continue
                if c[case]['status'] != 'ok' or b[case]['status'] != 'ok':
                    detail.append(f'{s} {case}: status {c[case]["status"]}/{b[case]["status"]}'); continue
                sb, sc = b[case]['score'], c[case]['score']
                d = [x - y for x, y in zip(sc, sb)]
                r = rows.setdefault(m, [0] * 7)
                k = 0 if sc > sb else 1 if sc == sb else 2
                r[k] += 1
                for i in range(3): r[3 + i] += d[i]
                r[6] += d[0] < 0
                if d != [0, 0, 0]: detail.append(f'{s} {m} {case.split("-")[-1]}: {d}')
    for m, r in sorted(rows.items()):
        print(f'{m:5s} W/T/L {r[0]}/{r[1]}/{r[2]}  dTC1/dTC2/dTC3 {r[3]}/{r[4]}/{r[5]}  TC1 losses {r[6]}')
        pool = [x + y for x, y in zip(pool, r)]
    print(f'POOLED W/T/L {pool[0]}/{pool[1]}/{pool[2]}  dTC1/dTC2/dTC3 {pool[3]}/{pool[4]}/{pool[5]}  TC1 losses {pool[6]}  '
          f'sign p={E.sign_p(pool[0], pool[2]):.4f}  n={sum(pool[:3])}')
    if '--detail' in sys.argv:
        for x in detail: print('  ', x)


if __name__ == '__main__':
    a = sys.argv[1:]
    sets = opt(a, '--seedsets', 's1,s2,s29,s30,s31').split(',')
    maps = opt(a, '--maps', '').split(',') if '--maps' in a else []
    if a[0] == 'run':
        env = a[a.index('--env') + 1:] if '--env' in a else []
        exc = opt(a, '--exclude-maps', '').split(',') if '--exclude-maps' in a else []
        run(a[1], a[2], sets, opt(a, '--workers', '3'), env, maps, exc)
        cmp(a[1].split(','), sets, 'wb' if 'p3h' not in a[2] else 'p3h', maps)
    else:
        cmp(a[1].split(','), sets, opt(a, '--base', 'wb'), maps)
