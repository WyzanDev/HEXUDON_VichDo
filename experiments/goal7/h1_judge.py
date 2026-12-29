"""Judge the H1 arms (artifacts/goal7/h1-plan.json) by paired seeds.

Usage: python experiments/goal7/h1_judge.py
Audits every run file, checks w95 at seed 20261108 against the live huy score per map, then compares each rung with
the previous one: per-seed total TC2/TC3 differences, mean and standard error, TC1 losses per map-seed, TC3 change,
max seconds, and map wins against vu's live score.
"""
import json
from pathlib import Path
import statistics as st
import sys

ROOT = Path(__file__).resolve().parents[2]
CODEX = ROOT / 'artifacts/pvp-research-20261116'
sys.path.insert(0, str(CODEX))
from audit_fullmatch import audit  # noqa: E402

OUT = ROOT / 'artifacts/goal7/pvp-screen'
LIVE = ROOT / 'artifacts/pvp-br-luc-huy-vu-20261116'
SEEDS = [20261108, 20261111, 20261112, 20261113, 20261114, 20261115, 20261116, 20261117]


def suffix(seed):
    return {20261108: '', 20261111: '-s2'}.get(seed, f'-{seed}')


def main():
    cases = json.loads((CODEX / 'nine-map-topup-plan.json').read_text())['cases']
    live = {}
    for c in cases:
        detail = json.loads((LIVE / c['label'] / 'replay.json').read_text())['data']['result']['detail']
        live[c['label']] = {t: (d['distinct_types'], d['cumulative_daily_types'], d['total_servings'])
                            for t, d in detail.items()}
    scores, seconds = {}, {}
    for arm in ('w95', 'tf', 'tf-hi'):
        for seed in SEEDS:
            for c in cases:
                path = OUT / f"{c['label']}-{arm}{suffix(seed)}.json"
                if path.exists():
                    a = audit(Path(c['path']), path)
                    if not a:  # run still in progress or failed audit
                        continue
                    scores[arm, seed, c['label']] = tuple(a['score'])
                    seconds[arm, seed, c['label']] = a['max_seconds']
    # Reproduction check
    mismatch = [(c['label'], scores.get(('w95', 20261108, c['label'])), live[c['label']]['huy']) for c in cases
                if scores.get(('w95', 20261108, c['label'])) != live[c['label']]['huy']]
    print('w95 seed 20261108 reproduces live huy on every map' if not mismatch else f'REPRODUCTION MISMATCH {mismatch}')
    for arm in ('w95', 'tf', 'tf-hi'):
        done = [s for s in SEEDS if all((arm, s, c['label']) in scores for c in cases)]
        tot = [[sum(scores[arm, s, c['label']][k] for c in cases) for k in range(3)] for s in done]
        wins = [sum(scores[arm, s, c['label']] > live[c['label']]['vu'] for c in cases) for s in done]
        mx = max((seconds[arm, s, c['label']] for s in done for c in cases), default=0)
        print(f'{arm:6} seeds {len(done)} totals ' + ' '.join(f'{t[1]}/{t[2]}' for t in tot)
              + f'  beats vu {wins}  max {mx:.1f}s')
    for prev, arm in (('w95', 'tf'), ('tf', 'tf-hi'), ('w95', 'tf-hi')):
        common = [s for s in SEEDS if all((a, s, c['label']) in scores for a in (prev, arm) for c in cases)]
        if len(common) < 2:
            print(f'{arm} vs {prev}: not enough paired seeds ({len(common)})')
            continue
        d2 = [sum(scores[arm, s, c['label']][1] - scores[prev, s, c['label']][1] for c in cases) for s in common]
        d3 = [sum(scores[arm, s, c['label']][2] - scores[prev, s, c['label']][2] for c in cases) for s in common]
        base3 = st.mean(sum(scores[prev, s, c['label']][2] for c in cases) for s in common)
        se2 = st.stdev(d2) / len(d2) ** 0.5
        tc1 = [(s, c['label'][15:]) for s in common for c in cases
               if scores[arm, s, c['label']][0] < scores[prev, s, c['label']][0]]
        per_map = {c['label'][15:]: st.mean(scores[arm, s, c['label']][1] - scores[prev, s, c['label']][1]
                                              for s in common) for c in cases}
        ok = st.mean(d2) > 2 * se2 and not tc1 and st.mean(d3) >= -0.01 * base3
        print(f'{arm} vs {prev} ({len(common)} seeds): TC2 diffs {d2} mean {st.mean(d2):+.1f} SE {se2:.1f}; '
              f'TC3 diffs {d3} mean {st.mean(d3):+.1f} ({100 * st.mean(d3) / base3:+.2f}%); TC1 losses {tc1}; '
              f'-> {"PASS" if ok else "FAIL"}')
        print('   per-map mean TC2 diff: ' + ' '.join(f'{k}:{v:+.1f}' for k, v in per_map.items()))


if __name__ == '__main__':
    main()
