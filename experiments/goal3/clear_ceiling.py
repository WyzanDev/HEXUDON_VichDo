"""Per-day single-patrol orienteering value on clear roads from the best spot start, for every day.

Days <= 140 steps reuse the exact values in artifacts/goal2/bounds (UB_clear). Longer days run the
branch-and-bound route generator (orienteer_paths, slack 0) with a node limit; its value is a route that
exists, so it is a LOWER estimate of the single-patrol optimum. It is capped above by the stock cap and,
when the day is shorter than the Held-Karp bound on a path through every spot, by all spots minus one.
The team ceiling for the day is min(cap, patrols x value).
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'experiments/goal3'))
from long_day_bounds import times_from  # noqa: E402
from hexudon.core.models import Board  # noqa: E402

GAMES = json.loads((ROOT / 'configs/games.json').read_text())['practice']
BIN = ROOT / 'experiments/goal3/native/orienteer_paths'


def best_route_value(matrix, T, nodes):
    payload = f"{len(matrix)} {T} 0 0 {nodes}\n" + "\n".join(" ".join(map(str, r)) for r in matrix) + "\n"
    run = subprocess.run([str(BIN)], input=payload, text=True, capture_output=True, check=True)
    best = max(int(line.split()[1]) for line in run.stdout.splitlines())
    exact = run.stderr.strip().endswith('exact 1')
    return best, exact


def main():
    q, nodes = sys.argv[1], int(sys.argv[2])
    bounds = json.loads((ROOT / f'artifacts/goal2/bounds/bounds-{q}.json').read_text())
    long_days = json.loads((ROOT / f'artifacts/goal3/long-days-{q}.json').read_text())
    hk = long_days[0]['clear_path_lower_bound'] if long_days else None
    board = Board.from_json(json.loads((ROOT / f"benchmarks/comparison-v1/inputs/{GAMES[q]}.json").read_text()))
    spots = [p for p, s in board.spots.items() if s.stocks > 0]
    clear = {p: times_from(board, {}, p) for p in spots}
    matrix = [[0] * (len(spots) + 1)] + [[10**6] + [clear[a][b] if a != b else 0 for b in spots] for a in spots]
    patrols, cap = bounds['patrols'], bounds['cap']
    rows, cache = [], {}
    for r in bounds['rows']:
        T = r['T']
        if T <= 140:
            rows.append({'day': r['day'], 'T': T, 'kind': 'exact', 'ceiling': r['clear']})
            continue
        if T not in cache:
            value, exact = best_route_value(matrix, T, nodes)
            upper = len(spots) - 1 if hk is not None and T < hk else len(spots)
            cache[T] = (value, exact, upper)
        value, exact, upper = cache[T]
        rows.append({'day': r['day'], 'T': T, 'kind': 'exact' if exact else 'estimate',
                     'single_patrol_route': value, 'single_patrol_upper': upper,
                     'ceiling': min(cap, patrols * value), 'proven_upper': min(cap, patrols * upper)})
        print(json.dumps(rows[-1]), flush=True)
    estimate = sum(r['ceiling'] for r in rows)
    proven = sum(r.get('proven_upper', r['ceiling']) for r in rows)
    out = {'question': q, 'patrols': patrols, 'cap': cap, 'clear_ceiling_estimate': estimate,
           'clear_proven_upper': proven, 'rows': rows}
    (ROOT / f'artifacts/goal3/clear-ceiling-{q}.json').write_text(json.dumps(out, indent=1) + '\n')
    print('RESULT', json.dumps({k: out[k] for k in ('question', 'clear_ceiling_estimate', 'clear_proven_upper')}))


if __name__ == '__main__':
    main()
