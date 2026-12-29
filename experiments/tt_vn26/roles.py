"""Select once with the packaged arbiter, before either arm sees any traffic."""
import hashlib
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'chung_ket/toi/trongtai-20261209/hexudon-tt'
OLD = BASE / 'trongtai/arbiter.py'
RUN = ROOT / 'artifacts/tt-vn26-20261214'
MAPS = ROOT / 'chung_ket/maps/vn-2026'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def environment(state):
    env = {k: v for k, v in os.environ.items() if not k.startswith(('TT_', 'M2_', 'HEXA_', 'PYTHON'))}
    return dict(env, TT_STATE=str(state.resolve()), TT_SEQ='1', TT_WORKER='', TT_MODE='duo',
                TT_FINAL_ONLY='1', TT_THREADS='1', TT_TYPES='alns', PYTHONDONTWRITEBYTECODE='1',
                PYTHONHASHSEED='0', OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1')


def select(path):
    state = RUN / 'roles' / path.stem
    state.mkdir(parents=True, exist_ok=False)
    config = json.loads(path.read_bytes())
    meta = dict(map_sha256=sha(path), source={str(p.relative_to(BASE)): sha(p) for p in
               (OLD, OLD.with_name('tt_core.py'), BASE/'solution/bin/hexudon_m2', BASE/'solution/bin/m2_solve')})
    payload = dict(game_id=path.stem, phase='select', selection_seconds=15,
                   responses={'config': {'status': 200, 'data': config}})
    res = subprocess.run([sys.executable, '-B', str(OLD)], input=json.dumps(payload), text=True,
                         capture_output=True, env=environment(state), timeout=25)
    (state/'stdout.jsonl').write_text(res.stdout)
    (state/'stderr.log').write_text(res.stderr)
    res.check_returncode()
    info = json.loads((state/'arbiter.jsonl').read_text())
    types = json.loads(res.stdout.splitlines()[-1])['types']
    if info['err'] or len(types) != len(config['agents']) or set(types) - {0, 1} or types != info['types']:
        raise ValueError((path, info))
    (state/'selection.json').write_text(json.dumps(dict(**meta, **info), indent=2))
    print(path.stem, types, info['elapsed'], flush=True)


if __name__ == '__main__':
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(select, sorted(MAPS.glob('*.json'), reverse=True)))
