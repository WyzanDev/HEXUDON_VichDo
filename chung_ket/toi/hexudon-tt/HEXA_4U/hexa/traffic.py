"""Scenario for the other teams' road traffic in the planning window.

The server only reports road statuses, never the other teams' paths. We keep our
own contribution exact (the solver simulates it) and model the rest:

* infer the other teams' stays behind today's statuses (status interval minus ours);
* for the following days, old congestion fades and moves to nearby road cells,
  keeping the same total level;
* when there is (almost) no congestion, e.g. right after day 1, add a minimum noise level.

With a single player (practice) there are no other teams and everything is zero.
"""
from __future__ import annotations

import random

from .game import Game

DECAY = 0.55            # share of a cell's load that stays on the same cell the next day
SPREAD_RADIUS = 2       # new congestion appears within this many road hops of old congestion
MIN_LEVEL_SHARE = 0.03  # minimum share of road cells carrying a busy level of others' traffic


def _road_neighbours(game: Game) -> dict[int, list[int]]:
    w, h = game.width, game.height
    even = ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (0, -1))
    odd = ((-1, -1), (-1, 0), (0, 1), (1, 0), (1, -1), (0, -1))
    roads = set(game.roads)
    out: dict[int, list[int]] = {}
    for c in game.roads:
        r, col = divmod(c, w)
        lst = []
        for dr, dc in (even if r % 2 == 0 else odd):
            rr, cc = r + dr, col + dc
            if 0 <= rr < h and 0 <= cc < w and rr * w + cc in roads:
                lst.append(rr * w + cc)
        out[c] = lst
    return out


def _within(nbrs: dict[int, list[int]], start: int, radius: int) -> list[int]:
    seen = {start}
    frontier = [start]
    for _ in range(radius):
        nxt = []
        for c in frontier:
            for v in nbrs.get(c, ()):
                if v not in seen:
                    seen.add(v)
                    nxt.append(v)
        frontier = nxt
    seen.discard(start)
    return list(seen)


def others_scenario(game: Game, day: int, statuses: dict[int, int], our_prev1: dict[int, float],
                    our_prev2: dict[int, float], n_window: int, seed: int) -> list[dict[int, float]]:
    """Return n_window maps cell -> others' stays: [day-1, day, ..., day+n_window-2]."""
    empty = [dict() for _ in range(n_window)]
    if game.players <= 1 or not game.roads:
        return empty
    rng = random.Random(seed)
    p = game.players
    lo_hi = {0: (0.0, game.busy * p), 1: (game.busy * p, game.jammed * p), 2: (game.jammed * p, game.jammed * p * 1.5)}
    # others' load over the two previous days, then split evenly between them
    prev = {}
    for c in game.roads:
        lo, hi = lo_hi[statuses.get(c, 0)]
        ours = our_prev1.get(c, 0.0) + our_prev2.get(c, 0.0)
        mid = 0.5 * (lo + hi) if statuses.get(c, 0) else 0.0
        est = max(0.0, mid - ours)
        if est > 0:
            prev[c] = est / 2.0
    nbrs = _road_neighbours(game)
    min_level = MIN_LEVEL_SHARE * len(game.roads) * game.busy * p / 2.0
    out = [dict(prev)]
    cur = prev
    for _ in range(1, n_window):
        level = sum(cur.values())
        nxt: dict[int, float] = {}
        for c, v in cur.items():
            nxt[c] = nxt.get(c, 0.0) + DECAY * v
            moved = (1.0 - DECAY) * v
            near = _within(nbrs, c, SPREAD_RADIUS) or [c]
            for _ in range(2):
                t = rng.choice(near)
                nxt[t] = nxt.get(t, 0.0) + moved / 2.0
        if level < min_level:
            seeds = rng.sample(game.roads, k=max(1, min(len(game.roads), int(MIN_LEVEL_SHARE * len(game.roads)))))
            share = (min_level - level) / len(seeds)
            for c in seeds:
                nxt[c] = nxt.get(c, 0.0) + share
            level = min_level
        total = sum(nxt.values())
        if total > 0:
            scale = level / total
            nxt = {c: v * scale for c, v in nxt.items()}
        out.append(nxt)
        cur = nxt
    return out
