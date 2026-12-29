"""Run geo_feats (C++) on case JSONs; print JSON lines {map, car, feats}."""
import json, subprocess, sys
from pathlib import Path
EXE = Path(__file__).with_name('geo_feats')
def feats(path):
    c = json.load(open(path))['config']; m = c['map']
    cells = [x for row in m['cells'] for x in row]
    buf = [f"{m['width']} {m['height']}", ' '.join(map(str, cells)), str(len(c['spots']))]
    buf += [f"{s['pos']} {s['brand']} {s['stocks']}" for s in c['spots']]
    buf += [str(len(c['agents'])), ' '.join(map(str, c['agents'])), str(c['fuelLimits']), str(len(c['daySteps'])), ' '.join(map(str, c['daySteps']))]
    out = subprocess.run([str(EXE)], input='\n'.join(buf), text=True, capture_output=True, check=True).stdout
    rows = []
    for line in out.strip().splitlines():
        car, *kv = line.split()
        rows.append({'map': Path(path).stem, 'car': int(car), **{k: float(v) for k, v in (x.split('=') for x in kv)}})
    return rows
if __name__ == '__main__':
    for p in sys.argv[1:]:
        for r in feats(p):
            print(json.dumps(r))
