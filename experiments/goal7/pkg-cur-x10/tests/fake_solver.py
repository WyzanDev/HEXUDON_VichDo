"""Fake inner solver for test_live_guard.py (never a real solve). FAKE_SPEC = json {name: {"delay": s, "kids": n, "moved": bool}}.
Names: K0, KA, KB, S<n> (argv --seed), roll (HEXUDON_WB_SCALE set). A "kid" is a setsid'd `sleep 600` (stands in for a planner
worker / native helper); FAKE_TAG in the environment marks every process of one test run."""
import json
import os
import subprocess
import sys
import time

payload = json.loads(sys.stdin.read())
argv = sys.argv[1:]
key = os.environ.get('HEXUDON_P2_KEY', '0')
if os.environ.get('HEXUDON_WB_SCALE'):
    name = 'roll'
elif key in ('A', 'B'):
    name = 'K' + key
elif '--seed' in argv and int(argv[argv.index('--seed') + 1]) != 20261108:
    name = 'S%d' % (int(argv[argv.index('--seed') + 1]) - 20261108)
else:
    name = 'K0'
spec = json.loads(os.environ.get('FAKE_SPEC', '{}')).get(name, {})
obs = payload['responses']['day'].get('data', payload['responses']['day'])


def _worker_hook(setsid):
    # what pvp_solver's HEXUDON_P3T_PDEATH hook does for a planner worker (PR_SET_PDEATHSIG = SIGKILL), then the worker's own setsid
    def hook():
        if os.environ.get('HEXUDON_P3T_PDEATH') == '1':
            import ctypes
            ctypes.CDLL(None).prctl(1, 9, 0, 0, 0)
        if setsid:
            os.setsid()
    return hook


for i in range(int(spec.get('kids', 0))):
    subprocess.Popen(['sleep', '600'], preexec_fn=_worker_hook(i % 2 == 0), stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(float(spec.get('delay', 0)))
cfg = payload['responses']['config'].get('data', payload['responses']['config'])
steps = int(cfg['daySteps'][obs['day']])
n = len(obs['agents'])
actions = [[-steps] for _ in range(n)]
if spec.get('moved'):
    actions[0] = [-(steps - 1)]
print(json.dumps(dict(actions=actions, solver_state=dict(tag=name, saw_state=payload.get('solver_state') is not None),
                      solver='fake', diagnostics=dict(seconds=0.0, name=name)), separators=(',', ':')))
