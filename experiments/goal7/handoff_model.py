"""Phase M (BR12_DIAGNOSIS.md section 23): learned handoff value from counterfactual candidate logs.

  .venv-ml/bin/python experiments/goal7/handoff_model.py features <mc-out-dir> <features.jsonl>
  .venv-ml/bin/python experiments/goal7/handoff_model.py evaluate <features.jsonl>
  .venv-ml/bin/python experiments/goal7/handoff_model.py rank <features.jsonl> [<extra-test.jsonl> ...]

Data: every H-MC log line is one candidate plan for one day-start state (same state for all candidates of a day),
with exact today score and next-day rollout outcomes (2 common seeds). Labels: rollout mean next-day types and
servings, centred within the state. Features describe the candidate's END state on the forecast roads of the next
day (rich, label-free, permutation-invariant over patrols and brands) plus the candidate's today deltas.
Evaluation: grouped K-fold by map (BR12) and train-on-BR12 / test-on-held-out-lab. Decision metric: regret of the
chosen candidate versus the rollout-best candidate, in lexicographic (types, servings) terms, compared with
'always candidate 0', 'max end fuel' and the rollout itself.
"""
from collections import Counter
import heapq
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments/goal7/pvp-workspace'))
from hexudon.models import Agent, Board, Kind  # noqa: E402
from hexudon.simulator import next_roads  # noqa: E402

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


def features(mc_dir, out_path):
    mc_dir = Path(mc_dir)
    out = open(out_path, 'w')
    n = 0
    for res_path in sorted(mc_dir.glob('*-mc-*.json')):
        if res_path.name.endswith('.partial.json'):
            continue
        tag = res_path.stem
        label, seed = tag.split('-mc-')
        case_path = (ROOT / 'artifacts/br12-20261116/inputs' / f'{label}.json') if label.startswith('br12_') else \
            (ROOT / 'artifacts/holdout-lab/cases' / f'{label}.json')
        case = json.loads(case_path.read_text())
        board = Board.from_json(case['config'])
        res = json.loads(res_path.read_text())
        log = [json.loads(x) for x in (mc_dir / f'{tag}.jsonl').read_text().splitlines() if x.strip()]
        days = len(board.day_steps)
        history = []
        for d in range(days):
            cands = [x for x in log if x['day'] == d]
            if d + 1 < days and cands:
                nsteps = board.day_steps[d + 1]
                for x in cands:
                    traffic = Counter({int(k): v for k, v in x['traffic'].items()})
                    opp = Counter({int(k): v for k, v in x['opp_est'].items()})
                    nroads = next_roads(board, [*history, traffic + opp])
                    agents = [Agent(**a) for a in x['end_agents']]
                    have = set(x['brands_before']) | set(x['today_brands'])
                    f = state_features(board, agents, nroads, nsteps, have, (days - d - 1) / days, (d + 1) / days)
                    nxt = x['rollouts']
                    out.write(json.dumps(dict(
                        group=label, seed=seed, day=d, k=x['k'], chosen=x['chosen'], holdout=not label.startswith('br12_'),
                        today=x['today'], next_types=sum(r[1] for r in nxt) / len(nxt),
                        next_parts=sum(r[2] for r in nxt) / len(nxt), next_match=sum(r[0] for r in nxt) / len(nxt),
                        end_fuel=sum(a.fuel for a in agents if a.kind == Kind.PATROL), x=f)) + '\n')
                    n += 1
            row = res['rows'][d]
            history.append(Counter({int(k): v for k, v in row['traffic'].items()}) +
                           Counter({int(k): v for k, v in case['rows'][d]['opponents'].items()}))
    out.close()
    print(n, 'candidate rows ->', out_path)


def key(today, nm, nt, np_):
    """lexicographic total (match types, day-types, servings) of today + rollout next day."""
    return (nm, today[1] + nt, today[2] + np_)


