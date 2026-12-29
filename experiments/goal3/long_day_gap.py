"""Per-patrol gap on every day of the best plan: achieved pickups vs the best single-patrol route
from the same start on the same road statuses (orienteer_paths, node limited: a route that exists,
so the gap is a lower estimate of what route choice alone could add if fuel and tanker allowed it)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'experiments/goal3'))
from long_day_bounds import times_from  # noqa: E402
from hexudon.core.models import Board, Kind  # noqa: E402
from hexudon.core.simulator import next_roads, simulate_day  # noqa: E402

GAMES = json.loads((ROOT / 'configs/games.json').read_text())['practice']
BIN = ROOT / 'experiments/goal3/native/orienteer_paths'


def route_value(board, roads, start, T, nodes):
    spots = [p for p, s in board.spots.items() if s.stocks > 0 and p != start]
    pts = [start] + spots
    dist = {p: times_from(board, roads, p) for p in pts}
    matrix = [[dist[a].get(b, 10**6) if a != b else 0 for b in pts] for a in pts]
    payload = f"{len(pts)} {T} {1 if start in board.spots else 0} 0 {nodes}\n" + \
        "\n".join(" ".join(map(str, r)) for r in matrix) + "\n"
    out = subprocess.run([str(BIN)], input=payload, text=True, capture_output=True, check=True).stdout
    return max(int(line.split()[1]) for line in out.splitlines())


def main():
    q, nodes = sys.argv[1], int(sys.argv[2])
    summary = json.loads((ROOT / 'artifacts/goal3/summary.json').read_text())
    plan = json.loads(Path(summary['rows'][q]['best']['path']).read_text())
    board = Board.from_json(json.loads((ROOT / f"benchmarks/comparison-v1/inputs/{GAMES[q]}.json").read_text()))
    agents, history, rows = board.initial_agents(plan['roles']), [], []
    for d, row in enumerate(plan['rows']):
        roads, T = next_roads(board, history), board.day_steps[d]
        result = simulate_day(board, agents, roads, row['actions'], T, capture=True)
        got = {i: 0 for i, a in enumerate(agents) if a.kind == Kind.PATROL}
        seen = {i: set() for i in got}
        for frame in result.frames[1:]:
            for i in got:
                cell = frame['agents'][i]['cell']
                if cell in frame['collected'] and cell not in seen[i]:
                    seen[i].add(cell)
        for i in got:
            got[i] = len(seen[i])
        best = {i: route_value(board, roads, agents[i].pos, T, nodes) for i in got}
        refuels = sum(1 for k in range(1, len(result.frames)) for i in got
                      if result.frames[k]['agents'][i]['fuel'] > result.frames[k - 1]['agents'][i]['fuel'])
        rows.append({'day': d, 'T': T, 'achieved': result.servings, 'per_patrol': list(got.values()),
                     'best_route': list(best.values()), 'gap': sum(best.values()) - result.servings,
                     'refuels': refuels})
        print(json.dumps(rows[-1]), flush=True)
        agents = result.agents
        history.append(result.traffic)
    total_gap = sum(r['gap'] for r in rows)
    (ROOT / f'artifacts/goal3/day-gap-{q}.json').write_text(json.dumps({'question': q, 'rows': rows,
                                                                       'total_gap': total_gap}, indent=1) + '\n')
    print('RESULT', q, 'achieved', sum(r['achieved'] for r in rows), 'route_gap_total', total_gap)


if __name__ == '__main__':
    main()
