"""Remaining-coverage slack (E3, 27/11/2026): steps the patrols still have minus the steps needed to cover the brands still missing.

slack = remaining_steps - max over patrols of the open-path length (clear roads, steps) of a min-max k-path cover of one
spot per missing brand starting at the patrols' end cells. Deterministic: farthest-first cheapest insertion over all spots of
a brand, then relocate / 2-opt passes with fixed order (no randomness). Fuel is reported separately (fuel_need - fuel) and
only enters through slack_fuel = slack - REFUEL_STEPS * (refuels the cover needs beyond the patrol's tank). Clear roads,
fastest routes (time, fuel tie-break).
"""
import heapq
import os
import random

REFUEL_STEPS = int(os.environ.get('HEXUDON_COV_REFUEL', '8'))
_DIST = {}


def _dijkstra(board, src):
    dist = {src: (0, 0)}
    queue = [(0, 0, src)]
    while queue:
        t, f, pos = heapq.heappop(queue)
        if dist[pos] != (t, f):
            continue
        dt, df = board.costs(pos, {})
        for _, dest in board.neighbors(pos):
            cand = (t + dt, f + df)
            if cand < dist.get(dest, (1 << 30, 1 << 30)):
                dist[dest] = cand
                heapq.heappush(queue, (cand[0], cand[1], dest))
    return dist


def table(board, src):
    key = id(board)
    ent = _DIST.get(key)
    if ent is None or ent[0] is not board:
        if len(_DIST) > 8:
            _DIST.clear()
        ent = _DIST[key] = (board, {})
    cache = ent[1]
    d = cache.get(src)
    if d is None:
        d = cache[src] = _dijkstra(board, src)
    return d


def _plen(start, seq, D):
    n, u = 0, start
    for v in seq:
        n += D(u, v)
        u = v
    return n


def cover(board, starts, missing, passes=3):
    """-> (max path length, [paths of spot positions]); starts = patrol cells; missing = set of brand ids."""
    k = len(starts)
    groups = {}
    for p, s in sorted(board.spots.items()):
        if s.brand in missing and s.stocks > 0:
            groups.setdefault(s.brand, []).append(p)
    if not groups or k == 0:
        return 0, [[] for _ in starts], {}
    big = 10_000

    def D(u, v):
        return table(board, u).get(v, (big, 0))[0]

    def cost(paths):
        ls = [_plen(s, p, D) for s, p in zip(starts, paths)]
        return max(ls), sum(ls)

    order = sorted(groups, key=lambda b: (-min(D(s, p) for s in starts for p in groups[b]), b))
    paths = [[] for _ in starts]
    for b in order:
        best = None
        for a in range(k):
            base = [_plen(s, p, D) for s, p in zip(starts, paths)]
            for p in groups[b]:
                for j in range(len(paths[a]) + 1):
                    cand = paths[a][:j] + [p] + paths[a][j:]
                    la = _plen(starts[a], cand, D)
                    mx = max([la] + [x for i, x in enumerate(base) if i != a])
                    tot = sum(base) - base[a] + la
                    c = (mx, tot, a, j, p)
                    if best is None or c < best:
                        best = c
        _, _, a, j, p = best
        paths[a].insert(j, p)
    cur = cost(paths)
    brand_of = lambda p: board.spots[p].brand
    for _ in range(passes):
        improved = False
        for a in range(k):  # relocate each brand to its best (spot, path, position)
            for p in list(paths[a]):
                if p not in paths[a]:
                    continue
                b = brand_of(p)
                trial = [list(x) for x in paths]
                trial[a].remove(p)
                best = (cur, None)
                for a2 in range(k):
                    for q in groups[b]:
                        for j in range(len(trial[a2]) + 1):
                            t2 = [list(x) for x in trial]
                            t2[a2].insert(j, q)
                            c = cost(t2)
                            if c < best[0]:
                                best = (c, t2)
                if best[1] is not None:
                    cur, paths, improved = best[0], best[1], True
        for a in range(k):  # 2-opt
            seq = paths[a]
            for i in range(len(seq) - 1):
                for j in range(i + 1, len(seq)):
                    t = seq[:i] + seq[i:j + 1][::-1] + seq[j + 1:]
                    t2 = list(paths)
                    t2[a] = t
                    c = cost(t2)
                    if c < cur:
                        cur, paths, seq, improved = c, t2, t, True
        if not improved:
            break
    return cur[0], paths, groups


