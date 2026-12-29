"""Measure per-day planning time with one match at a time (no CPU contention)."""
import json, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
GAMES = json.loads((ROOT / 'configs/games.json').read_text())
CASES_ALL = [('prac-Q03', GAMES['practice']['Q03']), ('prac-Q06', GAMES['practice']['Q06']),
         ('prac-Q07', GAMES['practice']['Q07']), ('mock-Q03', GAMES['mock_test']['Q03'])]
CASES = [c for c in CASES_ALL if not __import__('os').environ.get('CASES') or c[0] in __import__('os').environ['CASES'].split(',')]
for extra in __import__('os').environ.get('EXTRA', '').split(','):
    if extra:
        g, q = extra.split('-')
        CASES.append((extra, GAMES['practice' if g == 'prac' else 'mock_test'][q]))
out = []
for config in sys.argv[2:]:
    tag = Path(config).stem
    for label, gid in CASES:
        name = f'{sys.argv[1]}-{tag}'
        subprocess.run([sys.executable, '-m', 'hexudon', '--config', config, '--game-id', gid, 'offline', '--board',
                        f'benchmarks/comparison-v1/inputs/{gid}.json', '--run-name', name], cwd=ROOT,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        path = max((ROOT / 'runs' / gid).glob(name + '*'), key=lambda p: p.stat().st_mtime)
        data = json.loads((path / 'result.json').read_text())
        budgets = json.loads((ROOT / f'benchmarks/comparison-v1/inputs/{gid}.json').read_text())['daySeconds']
        times = [r['runtime']['planning_seconds'] + (r['runtime'].get('validation_seconds') or 0) for r in data['rows']]
        row = {'config': tag, 'map': label, 'final': data['final'][2], 'max': round(max(times), 2),
               'p95': round(sorted(times)[int(0.95 * (len(times) - 1))], 2), 'budget': budgets[0] - 3,
               'over': sum(t > b - 3 for t, b in zip(times, budgets)), 'times': [round(t, 1) for t in times]}
        out.append(row)
        print(json.dumps(row), flush=True)
(ROOT / f'artifacts/goal4/{sys.argv[1]}.json').write_text(json.dumps(out, indent=1))
