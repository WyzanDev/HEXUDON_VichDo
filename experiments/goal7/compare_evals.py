"""Paired per-fixture comparison of eval_all reports: python compare_evals.py <control.json>[,<control2.json>] <candidate.json>

Rows are compared lexicographically (C1, C2, C3). Controls listed later fill fixtures missing in earlier ones.
"""
import json, sys
from pathlib import Path

def load(paths):
    rows = {}
    for p in reversed(paths.split(',')):
        for r in json.loads(Path(p).read_text())['results']:
            if 'final' in r:
                rows[r['label']] = r
    return rows

control, cand = load(sys.argv[1]), load(sys.argv[2])
tot = {}
for label in sorted(cand):
    if label not in control:
        continue
    a, b = tuple(control[label]['final']), tuple(cand[label]['final'])
    verdict = 'WIN' if b > a else 'LOSS' if b < a else 'tie'
    ma = max(d['seconds'] for d in control[label]['days']); mb = max(d['seconds'] for d in cand[label]['days'])
    print(f'{label:16} {str(a):16} -> {str(b):16} {verdict:4} d=({b[1]-a[1]:+d},{b[2]-a[2]:+d}) max {ma:5.1f}->{mb:5.1f}s')
    g = label.split('-Q')[0]
    t = tot.setdefault(g, [0, 0, 0, 0, 0])
    t[0] += a[1]; t[1] += b[1]; t[2] += a[2]; t[3] += b[2]; t[4] += 1
for g, t in tot.items():
    print(f'{g:12} n={t[4]} C2 {t[0]}->{t[1]} ({t[1]-t[0]:+d})  C3 {t[2]}->{t[3]} ({t[3]-t[2]:+d})')
