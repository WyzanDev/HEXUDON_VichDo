"""Handoff state features for the learned tie ranker (BR12_DIAGNOSIS.md 23.12).

Copied verbatim from experiments/goal7/handoff_model.py (state_features, dijkstra, fastest) so the live planner and
the training pipeline compute identical features.
"""
from collections import Counter
import heapq
import math

from .models import Kind

INF = 1 << 30
MAXP = 6


def dijkstra(board, roads, src, index):
    dist = {src: 0}
    q = [(0, src)]
    while q:
        d, u = heapq.heappop(q)
        if d != dist[u]:
            continue
        w = board.costs(u, roads)[index]
        for _, v in board.neighbors(u):
            if d + w < dist.get(v, INF):
                dist[v] = d + w
                heapq.heappush(q, (d + w, v))
    return dist


def fastest(board, roads, src):
    """time and fuel of the fastest path from src to every cell."""
    dist = {src: (0, 0)}
    q = [(0, 0, src)]
    while q:
        t, f, u = heapq.heappop(q)
        if (t, f) != dist[u]:
            continue
        ct, cf = board.costs(u, roads)
        for _, v in board.neighbors(u):
            c = (t + ct, f + cf)
            if c < dist.get(v, (INF, INF)):
                dist[v] = c
                heapq.heappush(q, (*c, v))
    return dist


def state_features(board, agents, roads, steps, brands_have, days_left, day_frac):
    L = board.fuel_limit
    pat = [a for a in agents if a.kind == Kind.PATROL]
    tank = [a for a in agents if a.kind == Kind.REFUEL]
    stalls = [(p, s.brand) for p, s in board.spots.items() if s.stocks > 0]
    by_brand = Counter(b for _, b in stalls)
    allb = sorted(by_brand)
    nb = len(allb) or 1
    missing = [b for b in allb if b not in brands_have]
    rare = [b for b in allb if by_brand[b] == 1]
    tdist = dijkstra(board, roads, tank[0].pos, 0) if tank else {}
    per = []
    team_time = {b: INF for b in allb}  # earliest team arrival at a stall of brand b (time only)
    team_fuel = {b: INF for b in allb}  # same, restricted to paths driveable on own fuel
    for a in pat:
        fp = fastest(board, roads, a.pos)
        eco = dijkstra(board, roads, a.pos, 1)
        reach_n = reach_f = 0
        for p, b in stalls:
            t, f = fp.get(p, (INF, INF))
            if t <= steps:
                reach_n += 1
                team_time[b] = min(team_time[b], t)
                if f <= a.fuel:
                    reach_f += 1
                    team_fuel[b] = min(team_fuel[b], t)
        to_tank = eco.get(tank[0].pos, INF) if tank else INF
        tank_to = tdist.get(a.pos, INF)
        per.append([a.fuel / L, float(to_tank <= a.fuel), min(1.0, tank_to / max(1, steps)),
                    reach_n / max(1, len(stalls)), reach_f / max(1, len(stalls)),
                    min(2.0, a.fuel / max(1, steps))])
    per.sort(key=lambda r: -r[0])
    per = per[:MAXP] + [[0.0] * 6] * (MAXP - len(per))
    flat = [x for r in per for x in r]
    cols = list(zip(*per[:len(pat)])) if pat else [[0.0]] * 6

    def stats(v):
        v = list(v)
        m = sum(v) / len(v)
        return [m, min(v), max(v), math.sqrt(sum((x - m) ** 2 for x in v) / len(v))]
    agg = [x for c in cols for x in stats(c)]

    def counts(bs, table, frac=1.0):
        return sum(1 for b in bs if table[b] <= frac * steps) / max(1, len(bs)) if bs else 1.0
    brand_feats = []
    for bs in (allb, missing, rare):
        brand_feats += [counts(bs, team_time), counts(bs, team_fuel), counts(bs, team_time, 0.5),
                        counts(bs, team_fuel, 0.5)]
    jam = list(roads.values())
    road_feats = [sum(1 for s in jam if s == 1) / max(1, len(jam)), sum(1 for s in jam if s == 2) / max(1, len(jam))]
    ctx = [days_left, day_frac, steps / max(board.day_steps), L / max(1, steps), len(pat) / MAXP,
           board.players / 5, len(missing) / nb, len(rare) / nb]
    return flat + agg + brand_feats + road_feats + ctx


