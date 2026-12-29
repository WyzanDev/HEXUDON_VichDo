"""Export ML-A logistic models (frozen C=0.3) to JSON for pure-Python play: 'all' + one leave-one-map-out per map."""
import json, sys
from pathlib import Path
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
ROOT = Path(__file__).resolve().parents[2]
rows = json.loads((ROOT / 'artifacts/live-maquy-20261117/ml/ml_a_rows.json').read_text())
X = np.array([r['x'] for r in rows], float); Y = np.array([r['y'] for r in rows], float); maps = np.array([r['map'] for r in rows])
key = Y[:, 1] * 1000 + Y[:, 2]; lab = (key > 0).astype(int); w = np.abs(Y[:, 1]) * 5 + np.minimum(np.abs(Y[:, 2]), 10) / 10 + 0.1
def fit(mask):
    sc = StandardScaler().fit(X[mask]); lr = LogisticRegression(C=0.3, max_iter=2000).fit(sc.transform(X[mask]), lab[mask], sample_weight=w[mask])
    scale = np.where(sc.scale_ == 0, 1, sc.scale_)
    return {'mean': sc.mean_.tolist(), 'scale': scale.tolist(), 'coef': lr.coef_[0].tolist(), 'intercept': float(lr.intercept_[0])}
out = {'threshold': 0.6, 'dims': X.shape[1], 'models': {'all': fit(np.ones(len(rows), bool))}}
for m in sorted(set(maps)): out['models'][m] = fit(maps != m)
Path(sys.argv[1]).write_text(json.dumps(out)); print('exported', len(out['models']), 'models, dims', X.shape[1], sorted(set(maps))[:3])