def evaluate(path):
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.linear_model import Ridge
    from sklearn.neural_network import MLPRegressor
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    rows = [json.loads(x) for x in open(path)]
    states = {}
    for r in rows:
        states.setdefault((r['group'], r['seed'], r['day']), []).append(r)
    states = {k: v for k, v in states.items() if len(v) > 1}
    diverse = [k for k, v in states.items() if len({key(r['today'], r['next_match'], r['next_types'], r['next_parts'])
                                                     for r in v}) > 1]
    print(f'states {len(states)}, with differing candidate outcomes {len(diverse)} '
          f'({len(diverse) / max(1, len(states)):.0%})')

    def target(v):  # centred within state; types dominate servings (scaled)
        t = np.array([r['today'][1] + r['next_types'] for r in v])
        p = np.array([r['today'][2] + r['next_parts'] for r in v])
        return (t - t.mean()) * 100 + (p - p.mean())

    def xmat(v):
        base = np.array(v[0]['x'])
        return np.array([np.concatenate([np.array(r['x']) - base, np.array(r['x']),
                                         [r['today'][1] - v[0]['today'][1], r['today'][2] - v[0]['today'][2]]])
                         for r in v])

    def regret(v, pick):
        best = max(key(r['today'], r['next_match'], r['next_types'], r['next_parts']) for r in v)
        got = key(v[pick]['today'], v[pick]['next_match'], v[pick]['next_types'], v[pick]['next_parts'])
        return best[1] - got[1], best[2] - got[2], int(got == best)

    def run(train_keys, test_keys, label):
        X = np.vstack([xmat(states[k]) for k in train_keys])
        y = np.concatenate([target(states[k]) for k in train_keys])
        models = {
            'gbdt': HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, max_leaf_nodes=15,
                                                  l2_regularization=1.0, random_state=0),
            'mlp': make_pipeline(StandardScaler(), MLPRegressor(hidden_layer_sizes=(64, 32), alpha=1e-3, max_iter=800,
                                                                random_state=0, early_stopping=True)),
            'ridge': make_pipeline(StandardScaler(), Ridge(alpha=10.0)),
        }
        out = {}
        for name, m in models.items():
            m.fit(X, y)
            tot = [0.0, 0.0, 0]
            for k in test_keys:
                v = states[k]
                pick = int(np.argmax(m.predict(xmat(v)) + 1e-6 * (np.arange(len(v)) == 0)))
                r = regret(v, pick)
                tot = [tot[0] + r[0], tot[1] + r[1], tot[2] + r[2]]
            out[name] = tot
        base = {'cand0': [0.0, 0.0, 0], 'max_end_fuel': [0.0, 0.0, 0]}
        for k in test_keys:
            v = states[k]
            for name, pick in (('cand0', 0), ('max_end_fuel', int(np.argmax([r['end_fuel'] for r in v])))):
                r = regret(v, pick)
                base[name] = [base[name][0] + r[0], base[name][1] + r[1], base[name][2] + r[2]]
        n = max(1, len(test_keys))
        print(f'--- {label}: {len(test_keys)} test states')
        for name, t in {**base, **out}.items():
            print(f'  {name:13} regret types/state {t[0] / n:.3f} servings/state {t[1] / n:.2f} '
                  f'picks rollout-best {t[2] / n:.0%}')
        return out, base

    br = [k for k in states if states[k][0]['holdout'] is False]
    ho = [k for k in states if states[k][0]['holdout'] is True]
    groups = sorted({k[0] for k in br})
    folds = [groups[i::4] for i in range(4)]
    for i, fold in enumerate(folds):
        run([k for k in br if k[0] not in fold], [k for k in br if k[0] in fold], f'BR12 group fold {i + 1} {fold}')
    if ho:
        run(br, ho, 'train BR12 -> test held-out lab')


