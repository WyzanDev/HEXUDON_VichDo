"""Does fuel still bind for the best offline arm? Re-plan each recorded day with real and with full start fuel.

Usage: WORKERS=4 python experiments/goal7/pvp_offline_fuel.py [arm+suffix] [seed]
Start state, roads and earlier brands come from the harness rows; 27 s, traffic history None for both variants.
"""
from concurrent.futures import ProcessPoolExecutor
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pvp_probe import CODEX, ROOT  # noqa: E402


def run(item):
    label, arm, d, seed = item
    from hexudon.models import Agent, Board, Kind
    from native_router_eval import use_native_routes
    import pvp_probe
    board = Board.from_json(json.loads((CODEX / 'inputs' / f'{label}.json').read_text())['config'])
    rows = json.loads((ROOT / 'artifacts/goal7/pvp-screen' / f'{label}-{arm}.json').read_text())['rows']
    row = rows[d]
    agents = [Agent(Kind(a['kind']), a['pos'], a['fuel']) for a in row['start_agents']]
    full = [Agent(a.kind, a.pos, board.fuel_limit if a.kind == Kind.PATROL else a.fuel) for a in agents]
    roads = {int(k): v for k, v in row['roads'].items()}
    brands = set().union(*(set(r['brands']) for r in rows[:d]))
    with use_native_routes():
        real = pvp_probe.solve(board, agents, roads, d, brands, seed)
        filled = pvp_probe.solve(board, full, roads, d, brands, seed)
    return label, d, [len(row['brands']), row['portions']], real, filled


def main(argv):
    arm = argv[0] if argv else 'topup-hand-inf'
    seed = int(argv[1]) if len(argv) > 1 else 20261108
    cases = json.loads((CODEX / 'nine-map-topup-plan.json').read_text())['cases']
    items = []
    for c in cases:
        n = len(json.loads((ROOT / 'artifacts/goal7/pvp-screen' / f"{c['label']}-{arm}.json").read_text())['rows'])
        items += [(c['label'], arm, d, seed) for d in range(n)]
    by = {}
    with ProcessPoolExecutor(int(os.environ.get('WORKERS', '4'))) as pool:
        for label, d, rec, real, filled in pool.map(run, items):
            g = by.setdefault(label[15:], [0] * 6)
            for k, v in enumerate([rec[0], real[0], filled[0], rec[1], real[1], filled[1]]):
                g[k] += v
    tot = [sum(g[k] for g in by.values()) for k in range(6)]
    for name, g in [*by.items(), ('TOTAL', tot)]:
        print(f'{name:22} types recorded {g[0]} replanned {g[1]} full-fuel {g[2]} ({g[2] - g[1]:+d}) | '
              f'parts recorded {g[3]} replanned {g[4]} full-fuel {g[5]} ({g[5] - g[4]:+d}, '
              f'{100 * (g[5] - g[4]) / max(1, g[4]):+.1f}%)')


if __name__ == '__main__':
    main(sys.argv[1:])
