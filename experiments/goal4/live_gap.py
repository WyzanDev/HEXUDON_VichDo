"""Route gap of the competition solver: for each day of a saved full-match run, compare each patrol's
pickups with the best single-patrol orienteering route from the same start on the same roads.

Days with at most --exact-steps steps are solved exactly (slack 0, generous node limit); longer days use
a node-limited search, so their value is a route that exists (a lower estimate of the optimum).
Fuel and tanker meetings are ignored, so a positive gap is room that route choice could use only if the
tanker schedule allows it.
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
from hexudon.core.models import Agent, Board, Kind, road_statuses  # noqa: E402
from hexudon.core.simulator import simulate_day  # noqa: E402

BIN = ROOT / 'experiments/goal3/native/orienteer_paths'


def route_value(board, roads, start, T, nodes):
    spots = [p for p, s in board.spots.items() if s.stocks > 0 and p != start]
    pts = [start] + spots
    dist = {p: times_from(board, roads, p) for p in pts}
    matrix = [[dist[a].get(b, 10**6) if a != b else 0 for b in pts] for a in pts]
    payload = f"{len(pts)} {T} {1 if start in board.spots else 0} 0 {nodes}\n" + \
        "\n".join(" ".join(map(str, r)) for r in matrix) + "\n"
    run = subprocess.run([str(BIN)], input=payload, text=True, capture_output=True, check=True)
    return max(int(line.split()[1]) for line in run.stdout.splitlines()), run.stderr.strip().endswith('exact 1')


def main():
    run_dir, exact_steps = Path(sys.argv[1]), int(sys.argv[2])
    data = json.loads((run_dir / 'result.json').read_text())
    board = Board.from_json(data['config'])
    rows, total_gap, short_gap = [], 0, 0
    for row in data['rows']:
        obs = row['observation']
        agents = [Agent.from_json(a) for a in obs['agents']]
        roads = road_statuses(obs)
        T = board.day_steps[row['day']]
        result = simulate_day(board, agents, roads, row['plan']['actions'], T, capture=True)
        seen = {i: set() for i, a in enumerate(agents) if a.kind == Kind.PATROL}
        for frame in result.frames[1:]:
            for i in seen:
                cell = frame['agents'][i]['cell']
                if cell in frame['collected']:
                    seen[i].add(cell)
        nodes = 30_000_000 if T <= exact_steps else 1_500_000
        best = {i: route_value(board, roads, agents[i].pos, T, nodes) for i in seen}
        gap = sum(v for v, _ in best.values()) - result.servings
        total_gap += gap
        if T <= exact_steps:
            short_gap += gap
        rows.append({'day': row['day'], 'T': T, 'achieved': result.servings,
                     'best': [v for v, _ in best.values()], 'exact': all(e for _, e in best.values()), 'gap': gap})
    out = {'run': str(run_dir), 'score': data['final'], 'gap_total': total_gap, 'gap_days_le_exact': short_gap,
           'rows': rows}
    print(json.dumps({k: out[k] for k in ('run', 'score', 'gap_total', 'gap_days_le_exact')}), flush=True)
    return out


if __name__ == '__main__':
    out = main()
    target = ROOT / 'artifacts/goal4/live-gap'
    target.mkdir(parents=True, exist_ok=True)
    (target / (Path(sys.argv[1]).parent.name + '.json')).write_text(json.dumps(out, indent=1) + '\n')
