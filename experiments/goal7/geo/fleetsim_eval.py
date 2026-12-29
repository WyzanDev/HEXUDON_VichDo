"""Run fleetsim (C++) on every case and score its tanker pick against replay labels (pos.log)."""
import json, re, subprocess, sys, glob, time
from collections import defaultdict
from pathlib import Path
EXE = Path(__file__).with_name('fleetsim')
def run(path, R=8):
    c = json.load(open(path))['config']; m = c['map']
    buf = [f"{m['width']} {m['height']}", ' '.join(str(x) for row in m['cells'] for x in row), str(len(c['spots']))]
    buf += [f"{s['pos']} {s['brand']} {s['stocks']}" for s in c['spots']]
    buf += [str(len(c['agents'])), ' '.join(map(str, c['agents'])), str(c['fuelLimits']), str(len(c['daySteps'])),
            ' '.join(map(str, c['daySteps'])), f'{R} 1']
    out = subprocess.run([str(EXE)], input='\n'.join(buf), text=True, capture_output=True, check=True).stdout
    return {int(l.split()[0]): tuple(float(x.split('=')[1]) for x in l.split()[1:]) for l in out.strip().splitlines()}
lab = defaultdict(dict)
for line in open(sys.argv[1]):
    m = re.match(r'(\S+)@([01]+) \S+ SCORE \[(\d+), (\d+), (\d+)\]', line)
    if m: lab[m.group(1).split('/')[-1]][m.group(2).index('1')] = tuple(map(int, m.group(3, 4, 5)))
files = sum((sorted(glob.glob(f'/home/ubuntu/Documents/PROCON/{d}/*.json')) for d in
             ['artifacts/live-maquy-20261119/inputs', 'artifacts/br12-20261116/inputs', 'artifacts/live-br-20261118/inputs']), [])
w = l = t = d2 = d3 = hit = 0; t0 = time.time()
for f in files:
    name = Path(f).stem; sim = run(f); L = lab[name]
    pick = max(sim, key=lambda c: (sim[c], -c)); a, b = L[pick], L[0]
    w += a > b; l += a < b; t += a == b; d2 += a[1] - b[1]; d3 += a[2] - b[2]; hit += a == max(L.values())
    print(f"{name[:30]:30s} pick {pick} {a[1]} vs car0 {b[1]} best {max(v[1] for v in L.values())} | sim TC2 " +
          ' '.join(f"{c}:{sim[c][0]:.0f}" for c in sorted(sim)))
print(f'W/L/T {w}/{l}/{t} dTC2 {d2:+d} dTC3 {d3:+d} best-hit {hit}/{len(files)}  ({time.time()-t0:.1f}s)')
