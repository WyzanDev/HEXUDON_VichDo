"""A_CG: marginal-cost road toll for the decoder (Pigouvian), computed once per day from the inferred all-team history
and our own traffic of the last day. toll(c) = round(12 * mu * kappa * 2 * Delta(c) * max(1, x(c))) in the decoder's price units
(12 per step), where
  T(c)     = history[-1][c] + own[-1][c]          tomorrow's two-day total if today's own traffic repeats yesterday's,
  w(c)     = duration of one pass at today's status (traffic counts occupied steps),
  Delta(c) = dur(status((T + w) / n)) - dur(status(T / n))   extra steps per own pass tomorrow caused by one more pass today,
  x(c)     = own[-1][c] / w(c)                    our passes yesterday (persistence of our footprint),
  2        = days d+1 and d+2, kappa = calibrated persistence/realisation of our passes.
Only the decoder's time-first route price is tolled; route time and fuel stay true, so every plan is exact and feasible."""
from collections import Counter
from .models import Terrain

ROAD_STEP = (1, 2, 4)


def _status(board, total):
    share = total / board.players
    return 2 if share >= board.jammed_threshold else 1 if share >= board.busy_threshold else 0


def congestion_toll(board, history, own, roads, mu, kappa):
    """-> list[int] per cell, or None when no toll applies (no history, one player, mu <= 0, all zero)."""
    if mu <= 0 or not history or not own or board.players < 2:
        return None
    last, mine = history[-1], Counter(own[-1])
    toll = [0] * len(board.cells)
    for pos, terrain in enumerate(board.cells):
        if terrain != Terrain.ROAD:
            continue
        w = ROAD_STEP[roads.get(pos, 0)]
        total = last[pos] + mine[pos]
        delta = ROAD_STEP[_status(board, total + w)] - ROAD_STEP[_status(board, total)]
        if delta <= 0:
            continue
        passes = max(1, round(mine[pos] / w))
        toll[pos] = int(round(12 * mu * kappa * 2 * delta * passes))
    return toll if any(toll) else None
