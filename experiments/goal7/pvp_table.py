"""Audit every harness report in artifacts/goal7/pvp-screen and compare arms with a control, per seed.

Usage: python experiments/goal7/pvp_table.py <control-arm> <arm> [<arm> ...]
Seed 20261108 files have no suffix; seed 20261111 files end in -s2. Control 'topup-hand-inf' is the
current best. Only complete, audited matches count.
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
CODEX = ROOT / 'artifacts/pvp-research-20261116'
sys.path.insert(0, str(CODEX))
from audit_fullmatch import audit  # noqa: E402

VU = {'map_07': (14, 98, 296), 'map_01': (4, 16, 62), 'q1': (32, 309, 402), 'q2': (32, 320, 542),
      'q3': (32, 320, 495), 'q4': (32, 317, 426), 'q5': (32, 320, 445), 'ma_pi_leng': (32, 318, 448),
      'ha_long_bay': (32, 313, 364)}


def score(case, arm, suffix):
    path = ROOT / 'artifacts/goal7/pvp-screen' / f"{case['label']}-{arm}{suffix}.json"
    if not path.exists():
        return None
    r = audit(Path(case['path']), path)
    return r and (tuple(r['score']), r['max_seconds'])


def main(argv):
    control, arms = argv[0], argv[1:]
    cases = json.loads((CODEX / 'nine-map-topup-plan.json').read_text())['cases']
    for suffix in ('', '-s2'):
        print(f'== seed {"20261111" if suffix else "20261108"}')
        base = {c['label']: score(c, control, suffix) for c in cases}
        for arm in arms:
            w = l = t = vu = 0; tot = [0, 0, 0]; ctl = [0, 0, 0]; mx = 0; rows = []
            for c in cases:
                b, s = base[c['label']], score(c, arm, suffix)
                if not b or not s:
                    rows.append('?'); continue
                w += s[0] > b[0]; l += s[0] < b[0]; t += s[0] == b[0]
                tot = [x + y for x, y in zip(tot, s[0])]; ctl = [x + y for x, y in zip(ctl, b[0])]
                mx = max(mx, s[1])
                short = c['label'].split('_m', 1)[1][2:]
                vu += s[0] > next(v for k, v in VU.items() if short.endswith(k))
                rows.append(f"{short[:6]}:{s[0][1] - b[0][1]:+d}/{s[0][2] - b[0][2]:+d}")
            print(f'{arm:14} W{w} L{l} T{t} {ctl} -> {tot} (TC2 {tot[1]-ctl[1]:+d}, TC3 {tot[2]-ctl[2]:+d}) '
                  f'beats vu {vu}/9 max {mx:.1f}s')
            print('   ', ' '.join(rows))


if __name__ == '__main__':
    main(sys.argv[1:])
