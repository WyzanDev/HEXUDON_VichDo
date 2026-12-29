"""Pool paired bench_arms results over several (base, arm) pairs: per family W/T/L, TC2 mean/sd per map-seed, sign test.
Usage: python pool_pairs.py DIR base1:arm1 base2:arm2 ..."""
import json, math, sys
from pathlib import Path

def load(d):
    out = {}
    for f in Path(d).glob('*/summary.json'):
        r = json.loads(f.read_text()); out[(r['case'], r['seed'])] = r
    return out

root = Path(sys.argv[1]); fam = {}
for pair in sys.argv[2:]:
    b, a = pair.split(':'); B, A = load(root / b), load(root / a)
    for k in set(B) & set(A):
        rb, ra = B[k], A[k]
        if rb['status'] != 'ok' or ra['status'] != 'ok':
            continue
        d = [y - x for x, y in zip(rb['score'], ra['score'])]
        res = 1 if ra['score'] > rb['score'] else -1 if ra['score'] < rb['score'] else 0
        fam.setdefault(k[0].split('_')[0], []).append((k[0], k[1], d, res))
for name, rows in sorted(fam.items()):
    w = sum(r[3] == 1 for r in rows); l = sum(r[3] == -1 for r in rows); t = len(rows) - w - l
    tc2 = [r[2][1] for r in rows]; n = len(tc2); m = sum(tc2) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in tc2) / (n - 1)) if n > 1 else 0
    # two-sided sign test on W vs L
    k, N = min(w, l), w + l
    p = min(1.0, 2 * sum(math.comb(N, i) for i in range(k + 1)) / 2 ** N) if N else 1.0
    tc3 = sum(r[2][2] for r in rows); tc1 = sum(r[2][0] < 0 for r in rows)
    worst = sorted(rows, key=lambda r: r[2][1])[:3]
    print(f"{name}: pairs {n} W/T/L {w}/{t}/{l} sign-p {p:.3f} | TC2 sum {sum(tc2)} mean {m:+.2f} se {sd/math.sqrt(n):.2f} | TC3 sum {tc3} | TC1 losses {tc1}")
    print('   worst TC2:', [(r[0][:18], r[1], r[2][1]) for r in worst])
    per = {}
    for r in rows: per.setdefault(r[0], []).append(r[2][1])
    print('   per-map TC2 deltas:', {k[:14]: v for k, v in sorted(per.items())})