def _improve(starts, paths, D, rng, iters):
    """Seeded relocate / 2-opt / tail-swap / or-opt local search on (max, sum) path length (as analysis/kcover.py)."""
    def cost(ps):
        ls = [_plen(s, p, D) for s, p in zip(starts, ps)]
        return max(ls), sum(ls)
    best = cost(paths)
    for _ in range(iters):
        ps = [p[:] for p in paths]
        k = len(ps)
        mv = rng.random()
        a = rng.randrange(k)
        if not ps[a]:
            continue
        if mv < 0.4:
            i = rng.randrange(len(ps[a]))
            v = ps[a].pop(i)
            b = rng.randrange(k)
            pos = min(range(len(ps[b]) + 1), key=lambda j: _plen(starts[b], ps[b][:j] + [v] + ps[b][j:], D))
            ps[b].insert(pos, v)
        elif mv < 0.7:
            if len(ps[a]) < 3:
                continue
            i, j = sorted(rng.sample(range(len(ps[a])), 2))
            ps[a][i:j + 1] = reversed(ps[a][i:j + 1])
        elif mv < 0.85 and k > 1:
            b = rng.randrange(k)
            if a == b:
                continue
            i = rng.randrange(len(ps[a]) + 1)
            j = rng.randrange(len(ps[b]) + 1)
            ps[a], ps[b] = ps[a][:i] + ps[b][j:], ps[b][:j] + ps[a][i:]
        else:
            if len(ps[a]) < 2:
                continue
            i = rng.randrange(len(ps[a]))
            n = rng.randint(1, min(3, len(ps[a]) - i))
            seg = ps[a][i:i + n]
            del ps[a][i:i + n]
            b = rng.randrange(k)
            pos = min(range(len(ps[b]) + 1), key=lambda j: _plen(starts[b], ps[b][:j] + seg + ps[b][j:], D))
            ps[b][pos:pos] = seg
        c = cost(ps)
        if c <= best:
            best, paths = c, ps
    return paths, best


def cover_full(board, starts, missing, restarts=6, iters=4000):
    """kcover-style estimate (one representative spot per brand: nearest to any start), seeded, deterministic;
    -> (max length, paths). Returns the better of this and the greedy cover()."""
    mx0, paths0, groups = cover(board, starts, missing)
    if not groups or len(groups) < 2:
        return mx0, paths0
    big = 10_000

    def D(u, v):
        return table(board, u).get(v, (big, 0))[0]

    reps = [min(ps, key=lambda p: min(D(s, p) for s in starts)) for _, ps in sorted(groups.items())]
    rng = random.Random(1)
    best = None
    for _ in range(restarts):
        order = reps[:]
        rng.shuffle(order)
        paths = [[] for _ in starts]
        for v in order:
            opts = []
            for b in range(len(starts)):
                for j in range(len(paths[b]) + 1):
                    cand = paths[b][:j] + [v] + paths[b][j:]
                    opts.append((_plen(starts[b], cand, D), b, j))
            _, b, j = min(opts)
            paths[b].insert(j, v)
        paths, c = _improve(starts, paths, D, rng, iters)
        if best is None or c < best[0]:
            best = (c, paths)
    if best[0][0] < mx0:
        return best[0][0], best[1]
    return mx0, paths0


def slack(board, patrols, missing, remaining, full=True):
    """patrols = [(pos, fuel)], missing = brand ids, remaining = steps per patrol still to play.
    -> dict(slack, slack_fuel, cover, fuel_short, n_missing)."""
    if not missing:
        return dict(slack=remaining, slack_fuel=remaining, cover=0, fuel_short=0, n_missing=0)
    starts = [p for p, _ in patrols]
    if full:
        mx, paths = cover_full(board, starts, set(missing))
    else:
        mx, paths, _ = cover(board, starts, set(missing))
    short = 0
    refuels = 0
    for (pos, fuel), path in zip(patrols, paths):
        need, u = 0, pos
        for v in path:
            need += table(board, u).get(v, (0, 10_000))[1]
            u = v
        short = max(short, need - fuel)
        if need > fuel:
            refuels += -(-(need - fuel) // max(1, board.fuel_limit))
    return dict(slack=remaining - mx, slack_fuel=remaining - mx - REFUEL_STEPS * refuels, cover=mx, fuel_short=short,
                n_missing=len(missing))
