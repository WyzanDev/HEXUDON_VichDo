"""ML-B next-day road forecast, pure Python (no numpy/sklearn at play time).

Same features as experiments/goal7/forecast_feats.py; multinomial logistic weights in forecast_logistic.json
(trained on 22 live replays; grouped-by-map CV accuracy 0.904 vs 0.857 for the rule forecast).
Only information available at play time is used: served road states of days 0..d, own traffic of days 0..d (day d =
the candidate plan's traffic), and the team count the solver uses.
"""
from __future__ import annotations

from collections import deque
from dataclasses import replace
import json
import math
from pathlib import Path

from .models import Terrain
from .simulator import next_roads

_MODEL = None
_STATIC = {}


def _model():
    global _MODEL
    if _MODEL is None:
        _MODEL = json.loads(Path(__file__).with_name('forecast_logistic.json').read_text())
    return _MODEL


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


def _static(board, road_cells):
    key = (len(board.cells), tuple(road_cells[:8]), len(road_cells))
    if key not in _STATIC:
        spot_dist = _bfs(board, list(board.spots))
        spots3 = {}
        for p in road_cells:
            d = _bfs(board, [p])
            spots3[p] = sum(1 for s in board.spots if d.get(s, 99) <= 3)
        cellset = set(road_cells)
        degree = {p: sum(1 for k in range(6) if (v := board.neighbor(p, k)) is not None and board.cells[v] == Terrain.ROAD)
                  for p in road_cells}
        nbrs = {p: [v for k in range(6) if (v := board.neighbor(p, k)) is not None and v in cellset] for p in road_cells}
        _STATIC[key] = {'spot_dist': spot_dist, 'spots3': spots3, 'degree': degree, 'nbrs': nbrs}
    return _STATIC[key]


def _mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def forecast(board, players, served, own, day, inferred_history):
    """Predicted road status for day+1. served: list of {cell: status} for days 0..day; own: list of Counters for
    days 0..day (own[day] = today's candidate traffic). Falls back to the rule forecast on any problem."""
    b = replace(board, players=players)
    hist = inferred_history(b, own[:day], served[day]) if day >= 1 else None
    rule = next_roads(b, [*hist, own[day]]) if hist is not None else dict(served[day])
    if day < 1:
        return rule
    try:
        m = _model()
        opp_est = hist[-1] - own[day - 1]
        today, yest = served[day], served[day - 1]
        cells = sorted(today)
        st = _static(board, cells)
        hot_today = sum(1 for v in today.values() if v > 0) / max(1, len(today))
        n_days = len(board.day_steps)
        out = {}
        for p in cells:
            past = [served[k].get(p, 0) for k in range(day + 1)]
            x = [today[p], yest.get(p, 0), own[day][p], own[day - 1][p], own[day - 2][p] if day >= 2 else 0,
                 opp_est.get(p, 0), rule.get(p, 0), _mean(past), _mean([v > 0 for v in past]),
                 st['spot_dist'].get(p, 99), st['spots3'][p], st['degree'][p],
                 _mean([today.get(v, 0) for v in st['nbrs'][p]]),
                 players, board.busy_threshold, board.jammed_threshold,
                 day / n_days, board.day_steps[day + 1] if day + 1 < n_days else 0, hot_today, len(board.starts)]
            z = [(xi - mu) / sd for xi, mu, sd in zip(x, m['mu'], m['sd'])]
            scores = [sum(c * zi for c, zi in zip(row, z)) + b0 for row, b0 in zip(m['coef'], m['intercept'])]
            out[p] = int(m['classes'][max(range(len(scores)), key=scores.__getitem__)])
        for p, v in rule.items():
            out.setdefault(p, v)
        return out
    except Exception:  # never break the live solver on a model problem
        return rule
