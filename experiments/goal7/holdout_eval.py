"""Audit held-out lab results and compare with loose caps (Goal H-G1-0).

Usage: python experiments/goal7/holdout_eval.py <dir> <tag> [<dir> <tag> ...]
Per case: audited score, TC1 cap (#brands with stock), TC2 cap (days x TC1 cap, loose: ignores reachability),
TC1/TC2 gap, max seconds per day vs budget (daySeconds-3), verified days, overruns.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'artifacts/pvp-research-20261116'))
from audit_fullmatch import audit  # noqa: E402

CASES = ROOT / 'artifacts/holdout-lab/cases'


def caps(case):
    spots = case['config']['spots']
    brands = {s['brand'] if isinstance(s, dict) else s[2] for s in spots
              if (s.get('stocks', s.get('stock', 1)) if isinstance(s, dict) else 1) > 0}
    return len(brands), len(brands) * len(case['config']['daySteps'])


def main(pairs):
    for d, tag in zip(pairs[::2], pairs[1::2]):
        print(f'=== {d} [{tag}]')
        for f in sorted(Path(d).glob(f'ho_*-{tag}.json')):
            label = f.name[:-len(f'-{tag}.json')]
            case_path = CASES / f'{label}.json'
            case = json.loads(case_path.read_text())
            res = audit(case_path, f)
            c1, c2 = caps(case)
            s = res['score']
            budget = min(case['config']['daySeconds']) - 3
            print(f'{label:26} score {s} caps ({c1},{c2}) gap TC1 {c1 - s[0]} TC2 {c2 - s[1]} '
                  f'max {res["max_seconds"]:.1f}/{budget:.0f}s verified {res["verified_days"]} overruns {res["overruns"]}')


if __name__ == '__main__':
    main(sys.argv[1:])
