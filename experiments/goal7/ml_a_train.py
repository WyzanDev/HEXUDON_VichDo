"""ML-A learned selector (19/11): features from the two candidate end states (handoff features, same as the tie ranker)
plus today's score difference; labels from cf_eval (horizon 2, 2 seeds) in artifacts/live-maquy-20261117/ml/labels*.jsonl.
Leave-one-map-out CV; decision metrics (sum of chosen ΔTC2/ΔTC3 vs always-incumbent) against baselines.
Usage: .venv-ml/bin/python experiments/goal7/ml_a_train.py"""
import glob, json, math, sys, heapq
from collections import Counter
from pathlib import Path
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cf_eval import ROOT, load_case, prefix  # noqa
from hexudon.models import Agent, Kind  # noqa
INF = 1 << 30; MAXP = 6

def dijkstra(board, roads, src, index):
    dist = {src: 0}; q = [(0, src)]
    while q:
        d, u = heapq.heappop(q)
        if d != dist[u]: continue
        w = board.costs(u, roads)[index]
        for _, v in board.neighbors(u):
            if d + w < dist.get(v, INF): dist[v] = d + w; heapq.heappush(q, (d + w, v))
    return dist

def fastest(board, roads, src):
    best = {src: (0, 0)}; q = [(0, 0, src)]
    while q:
        t, f, u = heapq.heappop(q)
        if (t, f) != best[u]: continue
        dt, df = board.costs(u, roads)
        for _, v in board.neighbors(u):
            c = (t + dt, f + df)
            if c < best.get(v, (INF, INF)): best[v] = c; heapq.heappush(q, (*c, v))
    return best

def state_features(board, agents, roads, steps, brands_have, days_left, day_frac):
    L = board.fuel_limit
    pat = [a for a in agents if a.kind == Kind.PATROL]; tank = [a for a in agents if a.kind == Kind.REFUEL]
    stalls = [(p, s.brand) for p, s in board.spots.items() if s.stocks > 0]
    by_brand = Counter(b for _, b in stalls); allb = sorted(by_brand); nb = len(allb) or 1
    missing = [b for b in allb if b not in brands_have]; rare = [b for b in allb if by_brand[b] == 1]
    tdist = dijkstra(board, roads, tank[0].pos, 0) if tank else {}
    per = []; team_time = {b: INF for b in allb}; team_fuel = {b: INF for b in allb}
    for a in pat:
        fp = fastest(board, roads, a.pos); eco = dijkstra(board, roads, a.pos, 1); rn = rf = 0
        for p, b in stalls:
            t, f = fp.get(p, (INF, INF))
            if t <= steps:
                rn += 1; team_time[b] = min(team_time[b], t)
                if f <= a.fuel: rf += 1; team_fuel[b] = min(team_fuel[b], t)
        to_tank = eco.get(tank[0].pos, INF) if tank else INF; tank_to = tdist.get(a.pos, INF)
        per.append([a.fuel / L, float(to_tank <= a.fuel), min(1.0, tank_to / max(1, steps)), rn / max(1, len(stalls)),
                    rf / max(1, len(stalls)), min(2.0, a.fuel / max(1, steps))])
    per.sort(key=lambda r: -r[0]); per = per[:MAXP] + [[0.0] * 6] * (MAXP - len(per))
    cols = list(zip(*per[:len(pat)])) if pat else [[0.0]] * 6
    def stats(v):
        v = list(v); m = sum(v) / len(v); return [m, min(v), max(v), math.sqrt(sum((x - m) ** 2 for x in v) / len(v))]
    agg = [x for c in cols for x in stats(c)]
    def counts(bs, table, frac=1.0):
        return sum(1 for b in bs if table[b] <= frac * steps) / max(1, len(bs)) if bs else 1.0
    bf = []
    for bs in (allb, missing, rare):
        bf += [counts(bs, team_time), counts(bs, team_fuel), counts(bs, team_time, .5), counts(bs, team_fuel, .5)]
    jam = list(roads.values())
    rf_ = [sum(1 for s in jam if s == 1) / max(1, len(jam)), sum(1 for s in jam if s == 2) / max(1, len(jam))]
    ctx = [days_left, day_frac, steps / max(board.day_steps), L / max(1, steps), len(pat) / MAXP, board.players / 5,
           len(missing) / nb, len(rare) / nb]
    return [x for r in per for x in r] + agg + bf + rf_ + ctx

