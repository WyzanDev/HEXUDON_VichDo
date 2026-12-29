"""ML-B: learn tomorrow's road status per road cell from information available at play time (goal7, 18/11/2026).

Data: 22 live replays (maquy 4 teams, BR12 5 teams), team huy, days d = 1..D-2, target = served status on d+1.
Features (play-time only): served status today/yesterday, own traffic d, d-1, d-2, H3S inferred opponent load and the
H3S forecast, 'repeat' forecast, cell history (mean status so far, hot share), static map features (spot distance,
spots within 3 steps, road degree), neighbour mean status today, map context (team count, thresholds, day share,
next day steps, today's hot share).
Evaluation: grouped K-fold by map, plus train-on-one-tournament / test-on-the-other. Baselines: H3S forecast, repeat.
Usage: .venv-ml/bin/python experiments/goal7/forecast_ml.py
"""
import glob
import json
import sys
from collections import Counter, deque
from dataclasses import replace
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'deliverables/hexudon-pvp-20261118-h3s/claudesolution/runtime'))
from hexudon.models import Agent, Board, Terrain  # noqa: E402
from hexudon.simulator import next_roads, simulate_day  # noqa: E402
from pvp_solver import inferred_history, road_lower_bound  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from forecast_feats import day_rows, static  # noqa: E402

FILES = (sorted(glob.glob(str(ROOT / 'artifacts/live-maquy-20261117/logs/replays/*.json')))
         + sorted(glob.glob(str(ROOT / 'artifacts/br12-20261116/*-replay.json'))))


def bfs(board, sources):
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


def build():
    X, y, g, fam, base_h3s, base_rep, names = [], [], [], [], [], [], []
    for gi, f in enumerate(FILES):
        d = json.load(open(f))
        if 'data' in d:
            d = d['data']
            cfg = dict(json.load(open(f.replace('-replay.json', '-config.json'))))
        else:
            cfg = dict(d.get('map_config') or {})
        teams = [t['team_id'] if isinstance(t, dict) else t for t in d['teams']]
        if 'huy' not in teams:
            continue
        cfg['players'] = len(teams)
        board = Board.from_json(cfg)
        days = d['replay']['days']
        own, served = [], []
        for di, day in enumerate(days):
            roads = {int(k): v for k, v in day['road_condition'].items()}
            served.append(roads)
            t = next(t for t in day['teams'] if t['team_id'] == 'huy')
            fr = t['frames']
            traffic = Counter()
            for x in fr[:-1]:  # occupancy at the start of every step, as in simulate_day
                for a in x['agents']:
                    if board.cells[a['cell']] == Terrain.ROAD:
                        traffic[a['cell']] += 1
            own.append(traffic)
        road_cells = sorted(served[0])
        st = static(board, road_cells)
        served_players = int(json.load(open(f.replace('-replay.json', '-config.json'))).get('players', 1)) if 'br12' in f else 1
        family = 'maquy' if 'maquy' in f else 'br12'
        nlb = 1
        for di in range(1, len(days) - 1):
            nlb = max(nlb, road_lower_bound(replace(board, players=1), own[:di], served[di]))
            players = served_players if served_players > 1 else nlb
            cells, rows, h3s = day_rows(board, players, served, own, di, len(days), st)
            for p, feat in zip(cells, rows):
                X.append(feat)
                y.append(served[di + 1][p])
                g.append(gi)
                fam.append(family)
                names.append(Path(f).name)
                base_h3s.append(h3s[p])
                base_rep.append(served[di][p])
    return (np.array(X, float), np.array(y), np.array(g), np.array(fam), np.array(base_h3s), np.array(base_rep), np.array(names))


_BFS = {}


def bfs_cache(board, p):
    key = (id(board), p)
    if key not in _BFS:
        _BFS[key] = bfs(board, [p])
    return _BFS[key]


def scores(y, p):
    hot_t, hot_p = y > 0, p > 0
    return (np.mean(p == y), np.sum(hot_t & hot_p) / max(1, hot_t.sum()), np.sum(hot_t & hot_p) / max(1, hot_p.sum()),
            np.mean(np.abs(p - y)))


def report(name, y, p):
    a, r, pr, e = scores(y, p)
    print(f'{name:34s} acc {a:.3f}  hot recall {r:.3f}  hot precision {pr:.3f}  mean|err| {e:.3f}')


def main():
    X, y, g, fam, h3s, rep, names = build()
    print('rows', len(y), 'maps', len(set(g)), 'class share', np.bincount(y) / len(y))
    pred_gb, pred_lr = np.zeros_like(y), np.zeros_like(y)
    for tr, te in GroupKFold(5).split(X, y, g):
        gb = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=31, random_state=0)
        gb.fit(X[tr], y[tr])
        pred_gb[te] = gb.predict(X[te])
        lr = LogisticRegression(max_iter=2000, C=1.0)
        mu, sd = X[tr].mean(0), X[tr].std(0) + 1e-9
        lr.fit((X[tr] - mu) / sd, y[tr])
        pred_lr[te] = lr.predict((X[te] - mu) / sd)
    print('== grouped 5-fold by map (all 22 maps)')
    report('H3S forecast', y, h3s)
    report('repeat (tomorrow = today)', y, rep)
    report('logistic', y, pred_lr)
    report('GBDT', y, pred_gb)
    for train_f, test_f in (('maquy', 'br12'), ('br12', 'maquy')):
        tr, te = fam == train_f, fam == test_f
        gb = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=31, random_state=0)
        gb.fit(X[tr], y[tr])
        print(f'== train {train_f} -> test {test_f}')
        report('H3S forecast', y[te], h3s[te])
        report('GBDT', y[te], gb.predict(X[te]))


def save_lomo(out_dir):
    """Leave-one-map-out GBDT models (one per replay file) for the selector test."""
    import pickle
    X, y, g, fam, h3s, rep, names = build()
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    for name in sorted(set(names)):
        tr = names != name
        gb = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=31, random_state=0)
        gb.fit(X[tr], y[tr])
        pickle.dump(gb, open(Path(out_dir) / (name + '.pkl'), 'wb'))
    print('saved', len(set(names)), 'models')


if __name__ == '__main__':
    if len(sys.argv) > 2 and sys.argv[1] == 'save':
        save_lomo(sys.argv[2])
    else:
        main()
