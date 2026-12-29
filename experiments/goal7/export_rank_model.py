"""Export the pairwise logistic handoff ranker (BR12_DIAGNOSIS.md 23.11-23.12) as JSON weights.

  .venv-ml/bin/python experiments/goal7/export_rank_model.py <features.jsonl> <out.json>
Trains on BR12 states only (holdout rows excluded), C=0.01 (chosen on BR12 group folds in 23.11).
score(candidate) = sum(w_i * f_i), f = x (82 state features) + [today types - cand0, today servings - cand0].
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main(path, out):
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    from handoff_model import key
    st = {}
    for line in open(path):
        r = json.loads(line)
        if not r['holdout']:
            st.setdefault((r['group'], r['seed'], r['day']), []).append(r)
    X, y, w = [], [], []
    for v in st.values():
        v.sort(key=lambda r: r['k'])
        F = [np.array(r['x'] + [r['today'][1] - v[0]['today'][1], r['today'][2] - v[0]['today'][2]]) for r in v]
        K = [key(r['today'], r['next_match'], r['next_types'], r['next_parts']) for r in v]
        for i in range(len(v)):
            for j in range(len(v)):
                if i != j and K[i] != K[j]:
                    X.append(F[i] - F[j]); y.append(int(K[i] > K[j]))
                    w.append(1 + 2 * abs(K[i][1] - K[j][1]) + min(2.0, abs(K[i][2] - K[j][2]) / 5))
    X, y, w = np.array(X), np.array(y), np.array(w)
    sc = StandardScaler(with_mean=False).fit(X)
    lr = LogisticRegression(C=0.01, fit_intercept=False, max_iter=5000).fit(X / sc.scale_, y, sample_weight=w)
    weights = (lr.coef_[0] / sc.scale_).tolist()
    Path(out).write_text(json.dumps({'kind': 'pairwise_logistic', 'C': 0.01, 'pairs': len(y), 'states': len(st),
                                     'source': str(path), 'weights': weights}))
    print(len(weights), 'weights,', len(y), 'pairs ->', out)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
