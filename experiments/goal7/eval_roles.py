#!/usr/bin/env python3
"""E1 role sweep driver (iter5). usage: eval_roles.py SEEDSET OUTDIR [--workers N] [--stage A|B] [--binary PATH] [--env K=V ...]
Runs, for every alternative-roles index k, one bench_arms arm per fam with cases 'path@bits'. Arm = rl{k:02d}-{seedset}-{fam}.
Alternatives are listed in ROLES (map -> list of bit strings). Skips arms that already exist."""
import json, subprocess, sys, itertools
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_wb as E
import eval_r1 as R

def singles(n, cur):
    return [''.join('1' if i == j else '0' for i in range(n)) for j in range(n)]
def pairs(n):
    return [''.join('1' if i in c else '0' for i in range(n)) for c in itertools.combinations(range(n), 2)]
def bits(n, idx): return ''.join('1' if i in idx else '0' for i in range(n))

# current roles per map
CUR = {'x06':'10000','m12':'10000','m10':'100000','m8':'10000','x04':'10000','m11':'10000','x05':'10000','x10':'100000',
       'y07':'110000','x03':'00011','y02':'00001010'}
ROLES = {}
for m in ['x06','m12','m10','m8','x04','m11','x05','x10','y07']:
    n = len(CUR[m]); ROLES[m] = [b for b in singles(n, CUR[m]) if b != CUR[m]]
ROLES['x03'] = [b for b in pairs(5) if b != CUR['x03']]            # includes Vu's 01010
ROLES['y02'] = [bits(8, s) for s in ({2,4}, {4,7}, {6,7}, {2,6})]

def main():
    a = sys.argv[1:]
    s, out = a[0], Path(a[1])
    workers = R.opt(a, '--workers', '3')
    binary = R.opt(a, '--binary', 'experiments/goal7/pkg-wb/bin/c8_cluster_auto')
    env = a[a.index('--env') + 1:] if '--env' in a else ['HEXUDON_WB_TIE_DEPTH=99']
    if '--env' in a: a = a[:a.index('--env')]
    global ROLES
    if '--roles-json' in a: ROLES = json.loads(Path(R.opt(a, '--roles-json', '')).read_text())
    pre = R.opt(a, '--prefix', 'rl')
    smq, sbr = E.SEEDS[s]
    K = max(len(v) for v in ROLES.values())
    out.mkdir(parents=True, exist_ok=True)
    (out / 'ROLES.json').write_text(json.dumps(ROLES))
    for k in range(K):
        for fam in E.FAMS:
            arm = f'{pre}{k:02d}-{s}-{fam}'
            if (out / arm).exists(): print('exists, skip', arm, flush=True); continue
            cmd = list(json.loads((E.D / f'aa1-{fam}/manifest.json').read_text())['command'])
            i = cmd.index('--cases'); j = i + 1
            while not cmd[j].startswith('--'): j += 1
            cases = []
            for c in cmd[i + 1:j]:
                p = c.split('@')[0]
                for m, lst in ROLES.items():
                    if Path(p).name.startswith(R.tag(m)) and k < len(lst): cases.append(f'{p}@{lst[k]}')
            if not cases: continue
            cmd[i + 1:j] = cases
            cmd[cmd.index('--arm') + 1] = arm
            cmd[cmd.index('--binary') + 1] = binary
            cmd[cmd.index('--seeds') + 1] = smq if fam == 'mq' else sbr
            cmd[cmd.index('--workers') + 1] = workers
            cmd[cmd.index('--out') + 1] = str(out)
            cmd += ['--env', 'HEXUDON_WORK_BUDGET=1', *env]
            with (out / f'{arm}.log').open('w') as lg:
                rc = subprocess.run([E.PY, *cmd], cwd=E.ROOT, stdout=lg, stderr=subprocess.STDOUT).returncode
            print(arm, 'rc', rc, flush=True)
    print('ROLES_DONE', flush=True)

if __name__ == '__main__': main()
