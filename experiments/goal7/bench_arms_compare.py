"""Compare arms written by bench_arms.py: per case TC1/TC2/TC3, W/T/L vs BASE grouped by family, deadline checks.
Usage: python experiments/goal7/bench_arms_compare.py DIR BASE ARM [ARM ...]
       python experiments/goal7/bench_arms_compare.py --identical DIR BASE ARM [ARM ...]
--identical (A/A or refactor checks): per case, equal TC scores and equal per-day action sha256 (day_action_sha256 in
summary.json); lists the cases and first days that differ. Exit code 1 if any pair differs or is incomplete."""
import json
from pathlib import Path
import sys


def load(arm_dir):
    rows = {}
    for f in sorted(arm_dir.glob('*/summary.json')):
        r = json.loads(f.read_text())
        rows[(r['case'], r['seed'])] = r
    return rows


def family(case):
    return case.split('_')[0]


def main(out, base, arms):
    out = Path(out)
    b = load(out / base)
    for arm in arms:
        c = load(out / arm)
        print(f'=== {arm} vs {base}')
        print('case | seed | base | arm | delta | result')
        fam = {}
        for key in sorted(set(b) & set(c)):
            rb, rc = b[key], c[key]
            ok = rb['status'] == 'ok' and rc['status'] == 'ok'
            if ok:
                d = [y - x for x, y in zip(rb['score'], rc['score'])]
                res = 'win' if rc['score'] > rb['score'] else 'loss' if rc['score'] < rb['score'] else 'tie'
            else:
                d, res = None, f"invalid ({rb['status']}/{rc['status']})"
            f = fam.setdefault(family(key[0]), {'win': 0, 'tie': 0, 'loss': 0, 'invalid': 0, 'd': [0, 0, 0], 'tc1_loss': 0})
            if ok:
                f[res] += 1
                f['d'] = [x + y for x, y in zip(f['d'], d)]
                f['tc1_loss'] += d[0] < 0
            else:
                f['invalid'] += 1
            print(f"{key[0]} | {key[1]} | {rb.get('score')} | {rc.get('score')} | {d} | {res} | "
                  f"slack {rb.get('min_slack_s')}/{rc.get('min_slack_s')}")
        for name, f in sorted(fam.items()):
            print(f"family {name}: W/T/L {f['win']}/{f['tie']}/{f['loss']} invalid {f['invalid']} "
                  f"sum delta {f['d']} TC1 losses {f['tc1_loss']}")
        missing = sorted(set(b) ^ set(c))
        if missing:
            print('unpaired:', missing)


def identical(out, base, arms):
    out = Path(out)
    b = load(out / base)
    failed = False
    for arm in arms:
        c = load(out / arm)
        same, diff = 0, []
        for key in sorted(set(b) | set(c)):
            rb, rc = b.get(key), c.get(key)
            if rb is None or rc is None:
                diff.append((key, 'unpaired', None))
                continue
            hb, hc = rb.get('day_action_sha256'), rc.get('day_action_sha256')
            if rb['status'] != 'ok' or rc['status'] != 'ok' or not hb or not hc:
                diff.append((key, f"incomplete ({rb['status']}/{rc['status']})", None))
                continue
            days = [d for d, (x, y) in enumerate(zip(hb, hc)) if x != y] + (
                [] if len(hb) == len(hc) else ['length'])
            if days or rb['score'] != rc['score']:
                diff.append((key, f"score {rb['score']} vs {rc['score']}", days))
            else:
                same += 1
        total = len(set(b) | set(c))
        print(f'=== identical {arm} vs {base}: {same}/{total} cases identical (scores and per-day action hashes)')
        for key, what, days in diff:
            print(f"DIFF {key[0]} | {key[1]} | {what} | days differing {days} | first {days[0] if days else None}")
        failed |= bool(diff)
    return int(failed)


if __name__ == '__main__':
    if sys.argv[1] == '--identical':
        raise SystemExit(identical(sys.argv[2], sys.argv[3], sys.argv[4:]))
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
