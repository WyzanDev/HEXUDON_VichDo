"""Upper bound for a team with no tanker: every agent patrols, but each has only fuelLimits fuel
for the whole match. Entering a spot costs at least its cheapest fuel path from another spot;
within a day the k pickups after a free start cost at least the k-1 cheapest such entries.
Allocating the whole-match fuel greedily over days maximizes this (convex) relaxation."""
import heapq, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hexudon.core.models import Board, Terrain

GAMES = json.loads((ROOT / 'configs/games.json').read_text())['practice']
GOAL = json.loads((ROOT / 'artifacts/research-practice-goal/summary.json').read_text())

def fuel_from(board, src):
    dist = {src: 0}; pq = [(0, src)]
    while pq:
        d, p = heapq.heappop(pq)
        if d != dist[p]: continue
        f = 1 if board.cells[p] == Terrain.PLAIN else 2
        for _, q in board.neighbors(p):
            if d + f < dist.get(q, 1 << 30):
                dist[q] = d + f; heapq.heappush(pq, (d + f, q))
    return dist

for q in GOAL['rows']:
    board = Board.from_json(json.loads((ROOT / f"benchmarks/comparison-v1/inputs/{GAMES[q]}.json").read_text()))
    spots = list(board.spots)
    fd = {s: fuel_from(board, s) for s in spots}
    min_in = sorted(min(fd[a][b] for a in spots if a != b) for b in spots)
    agents = len(board.starts)
    cap = sum(min(s.stocks, agents) for s in board.spots.values())
    days = len(board.day_steps)
    # marginal cost of the j-th pickup in a day (j=1 free if it starts on a spot): 0, m1, m2, ...
    marg = [0] + min_in[:-1]
    # every day offers marginals marg[0..len(spots)-1]; pick cheapest overall under the fuel budget
    pool = sorted(m for _ in range(days) for m in marg)
    budget, per_patrol = board.fuel_limit, 0
    for m in pool:
        if budget < m: break
        budget -= m; per_patrol += 1
    ub = min(cap * days, agents * per_patrol)
    best = GOAL['rows'][q]['best']['score'][2]
    print(f"{q} agents={agents} fuel={board.fuel_limit} cheapest entries={min_in[:6]} per-patrol<= {per_patrol} "
          f"UB_no_tanker={ub} | current best (1 tanker)={best} target={best+100}")
