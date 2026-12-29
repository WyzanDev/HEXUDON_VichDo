"""Step 1 (BR12_DIAGNOSIS.md section 19): per-day TC2 upper bound with fuel and a splittable tanker.

Usage: python experiments/goal7/tc2_tanker_bound.py <case.json> <result.json> [--cap N]
From each day-start state of the run: a patrol may refill to the fuel limit at cell c at time t only if
t >= tau(c), the tanker's earliest arrival at c (tanker may be in several places at once, patrols refuel
independently). Each leg between stalls may detour through one refuel cell. Leg times use fastest paths and leg
fuel uses least-fuel paths (separately minimal: a relaxation). Stocks are ignored. The result is a valid upper
bound on the day's distinct brands from that state; certified per state and per day only.
"""
import heapq
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tc2_bound import team_best  # noqa: E402

ROOT = Path(__file__).resolve().parents[1] / 'goal7/pvp-workspace'
sys.path.insert(0, str(ROOT))
from hexudon.models import Agent, Board, Kind, Terrain  # noqa: E402

INF = 1 << 30


def forward(board, roads, source, index):
    """Dijkstra from source; index 0 = time, 1 = fuel (origin-cell costs)."""
    dist = {source: 0}
    queue = [(0, source)]
    while queue:
        d, u = heapq.heappop(queue)
        if d != dist[u]:
            continue
        w = board.costs(u, roads)[index]
        for _, v in board.neighbors(u):
            if d + w < dist.get(v, INF):
                dist[v] = d + w
                heapq.heappush(queue, (d + w, v))
    return dist


def backward(board, roads, target, index, cells):
    """Cost from every cell to target: edge u->v costs costs(u)."""
    dist = {target: 0}
    queue = [(0, target)]
    while queue:
        d, v = heapq.heappop(queue)
        if d != dist[v]:
            continue
        for _, u in board.neighbors(v):  # hex adjacency is symmetric
            if u not in cells:
                continue
            nd = d + board.costs(u, roads)[index]
            if nd < dist.get(u, INF):
                dist[u] = nd
                heapq.heappush(queue, (nd, u))
    return dist


def pareto(items):
    items = sorted(set(items))
    keep = []
    for it in items:
        if not any(all(k[i] <= it[i] for i in range(len(it))) for k in keep):
            keep.append(it)
    return keep


def patrol_sets(start, fuel0, limit, budget, stalls, brand_of, legs, cap):
    """legs[(a, b)] = (direct (time, fuel) or None, refuel candidates [(d_ac, e_ac, tau_c, d_cb, e_cb)])."""
    init = frozenset([brand_of[start]]) if start in brand_of else frozenset()
    labels = {(start, init): [(0, fuel0)]}
    frontier = [(start, init, 0, fuel0)]
    count = 1
    while frontier:
        nxt = []
        for pos, held, t, f in frontier:
            for s in stalls:
                b = brand_of[s]
                if b in held:
                    continue
                direct, via = legs[pos, s]
                options = []
                if direct and direct[1] <= f and t + direct[0] <= budget:
                    options.append((t + direct[0], f - direct[1]))
                for d_ac, e_ac, tau, d_cb, e_cb in via:
                    if e_ac > f or e_cb > limit:
                        continue
                    arrive = max(t + d_ac, tau) + d_cb
                    if arrive <= budget:
                        options.append((arrive, limit - e_cb))
                if not options:
                    continue
                key = (s, held | {b})
                old = labels.setdefault(key, [])
                for nt, nf in pareto([(o[0], -o[1]) for o in options]):
                    nf = -nf
                    if any(ot <= nt and of >= nf for ot, of in old):
                        continue
                    old[:] = [(ot, of) for ot, of in old if not (nt <= ot and nf >= of)] + [(nt, nf)]
                    nxt.append((s, key[1], nt, nf))
                    count += 1
                    if count > cap:
                        return None
        frontier = nxt
    sets = sorted({held for (_, held) in labels}, key=len, reverse=True)
    maximal = []
    for s in sets:
        if not any(s <= m for m in maximal):
            maximal.append(s)
    return maximal


def main(case_path, result_path, cap=600_000):
    case = json.loads(Path(case_path).read_text())
    res = json.loads(Path(result_path).read_text())
    board = Board.from_json(case['config'])
    cells = {i for i, c in enumerate(board.cells) if c != Terrain.POND}
    stalls = [p for p, s in board.spots.items() if s.stocks > 0]
    brand_of = {p: board.spots[p].brand for p in stalls}
    total = len(set(brand_of.values()))
    rows = []
    for row in res['rows']:
        steps = board.day_steps[row['day']]
        roads = {int(k): v for k, v in row['roads'].items()}
        agents = [Agent(**a) for a in row['start_agents']]
        patrols = [a for a in agents if a.kind == Kind.PATROL]
        tanks = [a.pos for a in agents if a.kind == Kind.REFUEL]
        tau = {}
        for tp in tanks:
            for c, d in forward(board, roads, tp, 0).items():
                tau[c] = min(tau.get(c, INF), d)
        sources = sorted(set(stalls) | {a.pos for a in patrols})
        f_time = {a: forward(board, roads, a, 0) for a in sources}
        f_fuel = {a: forward(board, roads, a, 1) for a in sources}
        b_time = {b: backward(board, roads, b, 0, cells) for b in stalls}
        b_fuel = {b: backward(board, roads, b, 1, cells) for b in stalls}
        legs = {}
        for a in sources:
            for b in stalls:
                if a == b:
                    continue
                direct = (f_time[a].get(b, INF), f_fuel[a].get(b, INF))
                direct = direct if direct[0] < INF else None
                via = []
                for c in cells:
                    if c not in tau or c not in f_time[a] or c not in b_time[b]:
                        continue
                    item = (f_time[a][c], f_fuel[a][c], tau[c], b_time[b][c], b_fuel[b][c])
                    if max(item[0], item[2]) + item[3] <= steps:
                        via.append(item)
                legs[a, b] = (direct, pareto(via))
        per = [patrol_sets(a.pos, a.fuel, board.fuel_limit, steps, stalls, brand_of, legs, cap) for a in patrols]
        if any(p is None for p in per):
            bound, status = None, 'uncertified'
        else:
            bound, status = team_best(per, total), 'exact'
        rows.append((row['day'], steps, len(row['brands']), bound, status,
                     sum(len(v[1]) for v in legs.values()) / max(1, len(legs))))
    return rows, total


if __name__ == '__main__':
    args = sys.argv[1:]
    cap = 600_000
    if '--cap' in args:
        i = args.index('--cap')
        cap = int(args[i + 1])
        args = args[:i] + args[i + 2:]
    rows, nb = main(args[0], args[1], cap)
    for day, steps, got, bound, status, via in rows:
        print(f'day {day} steps {steps:3} base {got:2} tanker-bound {bound} {status} (mean refuel candidates/leg {via:.1f})')
    ok = all(r[3] is not None for r in rows)
    print(f'brands {nb} base TC2 {sum(r[2] for r in rows)} tanker-bound '
          f'{sum(r[3] for r in rows) if ok else "uncertified"} gap '
          f'{sum(r[3] - r[2] for r in rows) if ok else "-"}')
