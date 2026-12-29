"""Evaluate single-feature tanker-position rules against replay labels (pos.log) — leave-nothing-tuned, per-map regret.
Usage: geo_eval.py pos.log geo.jsonl"""
import json, re, sys, itertools
from collections import defaultdict
lab = defaultdict(dict)
for line in open(sys.argv[1]):
    m = re.match(r'(\S+)@([01]+) \S+ SCORE \[(\d+), (\d+), (\d+)\]', line)
    if m:
        name = m.group(1).split('/')[-1]; car = m.group(2).index('1')
        lab[name][car] = tuple(map(int, m.group(3, 4, 5)))
geo = defaultdict(dict)
for line in open(sys.argv[2]):
    r = json.loads(line); geo[r['map']][r['car']] = r
maps = [m for m in lab if len(lab[m]) == len(geo[m])]
print('complete maps', len(maps))
for m in maps:
    best = max(lab[m].values())
    print(f"{m[:34]:34s}", ' '.join(f"{c}:{lab[m][c][1]}/{lab[m][c][2]}{'*' if lab[m][c]==best else ''}" for c in sorted(lab[m])),
          '| cov', [int(geo[m][c]['cov_loss']) for c in sorted(lab[m])])
feats = [k for k in next(iter(geo[maps[0]].values())) if k not in ('map', 'car')] if maps else []
def summary(pick):
    w = l = t = 0; d2 = d3 = 0; top = 0
    for m in maps:
        c = pick(m); a, b = lab[m][c], lab[m][0]
        w += a > b; l += a < b; t += a == b; d2 += a[1] - b[1]; d3 += a[2] - b[2]; top += a == max(lab[m].values())
    return w, l, t, d2, d3, top
print('rule                         W/L/T vs car0   dTC2  dTC3  best-hit')
rows = []
for f in feats:
    for sgn in (1, -1):
        pick = lambda m, f=f, s=sgn: min(geo[m], key=lambda c: (s * geo[m][c][f], c))
        rows.append((('min ' if sgn > 0 else 'max ') + f, summary(pick)))
oracle = lambda m: max(lab[m], key=lambda c: lab[m][c])
rows.append(('ORACLE', summary(oracle)))
for name, (w, l, t, d2, d3, top) in sorted(rows, key=lambda r: (-(r[1][0] - r[1][1]), -r[1][3])):
    print(f"{name:28s} {w:2d}/{l:2d}/{t:2d}        {d2:+5d} {d3:+6d}  {top}/{len(maps)}")

# --- two-feature z-score combos, weights chosen by leave-one-map-out (honest estimate) ---
import statistics as st
def z(m, f):
    v = [geo[m][c][f] for c in sorted(geo[m])]; mu = st.mean(v); sd = st.pstdev(v) or 1
    return {c: (geo[m][c][f] - mu) / sd for c in geo[m]}
Z = {m: {f: z(m, f) for f in feats} for m in maps}
cands = []
for f, g in itertools.combinations(feats, 2):
    for sf in (1, -1):
        for sg in (1, -1):
            for w in (0.25, 0.5, 1, 2, 4):
                cands.append((f, sf, g, sg, w))
def pick_c(m, k):
    f, sf, g, sg, w = k
    return min(geo[m], key=lambda c: (sf * Z[m][f][c] + w * sg * Z[m][g][c], c))
def gain(ms, k):  # lexicographic sum of per-map deltas vs car0, TC2 first
    d2 = d3 = 0
    for m in ms:
        a, b = lab[m][pick_c(m, k)], lab[m][0]; d2 += a[1] - b[1]; d3 += a[2] - b[2]
    return (d2, d3)
if len(maps) >= 4:
    tot = [0, 0]; wl = [0, 0, 0]; chosen = Counter() if 'Counter' in dir() else None
    from collections import Counter
    chosen = Counter()
    for m in maps:
        rest = [x for x in maps if x != m]
        k = max(cands, key=lambda k: gain(rest, k)); chosen[k[:4]] += 1
        a, b = lab[m][pick_c(m, k)], lab[m][0]
        tot[0] += a[1] - b[1]; tot[1] += a[2] - b[2]; wl[0 if a > b else 1 if a < b else 2] += 1
    print('LOMO two-feature combo: W/L/T vs car0', wl, 'dTC2 %+d dTC3 %+d' % tuple(tot))
    print('  most chosen:', chosen.most_common(3))
    best = max(cands, key=lambda k: gain(maps, k)); print('  in-sample best combo', best, gain(maps, best))
