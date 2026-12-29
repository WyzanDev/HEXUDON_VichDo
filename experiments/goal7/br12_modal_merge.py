"""Audit Modal match results and merge them into the round's result folders.

Usage: python experiments/goal7/br12_modal_merge.py <modal-out-dir>
Seeds 20261114-17 go to colab-round-local2/, 20261118-21 to colab-round-local/; other seeds (calibration) are only
audited and printed.
"""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'artifacts/pvp-research-20261116'))
from audit_fullmatch import audit  # noqa: E402

A = ROOT / 'artifacts/br12-20261116'
for f in sorted(Path(sys.argv[1]).glob('br12_*.json')):
    label, rest = f.stem.split('-', 1)
    arm, _, seed = rest.partition('-')
    res = audit(A / 'inputs' / f'{label}.json', f)
    row = {k: res[k] for k in ('score', 'max_seconds', 'verified_days', 'overruns')}
    seed = int(seed)
    print(label, arm, seed, row['score'], round(row['max_seconds'], 1), row['verified_days'], row['overruns'])
    if 20261114 <= seed <= 20261121:
        d = A / ('colab-round-local2' if seed < 20261118 else 'colab-round-local')
        shutil.copy2(f, d / f.name)
        shutil.copy2(f.with_suffix('.log'), d / f.with_suffix('.log').name)
        s = json.loads((d / 'summary.json').read_text())
        s.setdefault(f'{arm}-{seed}', {})[label] = row
        (d / 'summary.json').write_text(json.dumps(s, indent=1))
