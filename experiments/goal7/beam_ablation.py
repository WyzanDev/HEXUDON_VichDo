"""Ablation of the existing cold cross-day beam (experiments/goal2/trajectory_vfa.py) at a live-sized budget.

Usage: .venv/bin/python experiments/goal7/beam_ablation.py VARIANT Q01 [Q03 ...]   (CPU-heavy, ~1 min per map)
All variants start cold (no warm run, no saved plan), iterations 90, combinations 10, seed 20261203, toll 0,
i.e. the setting of artifacts/goal2/round4/*-cold-real.json (5858 servings over the 8 maps, 44-60 s a match).
  w4c1   width 4, congestion term on    (must reproduce round4)
  w4c0   width 4, congestion term off   (beam keeps 4 states but ranks them without tomorrow's road statuses)
  w1c1   width 1, congestion term on    (greedy by day: static rank only, no state is carried for comparison)
  w1c0   width 1, congestion term off
The beam ranks a day's end states by (match brands, type-days, 48*servings - 2*c*sum(status^2 tomorrow)
- end-position access - fuel debt/4); width > 1 lets tomorrow's result overrule that rank.
Writes artifacts/goal7/beam_ablation/<variant>-<map>.json (the tool's own output, replay-verified by it).
"""
from __future__ import annotations

import json
import subprocess
import sys

from common import GAMES, LIVE_TOTALS, OUT, ROOT

VARIANTS = {'w4c1': (4, 1), 'w4c0': (4, 0), 'w1c1': (1, 1), 'w1c0': (1, 0)}


def main(variant, maps):
    width, scale = VARIANTS[variant]
    folder = OUT / 'beam_ablation'
    folder.mkdir(parents=True, exist_ok=True)
    for q in maps:
        output = folder / f'{variant}-{q}.json'
        subprocess.run([sys.executable, str(ROOT / 'experiments/goal2/trajectory_vfa.py'),
                        '--fixture', str(ROOT / 'benchmarks/comparison-v1/inputs' / f'{GAMES[q]}.json'),
                        '--output', str(output), '--width', str(width), '--iterations', '90',
                        '--combinations', '10', '--seed', '20261203', '--toll', '0',
                        '--congestion-scale', str(scale)], check=True, cwd=ROOT, capture_output=True)
        data = json.loads(output.read_text())
        print(variant, q, 'score', data['score'], 'live', LIVE_TOTALS[q], 'delta', data['score'][2] - LIVE_TOTALS[q],
              'replay', data['replay']['valid'], f"{data['elapsed_seconds']:.0f}s", flush=True)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2:])
