"""Play-time features for the ML-B road forecast (shared by training and the selector test).

All inputs are known when the day-d plan is chosen: served road states of days 0..d, own traffic of days 0..d
(day d = the candidate plan's traffic), the team count the solver uses (served count, or the H3S lower bound when
the server says 1).
"""
from collections import deque
from dataclasses import replace

import numpy as np

from hexudon.models import Terrain
from hexudon.simulator import next_roads
from pvp_solver import inferred_history


def _bfs(board, sources):
    dist = {s: 0 for s in sources}
    q = deque(sources)
    while q:
        u = q.popleft()
        for k in range(6):
            v = board.neighbor(u, k)
            if v is not None and v not in dist and board.cells[v] != Terrain.POND:
                dist[v] = dist[u] + 1
                q.append(v)
    return dist


def static(board, road_cells):
    spot_dist = _bfs(board, list(board.spots))
    spots3 = {}
    for p in road_cells:
        d = _bfs(board, [p])
        spots3[p] = sum(1 for s in board.spots if d.get(s, 99) <= 3)
    degree = {p: sum(1 for k in range(6) if (v := board.neighbor(p, k)) is not None and board.cells[v] == Terrain.ROAD)
              for p in road_cells}
    nbrs = {p: [v for k in range(6) if (v := board.neighbor(p, k)) is not None and v in road_cells] for p in road_cells}
    return {'spot_dist': spot_dist, 'spots3': spots3, 'degree': degree, 'nbrs': nbrs}


def day_rows(board, players, served, own, di, n_days, st):
    """Feature rows (one per road cell, sorted) for forecasting day di+1, plus the H3S rule forecast."""
    b = replace(board, players=players)
    hist = inferred_history(b, own[:di], served[di]) if di >= 1 else None
    h3s = next_roads(b, [*hist, own[di]]) if hist is not None else dict(served[di])
    opp_est = (hist[-1] - own[di - 1]) if hist is not None else {}
    today = served[di]
    yest = served[di - 1] if di >= 1 else today
    hot_today = sum(1 for v in today.values() if v > 0) / max(1, len(today))
    cells = sorted(today)
    rows = []
    for p in cells:
        past = [served[k][p] for k in range(di + 1)]
        rows.append([today[p], yest[p], own[di][p], own[di - 1][p] if di >= 1 else 0, own[di - 2][p] if di >= 2 else 0,
                     opp_est.get(p, 0), h3s[p], np.mean(past), np.mean([v > 0 for v in past]),
                     st['spot_dist'].get(p, 99), st['spots3'][p], st['degree'][p],
                     np.mean([today[v] for v in st['nbrs'][p]]) if st['nbrs'][p] else 0,
                     players, board.busy_threshold, board.jammed_threshold,
                     di / n_days, board.day_steps[di + 1] if di + 1 < n_days else 0, hot_today, len(board.starts)])
    return cells, np.array(rows, float), h3s