def rank(path, *extra_test):
    """Pairwise ranking (BR12_DIAGNOSIS.md 23.11): learn P(candidate i beats j) from within-state pairs.

    Pairs: candidates of one state with different lexicographic outcome (types first, then servings); both
    orientations, label = i better. Features: x_i - x_j plus today deltas. Weight grows with the outcome gap.
    Models: logistic regression without intercept (antisymmetric linear score, C chosen on BR12 group folds only),
    HistGradientBoosting and MLP classifiers (choice by Borda count of P(i beats j)), and a rank-average ensemble.
    Ties in the decision go to candidate 0 (the incumbent). Test: BR12 group folds, BR12 -> held-out lab, and
    optional extra feature files (e.g. fresh-seed BR12 states) evaluated with the model trained on all of `path`.
    """
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.neural_network import MLPClassifier
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    def load(fp):
        st = {}
        for line in open(fp):
            r = json.loads(line)
            st.setdefault((r['group'], r['seed'], r['day']), []).append(r)
        return {k: sorted(v, key=lambda r: r['k']) for k, v in st.items() if len(v) > 1}

    def okey(r):
        return key(r['today'], r['next_match'], r['next_types'], r['next_parts'])

    def feat(r, r0):
        return np.concatenate([np.array(r['x']), [r['today'][1] - r0['today'][1], r['today'][2] - r0['today'][2]]])

    def pairs(keys, states):
        X, y, w = [], [], []
        for k in keys:
            v = states[k]
            F = [feat(r, v[0]) for r in v]
            K = [okey(r) for r in v]
            for i in range(len(v)):
                for j in range(len(v)):
                    if i == j or K[i] == K[j]:
                        continue
                    X.append(F[i] - F[j])
                    y.append(int(K[i] > K[j]))
                    w.append(1 + 2 * abs(K[i][1] - K[j][1]) + min(2.0, abs(K[i][2] - K[j][2]) / 5))
        return np.array(X), np.array(y), np.array(w)

    def scores(model, v):
        F = np.array([feat(r, v[0]) for r in v])
        n = len(v)
        if isinstance(model, tuple) and model[0] == 'point':
            return model[1].predict(F)
        if isinstance(model, tuple):  # ('linear', pipeline): antisymmetric linear score
            pipe = model[1]
            sc, lr = pipe[0], pipe[1]
            return (F / sc.scale_) @ lr.coef_[0]
        D = np.array([F[i] - F[j] for i in range(n) for j in range(n) if i != j])
        p = model.predict_proba(D)[:, 1]
        out, t = np.zeros(n), 0
        for i in range(n):
            for j in range(n):
                if i != j:
                    out[i] += p[t] - (1 - p[t])
                    t += 1
        return out

    def regret(v, pick):
        best = max(okey(r) for r in v)
        got = okey(v[pick])
        return best[1] - got[1], best[2] - got[2], int(got == best)

    def pick_of(s):
        s = np.asarray(s, dtype=float)
        return int(np.argmax(s + 1e-6 * (np.arange(len(s)) == 0)))

    def fit_all(train_keys, states, C):
        X, y, w = pairs(train_keys, states)
        lin = make_pipeline(StandardScaler(with_mean=False), LogisticRegression(C=C, fit_intercept=False,
                                                                                  max_iter=5000))
        lin.fit(X, y, logisticregression__sample_weight=w)
        gb = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=15,
                                            l2_regularization=1.0, random_state=0)
        gb.fit(X, y, sample_weight=w)
        mlps = [make_pipeline(StandardScaler(), MLPClassifier(hidden_layer_sizes=(64, 32), alpha=1e-3, max_iter=600,
                                                               early_stopping=True, random_state=s)).fit(X, y)
                for s in range(3)]
        # pointwise reference (section 23.8 style): regress the centred lexicographic value
        from sklearn.neural_network import MLPRegressor
        Xp, yp = [], []
        for k in train_keys:
            v = states[k]
            t = np.array([r['today'][1] + r['next_types'] for r in v])
            p_ = np.array([r['today'][2] + r['next_parts'] for r in v])
            Xp += [feat(r, v[0]) for r in v]
            yp += list((t - t.mean()) * 100 + (p_ - p_.mean()))
        reg = make_pipeline(StandardScaler(), MLPRegressor(hidden_layer_sizes=(64, 32), alpha=1e-3, max_iter=800,
                                                           random_state=0, early_stopping=True)).fit(Xp, yp)
        return {'logit': ('linear', lin), 'gbdt': gb, 'mlp': mlps, 'mlp_pointwise': ('point', reg)}

    def decide(models, v):
        out = {}
        for name, m in models.items():
            if name == 'mlp':
                out[name] = pick_of(sum(scores(x, v) for x in m))
            else:
                out[name] = pick_of(scores(m, v))
        ranks = []
        for name in ('logit', 'gbdt', 'mlp'):
            m = models[name]
            s = sum(scores(x, v) for x in m) if name == 'mlp' else scores(m, v)
            ranks.append(np.argsort(np.argsort(s)))
        out['ensemble'] = pick_of(sum(ranks))
        return out

    def test(models, keys, states, label):
        tot = {}
        for k in keys:
            v = states[k]
            picks = {'cand0': 0, 'max_end_fuel': int(np.argmax([r['end_fuel'] for r in v])), **decide(models, v)}
            for name, p in picks.items():
                r = regret(v, p)
                t = tot.setdefault(name, [0.0, 0.0, 0])
                t[0] += r[0]; t[1] += r[1]; t[2] += r[2]
        n = max(1, len(keys))
        print(f'--- {label}: {len(keys)} test states')
        for name, t in tot.items():
            print(f'  {name:13} regret types/state {t[0] / n:.3f} servings/state {t[1] / n:.2f} '
                  f'picks rollout-best {t[2] / n:.0%}')
        return {name: [t[0] / n, t[1] / n, t[2] / n] for name, t in tot.items()}

    states = load(path)
    br = [k for k in states if not states[k][0]['holdout']]
    ho = [k for k in states if states[k][0]['holdout']]
    groups = sorted({k[0] for k in br})
    folds = [groups[i::4] for i in range(4)]
    # choose C for the logistic model on BR12 group folds only (servings regret, types first)
    best_c, best = None, None
    for C in (0.01, 0.1, 1.0):
        agg = [0.0, 0.0]
        for fold in folds:
            tr = [k for k in br if k[0] not in fold]
            X, y, w = pairs(tr, states)
            lin = make_pipeline(StandardScaler(with_mean=False), LogisticRegression(C=C, fit_intercept=False,
                                                                                      max_iter=5000))
            lin.fit(X, y, logisticregression__sample_weight=w)
            for k in br:
                if k[0] in fold:
                    r = regret(states[k], pick_of(scores(('linear', lin), states[k])))
                    agg[0] += r[0]; agg[1] += r[1]
        print(f'C={C}: BR12 fold regret types {agg[0]:.2f} servings {agg[1]:.1f}')
        if best is None or (agg[0], agg[1]) < best:
            best_c, best = C, (agg[0], agg[1])
    print('chosen C', best_c)
    for i, fold in enumerate(folds):
        tr, te = [k for k in br if k[0] not in fold], [k for k in br if k[0] in fold]
        test(fit_all(tr, states, best_c), te, states, f'BR12 group fold {i + 1} {fold}')
    models = fit_all(br, states, best_c)
    if ho:
        test(models, ho, states, 'train BR12 -> test held-out lab')
    for fp in extra_test:
        ex = load(fp)
        test(models, list(ex), ex, f'train BR12 -> test {Path(fp).name}')


if __name__ == '__main__':
    {'features': lambda: features(sys.argv[2], sys.argv[3]), 'evaluate': lambda: evaluate(sys.argv[2]),
     'rank': lambda: rank(*sys.argv[2:])}[sys.argv[1]]()
