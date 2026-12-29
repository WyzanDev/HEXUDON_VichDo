"""x8 S3 check: environment-derived module constants and the C++ latches of a zygote-forked task equal those of a fresh
interpreter, per candidate environment class. usage: python zygote_fp.py   (prints OK/DIFF per class)"""
import os, subprocess, sys, json
rt = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'runtime')
rt = os.path.abspath(rt); sys.path.insert(0, rt)
from p3_zygote import Zygote
base = dict(os.environ, PYTHONHASHSEED='0', HEXUDON_P3_INNER='1', HEXUDON_ZYGOTE_VERIFY='1', HEXUDON_WORK_BUDGET='1',
            HEXUDON_FIXED_WORK='1', HEXUDON_P3='2', HEXUDON_RES='1')
for k in ('HEXUDON_P2_KEY', 'HEXUDON_ECO_SLACK', 'HEXUDON_RES_REALL'):
    base.pop(k, None)
z = Zygote(rt, base)
assert z.usable(), 'zygote not ready'
classes = {'K0': {'HEXUDON_P2_KEY': '0'}, 'KA': {'HEXUDON_P2_KEY': 'A'}, 'KB': {'HEXUDON_P2_KEY': 'B'},
           'ECO2': {'HEXUDON_P2_KEY': '0', 'HEXUDON_ECO_SLACK': '2'}, 'RES': {'HEXUDON_P2_KEY': '0', 'HEXUDON_RES_REALL': '1234'}, 'ROLL': {'HEXUDON_WB_SCALE': '0.25', 'HEXUDON_P2_KEY': '0'}}
bad = 0
for name, extra in classes.items():
    env = dict(base, **extra)
    fresh = subprocess.run([sys.executable, os.path.join(rt, 'pvp_solver.py'), '--prepare-only'], env=env, capture_output=True, text=True)
    got = z.run(os.path.join(rt, 'pvp_solver.py'), ['--prepare-only'], '', env)
    f1 = [l for l in fresh.stderr.splitlines() if l.startswith('ZYGOTE_FP')]
    f2 = [l for l in got[2].decode().splitlines() if l.startswith('ZYGOTE_FP')] if got else None
    same = bool(f1) and f1 == f2 and fresh.stdout == got[1].decode() and got[0] == fresh.returncode
    bad += not same
    print(name, 'OK' if same else 'DIFF', f1, f2)
z.close()
sys.exit(1 if bad else 0)
