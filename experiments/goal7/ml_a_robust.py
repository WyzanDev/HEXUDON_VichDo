"""ML-A robustness (19/11): cross-seed labels, per-map gains, bootstrap over maps, shuffled-label control."""
import json, sys
from pathlib import Path
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
ROOT = Path(__file__).resolve().parents[2]
rows = json.loads((ROOT / 'artifacts/live-maquy-20261117/ml/ml_a_rows.json').read_text())
X = np.array([r['x'] for r in rows], float); maps = np.array([r['map'] for r in rows])
S = np.array([r['seeds'] for r in rows], float)  # n x 2 x 3
def lab_w(Y):
    key = Y[:, 1] * 1000 + Y[:, 2]; return (key > 0).astype(int), np.abs(Y[:, 1]) * 5 + np.minimum(np.abs(Y[:, 2]), 10) / 10 + 0.1
def lomo(Ytrain, thr=0.6, shuffle=False, rng=None):
    lab, w = lab_w(Ytrain); prob = np.zeros(len(rows))
    if shuffle: perm = rng.permutation(len(rows)); lab, w = lab[perm], w[perm]
    for m in sorted(set(maps)):
        te = maps == m; tr = ~te
        mdl = make_pipeline(StandardScaler(), LogisticRegression(C=0.3, max_iter=2000))
        mdl.fit(X[tr], lab[tr], logisticregression__sample_weight=w[tr]); prob[te] = mdl.predict_proba(X[te])[:, 1]
    return prob > thr
mean = S.mean(1)
for a, b in ((0, 1), (1, 0)):
    c = lomo(S[:, a]); print(f'train seed{a+1} -> eval seed{b+1}: ΔTC2 {S[c, b, 1].sum():+.1f} ΔTC3 {S[c, b, 2].sum():+.1f} | oracle on seed{b+1} ΔTC2 {np.maximum(0, S[:, b, 1]).sum():+.1f} #alt {c.sum()}')
c = lomo(mean)
print('per map (ΔTC2, ΔTC3, chosen/states):')
for m in sorted(set(maps)):
    k = maps == m; print(f'  {m[:28]:28s} {mean[c & k, 1].sum():+5.1f} {mean[c & k, 2].sum():+6.1f} {int((c&k).sum())}/{int(k.sum())}')
rng = np.random.default_rng(0); ms = sorted(set(maps)); boots = []
for _ in range(2000):
    pick = rng.choice(ms, len(ms)); boots.append(sum(mean[c & (maps == m), 1].sum() for m in pick))
print(f'bootstrap over maps ΔTC2: mean {np.mean(boots):+.1f}, 5% {np.percentile(boots, 5):+.1f}, 95% {np.percentile(boots, 95):+.1f}')
sh = [mean[lomo(mean, shuffle=True, rng=rng), 1].sum() for _ in range(20)]
print(f'shuffled-label control ΔTC2: mean {np.mean(sh):+.1f}, max {np.max(sh):+.1f}')
neg = mean[c, 1] < 0; print('states where the choice loses TC2:', int(neg.sum()), 'sum', mean[c & (mean[:, 1] < 0), 1].sum() if False else mean[c, 1][neg].sum())
