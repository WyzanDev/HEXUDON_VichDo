"""x10: live guard with the REAL solver and the zygote path (HEXUDON_ZYGOTE default 1). One captured day (x06 day 5) is replayed
the way the client starts it (own session, --time 999, deadline_epoch in the payload, live env = no fixed-work). Checks:
  1. guard fires at ~deadline - margin, a K0 line is out before it, the last line carries diagnostics.p3h.guard
  2. no process of the run survives (tagged through the environment: wrapper, zygote, forked tasks, planner workers, helpers)
  3. the memo directory is gone
  4. client-style SIGTERM to the group + SIGKILL 50 ms later leaves nothing behind either
  5. the zygote really ran (a p3_zygote process existed while the day was running)
Run: nice python3 -B tests/test_guard_zygote.py -v   (about 40 s, uses 4 cores)"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent
CAP = Path('/home/ubuntu/Documents/PROCON/artifacts/live-maquy-20261119/runs/goal-20261126/iter5/x5cpu/wholeday/logs/B-x06/cap')
DAY = 5


def tagged(tag):
    out, needle = [], ('V6TAG=' + tag).encode()
    for n in os.listdir('/proc'):
        if n.isdigit():
            try:
                if needle in Path(f'/proc/{n}/environ').read_bytes().split(b'\0'):
                    cmd = Path(f'/proc/{n}/cmdline').read_bytes().replace(b'\0', b' ').decode(errors='replace')
                    st = Path(f'/proc/{n}/stat').read_text().rsplit(')', 1)[1].split()[0]
                    if st != 'Z':
                        out.append((int(n), cmd[:400]))
            except OSError:
                pass
    return out


class Day:
    def __init__(self, budget, cap=CAP, day=DAY, env_extra=None, pkg=PKG):
        self.tag = uuid.uuid4().hex
        self.memo_root = tempfile.mkdtemp(prefix='v6memo-')
        payload = json.loads((cap / f'day{day}.json').read_text())
        data = payload['responses']['day'].get('data', payload['responses']['day'])
        self.t0 = time.time()
        data['deadline_epoch'] = self.t0 + budget
        args = json.loads((cap / f'day{day}.argv').read_text())
        env = dict(os.environ, HEXUDON_WORK_BUDGET='1', PYTHONHASHSEED='0', HEXUDON_P3='2', HEXUDON_RES='1',
                   HEXUDON_P3_CANDS='K0,KA,S1,S2,ECO2', HEXUDON_P3H_PAR='4', V6TAG=self.tag, HEXUDON_MEMO_ROOT=self.memo_root)
        for k in ('HEXUDON_FIXED_WORK', 'HEXUDON_GUARD', 'HEXUDON_EARLY', 'HEXUDON_ZYGOTE'):
            env.pop(k, None)
        env.update(env_extra or {})
        self.p = subprocess.Popen([str(pkg / 'bin' / 'c8_cluster_auto'), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, env=env, start_new_session=True)
        self.lines, self.err, self.zy_seen = [], [], False
        for fn in (self._out, self._err):
            threading.Thread(target=fn, daemon=True).start()
        self.p.stdin.write(json.dumps(payload))
        self.p.stdin.close()

    def _out(self):
        for raw in self.p.stdout:
            self.lines.append((time.time() - self.t0, raw))

    def _err(self):
        for raw in self.p.stderr:
            self.err.append(raw)

    def watch_zygote(self, seconds):
        end = time.time() + seconds
        while time.time() < end and self.p.poll() is None:
            if any('p3_zygote' in c for _, c in tagged(self.tag)):
                self.zy_seen = True
                return
            time.sleep(0.1)

    def cleanup(self):
        for pid, _ in tagged(self.tag):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


class ZygoteGuard(unittest.TestCase):
    def test_fire_no_orphans(self):
        run = Day(budget=12.0)
        try:
            run.watch_zygote(6)
            rc = run.p.wait(40)
            time.sleep(0.5)
            self.assertEqual(rc, 0)
            self.assertTrue(run.zy_seen, 'zygote did not run (spawn path used)')
            self.assertGreaterEqual(len(run.lines), 2, run.lines[:1])
            last = json.loads(run.lines[-1][1])
            self.assertTrue(last['diagnostics']['p3h']['guard']['fired'])
            self.assertAlmostEqual(run.lines[-1][0], 12.0 - 0.25, delta=0.4)
            self.assertLess(run.lines[0][0], run.lines[-1][0] - 0.5)
            self.assertTrue(any('HEXUDON_GUARD' in l and '"fired": true' in l for l in run.err), run.err[-3:])
            self.assertEqual(tagged(run.tag), [])
            self.assertEqual([n for n in os.listdir(run.memo_root) if n.startswith('hexudon-memo-')], [])
        finally:
            run.cleanup()

    def test_client_kill_no_orphans(self):
        run = Day(budget=60.0)
        try:
            end = time.time() + 30
            while time.time() < end and not run.lines:
                time.sleep(0.05)
            self.assertTrue(run.lines)
            time.sleep(1.0)
            self.assertGreater(len(tagged(run.tag)), 3)
            os.killpg(run.p.pid, signal.SIGTERM)
            time.sleep(0.05)
            try:
                os.killpg(run.p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            run.p.wait(10)
            time.sleep(0.6)
            self.assertEqual(tagged(run.tag), [])
            self.assertEqual([n for n in os.listdir(run.memo_root) if n.startswith('hexudon-memo-')], [])
        finally:
            run.cleanup()


if __name__ == '__main__':
    unittest.main(verbosity=2)
