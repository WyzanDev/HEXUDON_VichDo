"""Feasibility probe (section 22): can a cheap learned handoff-state value rank next-day outcomes?

Usage: python experiments/goal7/handoff_value_probe.py
Pairs: two arms of the same map, seed and day d >= 1 whose (types, servings) on day d differ. The day-start state
of each arm is summarised by cheap features; a pairwise logistic model on feature differences predicts which arm
does better on day d. Evaluation: leave-one-map-out on BR12 (12 maps x 12 seeds) and train-on-BR12 /
test-on-held-out-lab (13 unseen maps x 2 seeds). Baseline: total patrol fuel only.
"""
import glob
import heapq
import itertools
import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments/goal7/pvp-workspace'))
from hexudon.models import Agent, Board, Kind  # noqa: E402

A = ROOT / 'artifacts/br12-20261116'
INF = 1 << 30
FEATURES = ['fuel_total', 'fuel_min', 'low_count', 'out_of_reach', 'fuel_per_step', 'tank_dist',
            'brands_no_refuel', 'brands_time_only']


def dijkstra(board, roads, src):
    dist = {src: (0, 0)}
    q = [(0, 0, src)]
    while q:
        t, f, u = heapq.heappop(q)
        if (t, f) != dist[u]:
            continue
        ct, cf = board.costs(u, roads)
        for _, v in board.neighbors(u):
            cand = (t + ct, f + cf)
            if cand < dist.get(v, (INF, INF)):
                dist[v] = cand
                heapq.heappush(q, (*cand, v))
    return dist


def features(board, row):
    roads = {int(k): v for k, v in row['roads'].items()}
    agents = [Agent(**a) for a in row['start_agents']]
    pat = [a for a in agents if a.kind == Kind.PATROL]
    tanks = [a for a in agents if a.kind == Kind.REFUEL]
    L, steps = board.fuel_limit, board.day_steps[row['day']]
    stalls = [(p, s.brand) for p, s in board.spots.items() if s.stocks > 0]
    nb = len({b for _, b in stalls}) or 1
    tdist = dijkstra(board, roads, tanks[0].pos) if tanks else {}
    nr, to, out, low, td = set(), set(), 0, 0, []
    for a in pat:
        d = dijkstra(board, roads, a.pos)
        for p, b in stalls:
            if p in d and d[p][0] <= steps:
                to.add(b)
                if d[p][1] <= a.fuel:
                    nr.add(b)
        if tanks:
            back = tdist.get(a.pos, (INF, INF))  # tanker comes to the patrol: time only
            td.append(min(1.0, back[0] / max(1, steps)))
            out += d.get(tanks[0].pos, (INF, INF))[1] > a.fuel
        low += a.fuel < 0.25 * L
    n = max(1, len(pat))
    return [sum(a.fuel for a in pat) / (n * L), min(a.fuel for a in pat) / L, low / n, out / n,
            min(2.0, sum(a.fuel for a in pat) / (n * max(1, steps))), sum(td) / max(1, len(td)),
            len(nr) / nb, len(to) / nb]


def outcome(row):
    return (len(row['brands']), row['portions'])


def collect(results, cases, group_of):
    """results: {(map, seed, arm): path}; returns pairs (group, phi_a, phi_b, y=1 if a better)."""
    feats, pairs = {}, []
    keys = {}
    for (m, seed, arm), path in results.items():
        keys.setdefault((m, seed), {})[arm] = path
    for (m, seed), arms in keys.items():
        board = Board.from_json(json.loads(Path(cases[m]).read_text())['config'])
        data = {arm: json.loads(Path(p).read_text())['rows'] for arm, p in arms.items()}
        for a, b in itertools.combinations(sorted(data), 2):
            for d in range(1, min(len(data[a]), len(data[b]))):
                oa, ob = outcome(data[a][d]), outcome(data[b][d])
                if oa == ob:
                    continue
                for arm in (a, b):
                    if (m, seed, arm, d) not in feats:
                        feats[m, seed, arm, d] = features(board, data[arm][d])
                pairs.append((group_of(m), feats[m, seed, a, d], feats[m, seed, b, d], 1 if oa > ob else 0))
    return pairs