def build():
    rows = []
    for f in sorted(glob.glob(str(ROOT / 'artifacts/live-maquy-20261117/ml/labels*.jsonl'))):
        for line in open(f):
            r = json.loads(line)
            if r['same']: continue
            case = load_case(r['case']); dump = json.loads((ROOT / r['dump']).read_text())
            board, history, brands = prefix(case, dump, r['day'])
            d = r['day']; roads = {int(p): v for p, v in dump['days'][d]['roads'].items()}
            nd = d + 1; steps = board.day_steps[nd]; days_left = (len(board.day_steps) - nd) / len(board.day_steps)
            feats = {}
            for k in ('inc', 'alt'):
                ag = [Agent.from_json(a) for a in r[k]['end']]
                # brands collected after today: union recorded in today[0] count only; approximate by prefix brands
                feats[k] = state_features(board, ag, roads, steps, brands, days_left, nd / len(board.day_steps))
            ti, ta = r['inc']['today'], r['alt']['today']
            today = [ta[0] - ti[0], ta[1] - ti[1], ta[2] - ti[2]]
            diff = [a - b for a, b in zip(feats['alt'], feats['inc'])]
            y = [sum(x[i] for x in r['diffs']) / len(r['diffs']) for i in range(3)]
            rows.append(dict(map=Path(r['case']).name, day=d, x=today + diff + feats['inc'], y=y, today=today,
                             seeds=r['diffs']))
    return rows

if __name__ == '__main__':
    cache = ROOT / 'artifacts/live-maquy-20261117/ml/ml_a_rows.json'
    rows = json.loads(cache.read_text()) if cache.exists() else build()
    cache.write_text(json.dumps(rows))
    X = np.array([r['x'] for r in rows], float); Y = np.array([r['y'] for r in rows], float)
    maps = np.array([r['map'] for r in rows]); key = Y[:, 1] * 1000 + Y[:, 2]  # lexicographic TC2 then TC3 (TC1 ~ 0)
    lab = (key > 0).astype(int); w = np.abs(Y[:, 1]) * 5 + np.minimum(np.abs(Y[:, 2]), 10) / 10 + 0.1
    print('rows', len(rows), 'maps', len(set(maps)), 'alt-better', lab.sum())
    def score(choose):
        c = np.asarray(choose, bool); return Y[c, 1].sum(), Y[c, 2].sum(), int(c.sum())
    res = {'always-inc': score(np.zeros(len(rows))), 'always-alt': score(np.ones(len(rows))),
           'today-key': score([tuple(r['today'][1:]) > (0, 0) for r in rows]),
           'oracle': score(key > 0)}
    for name, mk in [('logistic', lambda: make_pipeline(StandardScaler(), LogisticRegression(C=0.3, max_iter=2000))),
                     ('gbdt', lambda: HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=150,
                                                                     min_samples_leaf=8, l2_regularization=1.0))]:
        prob = np.zeros(len(rows))
        for m in sorted(set(maps)):
            te = maps == m; tr = ~te
            model = mk(); model.fit(X[tr], lab[tr], **({'logisticregression__sample_weight': w[tr]} if name == 'logistic' else {'sample_weight': w[tr]}))
            prob[te] = model.predict_proba(X[te])[:, 1]
        for thr in (0.5, 0.6, 0.7):
            res[f'{name}@{thr}'] = score(prob > thr)
    print(f"{'policy':16s} sumΔTC2  sumΔTC3  #alt  (of {len(rows)} states)")
    for k, (a, b, n) in res.items():
        print(f"{k:16s} {a:+7.1f} {b:+8.1f} {n:5d}")
