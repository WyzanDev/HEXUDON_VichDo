"""Compare harness arms on the 12 five-team BR12 cases against `base` (paired by map and seed suffix).

Usage: python experiments/goal7/br12_judge.py <arm> [<arm> ...]   (reads artifacts/br12-20261116/screen/summary.json)
Per arm: per-map score delta, totals, TC1 losses, TC3 change on TC2-capped maps, control-map servings (q2/q3/q5),
max seconds, and per-seed TC2 sums with mean and standard error when several seed suffixes exist.
"""
import json
import os
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[2]
SUMMARY = Path(os.environ.get('SUMMARY', ROOT / 'artifacts/br12-20261116/screen/summary.json'))
BASE = os.environ.get('BASE', 'base')  # reference arm, e.g. BASE=st1
CONTROL = ('m2_q2', 'm3_q3', 'm5_q5')


def main(arms):
    summary = json.loads(SUMMARY.read_text())
    suffixes = sorted({k[len(BASE):] for k in summary if k.startswith(BASE) and not k.startswith(BASE + '-chk')})
    for arm in arms:
        print(f'=== {arm} vs {BASE}')
        tc2_by_seed = []
        for suffix in suffixes:
            base, cand = summary.get(BASE + suffix, {}), summary.get(arm + suffix, {})
            labels = [l for l in base if base[l] and cand.get(l)]
            if not labels:
                continue
            total = [0, 0, 0]
            tc1_loss, capped_b, capped_c, ctrl_b, ctrl_c, slow = [], 0, 0, 0, 0, 0.
            for label in labels:
                b, c = base[label]['score'], cand[label]['score']
                d = [x - y for x, y in zip(c, b)]
                total = [t + x for t, x in zip(total, d)]
                if d[0] < 0:
                    tc1_loss.append(label)
                if b[1] == c[1]:
                    capped_b += b[2]
                    capped_c += c[2]
                if any(k in label for k in CONTROL):
                    ctrl_b += b[2]
                    ctrl_c += c[2]
                slow = max(slow, cand[label]['max_seconds'])
                if cand[label].get('overruns'):
                    tc1_loss.append(f'OVERRUN:{label}:{cand[label]["overruns"]}')
                print(f'  {suffix or "s0":10} {label[5:32]:28} base {b} cand {c} delta {d}')
            tc2_by_seed.append(total[1])
            print(f'  {suffix or "s0"} maps {len(labels)} total delta {total}; TC1 losses {tc1_loss}; '
                  f'TC3 on equal-TC2 maps {capped_c - capped_b:+d} ({(capped_c - capped_b) / max(1, capped_b):+.1%}); '
                  f'control servings {(ctrl_c - ctrl_b) / max(1, ctrl_b):+.1%}; max seconds {slow:.1f}')
        if len(tc2_by_seed) > 1:
            mean = statistics.mean(tc2_by_seed)
            se = statistics.stdev(tc2_by_seed) / len(tc2_by_seed) ** .5
            print(f'  TC2 per seed {tc2_by_seed}: mean {mean:+.1f} SE {se:.1f} -> {"> 2 SE" if mean > 2 * se else "not > 2 SE"}')


if __name__ == '__main__':
    main(sys.argv[1:])