def fit(pairs, l2=0.1, epochs=300, lr=0.5):
    k = len(FEATURES)
    mu = [sum(p[1][i] - p[2][i] for p in pairs) / len(pairs) for i in range(k)]
    sd = [math.sqrt(sum((p[1][i] - p[2][i] - mu[i]) ** 2 for p in pairs) / len(pairs)) or 1 for i in range(k)]
    w = [0.0] * k
    xs = [[(p[1][i] - p[2][i]) / sd[i] for i in range(k)] for p in pairs]
    ys = [p[3] for p in pairs]
    for _ in range(epochs):
        g = [l2 * wi for wi in w]
        for x, y in zip(xs, ys):
            z = sum(wi * xi for wi, xi in zip(w, x))
            pr = 1 / (1 + math.exp(-max(-30, min(30, z))))
            for i in range(k):
                g[i] += (pr - y) * x[i] / len(xs)
        w = [wi - lr * gi for wi, gi in zip(w, g)]
    return w, sd


def accuracy(model, pairs):
    w, sd = model
    ok = 0
    for _, fa, fb, y in pairs:
        z = sum(w[i] * (fa[i] - fb[i]) / sd[i] for i in range(len(w)))
        ok += (z > 0) == (y == 1)
    return ok / max(1, len(pairs))


def fuel_baseline(pairs):
    hits = [((fa[0] > fb[0]) == (y == 1)) for _, fa, fb, y in pairs if fa[0] != fb[0]]
    return sum(hits) / max(1, len(hits)), len(hits)


def br12_results():
    res = {}
    for f in glob.glob(str(A / 'screen/br12_*.json')) + glob.glob(str(A / 'colab-round-local*/br12_*.json')):
        stem = Path(f).stem
        label, rest = stem.split('-', 1)
        arm, _, seed = rest.partition('-')
        if arm not in ('base', 'st1', 'ler', 'reach1', 'reach1st', 'reach05', 'reach05st') or 'chk' in seed:
            continue
        if not json.loads(Path(f).read_text()).get('complete_match', True):
            continue
        res[label, seed or '20261108', arm] = f
    return res, {m: str(A / 'inputs' / f'{m}.json') for m, _, _ in res}


def holdout_results():
    L = ROOT / 'artifacts/holdout-lab'
    res = {}
    for f in glob.glob(str(L / 'runs/ho_*-*-2026120?.json')):
        stem = Path(f).stem
        label, rest = stem.split('-', 1)
        arm, _, seed = rest.partition('-')
        if arm in ('base', 'st1', 'ler') and 'rerun' not in seed:
            res[label, seed, arm] = f
    return res, {m: str(L / 'cases' / f'{m}.json') for m, _, _ in res}


def main():
    res, cases = br12_results()
    pairs = collect(res, cases, lambda m: m)
    groups = sorted({p[0] for p in pairs})
    print(f'BR12 pairs {len(pairs)} over {len(groups)} maps')
    tot, n = 0, 0
    for g in groups:
        train = [p for p in pairs if p[0] != g]
        test = [p for p in pairs if p[0] == g]
        acc = accuracy(fit(train), test)
        tot += acc * len(test)
        n += len(test)
        print(f'  LOMO {g[5:30]:26} n {len(test):4} acc {acc:.1%}')
    fb, fn = fuel_baseline(pairs)
    print(f'LOMO pooled accuracy {tot / n:.1%}; fuel-only baseline {fb:.1%} (n {fn})')
    model = fit(pairs)
    print('weights (std units):', {k: round(v, 2) for k, v in zip(FEATURES, model[0])})
    hres, hcases = holdout_results()
    hp = collect(hres, hcases, lambda m: m)
    hb, hn = fuel_baseline(hp)
    print(f'held-out lab pairs {len(hp)}: model trained on BR12 acc {accuracy(model, hp):.1%}; '
          f'fuel-only {hb:.1%} (n {hn})')
    json.dump(dict(features=FEATURES, weights=model[0], scale=model[1]),
              open(ROOT / 'artifacts/holdout-lab/handoff_value_model.json', 'w'), indent=1)


if __name__ == '__main__':
    random.seed(0)
    main()
