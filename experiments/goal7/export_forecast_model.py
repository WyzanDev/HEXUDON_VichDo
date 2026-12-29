"""Export the ML-B road forecast as a pure-Python logistic model (no sklearn at play time).
Trained on all 22 replays (play-time features of forecast_feats.day_rows). Grouped-CV accuracy of this model family:
0.904 (H3S rule 0.857). Usage: .venv-ml/bin/python experiments/goal7/export_forecast_model.py <out.json>"""
import json, sys
from pathlib import Path
import numpy as np
from sklearn.linear_model import LogisticRegression
sys.path.insert(0, str(Path(__file__).resolve().parent))
from forecast_ml import build
X, y, g, fam, h3s, rep, names = build()
mu, sd = X.mean(0), X.std(0) + 1e-9
lr = LogisticRegression(max_iter=3000, C=1.0).fit((X - mu) / sd, y)
pred = lr.predict((X - mu) / sd)
out = {'model': 'multinomial logistic, classes 0/1/2', 'mu': mu.tolist(), 'sd': sd.tolist(),
       'coef': lr.coef_.tolist(), 'intercept': lr.intercept_.tolist(), 'classes': lr.classes_.tolist(),
       'train_rows': int(len(y)), 'train_acc': float(np.mean(pred == y))}
Path(sys.argv[1]).write_text(json.dumps(out))
print('train acc', out['train_acc'], 'rows', len(y))
