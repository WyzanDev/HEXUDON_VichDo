"""Can one patrol visit every spot within a long day?

For each day longer than --min-steps, build the shortest-time matrix between spots and
  * search a short Hamiltonian path through all spots (nearest neighbour + 2-opt/or-opt, every start),
    using the true asymmetric times: if its length <= T the single-patrol value is exactly all spots;
  * compute a Held-Karp (1-tree, subgradient) lower bound on any Hamiltonian path, on symmetric
    min(t(a,b), t(b,a)) weights: if it exceeds T, no patrol can visit every spot that day.
Two road settings: clear roads from any start (valid for every plan), and the best plan's own roads
from each patrol's actual start (diagnoses whether that plan lost pickups to geometry or elsewhere).
"""
from __future__ import annotations

import heapq
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hexudon.core.models import Board, Kind  # noqa: E402
from hexudon.core.simulator import next_roads, simulate_day  # noqa: E402

GAMES = json.loads((ROOT / 'configs/games.json').read_text())['practice']


def times_from(board, roads, src):
    dist = {src: 0}
    queue = [(0, src)]
    while queue:
        d, p = heapq.heappop(queue)
        if d != dist[p]:
            continue
        dt = board.costs(p, roads)[0]
        for _, q in board.neighbors(p):
            if d + dt < dist.get(q, 1 << 30):
                dist[q] = d + dt
                heapq.heappush(queue, (d + dt, q))
    return dist


def path_len(t, order):
    return sum(t[a][b] for a, b in zip(order, order[1:]))


def improve(t, order, fixed_first):
    """2-opt and or-opt on an open path with asymmetric costs (full re-evaluation, small n)."""
    best, n = path_len(t, order), len(order)
    lo = 1 if fixed_first else 0
    improved = True
    while improved:
        improved = False
        for i in range(lo, n - 1):
            for j in range(i + 1, n):
                cand = order[:i] + order[i:j + 1][::-1] + order[j + 1:]
                c = path_len(t, cand)
                if c < best:
                    order, best, improved = cand, c, True
        for size in (1, 2, 3):
            for i in range(lo, n - size + 1):
                seg = order[i:i + size]
                rest = order[:i] + order[i + size:]
                for j in range(lo, len(rest) + 1):
                    if j == i:
                        continue
                    cand = rest[:j] + seg + rest[j:]
                    c = path_len(t, cand)
                    if c < best:
                        order, best, improved = cand, c, True
                        break
                if improved:
                    break
            if improved:
                break
    return order, best


def best_path(t, starts, targets, rng, restarts=3):
    """Shortest found path that starts at one of `starts` and visits all `targets`."""
    best = None
    for s in starts:
        for r in range(restarts):
            order, left = [s], [x for x in targets if x != s]
            while left:
                cur = order[-1]
                left.sort(key=lambda x: t[cur][x] + (rng.random() * 2 if r else 0))
                order.append(left.pop(0))
            order, length = improve(t, order, fixed_first=True)
            if best is None or length < best:
                best = length
    return best


def held_karp_path_lb(w, iters=300):
    """1-tree bound on a Hamiltonian path: add a dummy node joined to all at cost 0 (tour bound)."""
    n = len(w) + 1
    W = [[0.0] * n for _ in range(n)]
    for i in range(1, n):
        for j in range(1, n):
            W[i][j] = w[i - 1][j - 1]
    pi = [0.0] * n
    best, step = 0.0, 2.0
    for k in range(iters):
        c = [[W[i][j] + pi[i] + pi[j] for j in range(n)] for i in range(n)]
        # MST on nodes 1..n-1 (Prim), then attach node 0 with its two cheapest edges.
        inside, key, parent = [False] * n, [float('inf')] * n, [-1] * n
        key[1] = 0.0
        deg = [0] * n
        total = 0.0
        for _ in range(n - 1):
            u = min((v for v in range(1, n) if not inside[v]), key=lambda v: key[v])
            inside[u] = True
            total += key[u]
            if parent[u] >= 0:
                deg[u] += 1
                deg[parent[u]] += 1
            for v in range(1, n):
                if not inside[v] and c[u][v] < key[v]:
                    key[v], parent[v] = c[u][v], u
        two = sorted(range(1, n), key=lambda v: c[0][v])[:2]
        total += c[0][two[0]] + c[0][two[1]]
        deg[0] = 2
        for v in two:
            deg[v] += 1
        bound = total - 2 * sum(pi)
        best = max(best, bound)
        g = [d - 2 for d in deg]
        norm = sum(x * x for x in g)
        if norm == 0:
            break
        pi = [p + step * x for p, x in zip(pi, g)]
        if k % 30 == 29:
            step *= 0.6
    return best


def main():
    q = sys.argv[1]
    min_steps = int(sys.argv[2]) if len(sys.argv) > 2 else 140
    summary = json.loads((ROOT / 'artifacts/goal3/summary.json').read_text())
    plan = json.loads(Path(summary['rows'][q]['best']['path']).read_text())
    board = Board.from_json(json.loads((ROOT / f"benchmarks/comparison-v1/inputs/{GAMES[q]}.json").read_text()))
    spots = [p for p, s in board.spots.items() if s.stocks > 0]
    rng = random.Random(7)
    agents, history, out = board.initial_agents(plan['roles']), [], []
    clear = {p: times_from(board, {}, p) for p in spots}
    tc = {a: {b: clear[a][b] for b in spots} for a in spots}
    sym = [[min(tc[a][b], tc[b][a]) if a != b else 0 for b in spots] for a in spots]
    hk_clear = held_karp_path_lb(sym)
    heur_clear = best_path(tc, spots, spots, rng, restarts=1)
    for d, row in enumerate(plan['rows']):
        roads, T = next_roads(board, history), board.day_steps[d]
        result = simulate_day(board, agents, roads, row['actions'], T)
        if T > min_steps:
            actual_src = {}
            starts = [a.pos for a in agents if a.kind == Kind.PATROL]
            for p in set(spots) | set(starts):
                actual_src[p] = times_from(board, roads, p)
            ta = {a: {b: actual_src[a][b] for b in spots} for a in actual_src}
            per_patrol = []
            for s in starts:
                targets = spots if s in board.spots else spots
                length = best_path(ta, [s], [x for x in targets], rng, restarts=2)
                per_patrol.append(length)
            out.append({'day': d, 'T': T, 'achieved': result.servings,
                        'clear_any_start_path': heur_clear, 'clear_path_lower_bound': round(hk_clear, 1),
                        'own_roads_patrol_paths': per_patrol})
            print(json.dumps(out[-1]), flush=True)
        agents = result.agents
        history.append(result.traffic)
    (ROOT / f'artifacts/goal3/long-days-{q}.json').write_text(json.dumps(out, indent=1) + '\n')


if __name__ == '__main__':
    main()
