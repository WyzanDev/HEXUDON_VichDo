"""Step-0 demo: the 4 clean H-TF switches (same day-start state as H3S) scored by cf_eval (horizon 2, seeds 1-3)."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cf_eval import evaluate, ROOT
H = ROOT / 'artifacts/live-maquy-20261117/hf'
cases = [('artifacts/br12-20261116/inputs/br12_m10_nightmare_mixed_apocalypse_s1@001100', 'br12_m10_nightmare_mixed_apocalypse_s1_001100', 'tf5-br12-s20261111-dump', 0),
         ('artifacts/br12-20261116/inputs/br12_m1_q1', 'br12_m1_q1', 'tf5-br12-s20261111-dump', 5),
         ('maquy_x04_rare_brand_far', 'maquy_x04_rare_brand_far', 'tf5-maquy-s20261111-dump', 3),
         ('maquy_x06_mountain_heavy', 'maquy_x06_mountain_heavy', 'tf5-maquy-s20261111-dump', 1)]
out = []
for label, name, tfdir, day in cases:
    base = H / 'probe-dump' / f'{name}.json'
    alt = json.loads((H / tfdir / f'{name}.json').read_text())['days'][day]
    assert alt['start'] == json.loads(base.read_text())['days'][day]['start']
    r = evaluate(label, base, day, alt['actions'], horizon=2, seeds=(1, 2, 3))
    out.append(r)
    print(name[:24], 'day', day, 'mean diff (match, types, servings)', [round(x, 2) for x in r['mean_diff']],
          'per seed', [p['diff'] for p in r['per_seed']], flush=True)
(ROOT / 'artifacts/live-maquy-20261117/weakness/cf-demo-tf.json').write_text(json.dumps(out))
