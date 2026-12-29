"""B2 live safety layer tests (fake inner solver; no real solve, no match). Run: nice python3 -B tests/test_live_guard.py
Each test < 2 min. Uses a private HEXUDON_MEMO_ROOT, so it never touches /dev/shm/hexudon-memo-* of other runs.
ORIG_RUNTIME (env) = a read-only COPY of pkg-cur-x5/runtime for the byte-identity comparison (the original is never imported)."""
import json
import os
import shutil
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
RUNTIME = HERE.parent / 'runtime'
ORIG_RUNTIME = Path(os.environ.get('ORIG_RUNTIME', '')) if os.environ.get('ORIG_RUNTIME') else None
FAKE = HERE / 'fake_solver.py'
DRIVER = HERE / 'drive_wrapper.py'
CASE = Path('/home/ubuntu/Documents/PROCON/artifacts/live-maquy-20261117/inputs/maquy_x01_shortday_chain.json')
sys.path.insert(0, str(RUNTIME))
sys.dont_write_bytecode = True


def build_payload(**day_extra):
    from hexudon.models import Board
    case = json.loads(CASE.read_text())
    board = Board.from_json(case['config'])
    agents = board.initial_agents(case['roles'])
    obs = {'day': 0, 'agents': [{'kind': int(a.kind), 'pos': a.pos, 'fuel': a.fuel} for a in agents], 'road_condition': {}}
    obs.update(day_extra)
    return {'game_id': 'g', 'responses': {'config': {'status': 200, 'data': case['config']},
                                          'day': {'status': 200, 'data': obs}}, 'x_history': [], 'solver_state': None}


class Run:
    """The wrapper as the client starts it: own session, stdin payload, stdout read line by line with arrival times."""

    def __init__(self, payload, time_arg='999', env=None, runtime=RUNTIME, tag=None):
        self.tag = tag or uuid.uuid4().hex
        self.memo_root = tempfile.mkdtemp(prefix='b2memo-')
        # x10: the fake solver is the inner entry file; the zygote would run the real pvp_solver instead, so these tests use the spawn path
        # (the zygote path is covered by tests/test_guard_zygote.py)
        e = dict(os.environ, HEXUDON_P3='2', FAKE_TAG=self.tag, HEXUDON_MEMO_ROOT=self.memo_root, PYTHONDONTWRITEBYTECODE='1', HEXUDON_ZYGOTE='0')
        for k in ('HEXUDON_FIXED_WORK', 'HEXUDON_WORK_BUDGET', 'HEXUDON_EARLY', 'HEXUDON_GUARD'):
            e.pop(k, None)
        e.update(env or {})
        self.t0 = time.monotonic()
        self.p = subprocess.Popen(['nice', sys.executable, '-B', str(DRIVER), str(runtime), str(FAKE), '--time', time_arg],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                  env=e, start_new_session=True)
        self.lines, self.err = [], []
        self.th = [threading.Thread(target=self._out, daemon=True), threading.Thread(target=self._err, daemon=True)]
        for t in self.th:
            t.start()
        self.p.stdin.write(json.dumps(payload))
        self.p.stdin.close()

    def _out(self):
        for raw in self.p.stdout:
            self.lines.append((time.monotonic() - self.t0, raw))

    def _err(self):
        for raw in self.p.stderr:
            self.err.append(raw)

    def wait(self, timeout=60):
        rc = self.p.wait(timeout)
        for t in self.th:
            t.join(2)
        self.p.stdout.close()
        self.p.stderr.close()
        return rc

    def tagged(self):
        """pids of every process (any group/session) whose environment carries this run's tag."""
        out = []
        needle = ('FAKE_TAG=' + self.tag).encode()
        for n in os.listdir('/proc'):
            if n.isdigit():
                try:
                    if needle in Path(f'/proc/{n}/environ').read_bytes().split(b'\0'):
                        out.append(int(n))
                except OSError:
                    pass
        return out

    def memo_dirs(self):
        return [n for n in os.listdir(self.memo_root) if n.startswith('hexudon-memo-')]

    def cleanup(self):
        for pid in self.tagged():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        shutil.rmtree(self.memo_root, ignore_errors=True)


def spec(**kw):
    return json.dumps(kw)


SLOW = {'delay': 600, 'kids': 2}
K0_FAST = {'delay': 0.3}  # a finished solver leaves no kids (a child outliving its parent is not part of the model)


class GuardTests(unittest.TestCase):
    def test_00_compile(self):
        for f in (RUNTIME / 'p3_wrapper.py', HERE.parent / 'client' / 'online_pvp_client.py', FAKE, DRIVER, Path(__file__)):
            subprocess.run([sys.executable, '-B', '-c', f'import ast,sys; ast.parse(open({str(f)!r}).read())'], check=True)
            r = subprocess.run([sys.executable, '-m', 'py_compile', str(f)], env=dict(os.environ, PYTHONPYCACHEPREFIX=tempfile.gettempdir() + '/b2pyc'))
            self.assertEqual(r.returncode, 0, f)

    def test_01_guard_budget_matches_available_seconds_at_offset_3(self):
        import pvp_solver as ps
        import p3_wrapper as w
        os.environ['HEXUDON_GUARD_DAYSEC_OFFSET'] = '3'
        try:
            cfg = {'daySeconds': [30.0, 45.0]}
            for obs, req in [({'day': 0}, 999), ({'day': 1}, 999), ({'day': 1}, 10), ({'day': 0, 'day_deadline_in': 20}, 999),
                             ({'day': 0, 'day_deadline_in': 40}, 999), ({'day': 0, 'endsAt': time.time() + 12}, 999)]:
                self.assertAlmostEqual(w.guard_budget(cfg, obs, req), ps.available_seconds(cfg, obs, req), places=2)
            self.assertAlmostEqual(w.guard_budget(cfg, {'day': 0}, 999.), 30 - 3, places=6)
        finally:
            os.environ.pop('HEXUDON_GUARD_DAYSEC_OFFSET')
        self.assertAlmostEqual(w.guard_budget({'daySeconds': [30.0]}, {'day': 0}, 999.), 29.0, places=6)  # default: hard line -1

    def _fire(self, payload_extra_fn, expect_at, time_arg='999', tol=0.35):
        wall = time.time()
        run = Run(build_payload(**payload_extra_fn(wall)), time_arg,
                  env={'FAKE_SPEC': spec(K0=K0_FAST, KA=SLOW, S1=SLOW, S2=SLOW)})
        try:
            rc = run.wait(40)
            at = run.lines[-1][0]
            self.assertEqual(rc, 0)
            self.assertGreaterEqual(len(run.lines), 2, run.lines)
            first, last = json.loads(run.lines[0][1]), json.loads(run.lines[-1][1])
            self.assertEqual(first['diagnostics']['name'], 'K0')
            self.assertEqual(first['actions'], last['actions'])
            self.assertEqual(last['diagnostics']['p3h']['guard']['fired'], True)
            self.assertTrue(any('HEXUDON_GUARD' in l and '"fired": true' in l for l in run.err), run.err)
            self.assertLess(run.lines[0][0], run.lines[-1][0] - 0.5)  # (c) K0 line well before the guard line
            self.assertLess(abs(at - expect_at), tol, (at, expect_at))
            time.sleep(0.3)
            self.assertEqual(run.tagged(), [], 'orphans after guard fire')
            self.assertEqual(run.memo_dirs(), [])
            return run
        finally:
            run.cleanup()

    def test_10_guard_fires_at_deadline_epoch_with_time_999(self):
        # client kill time = now + 3.0; margin 0.25 -> the guard line is out at ~2.75 s (+ python start-up before 'wall')
        self._fire(lambda w: {'deadline_epoch': w + 3.0}, 2.75 + 0.0)

    def test_11_guard_fires_at_server_deadline_minus_1(self):
        self._fire(lambda w: {'deadline_epoch': w + 30, 'server_deadline_epoch': w + 4.0}, 4.0 - 1 - 0.25)

    def test_12_guard_fires_at_time_arg_and_day_deadline_in(self):
        self._fire(lambda w: {}, 2.25, time_arg='2.5')
        self._fire(lambda w: {'day_deadline_in': 3.5}, 2.25)

    def test_20_sigterm_x20_no_orphans(self):
        bad = []
        for i in range(20):
            run = Run(build_payload(deadline_epoch=time.time() + 60),
                      env={'FAKE_SPEC': spec(K0=K0_FAST, KA=SLOW, S1=SLOW, S2=SLOW)})
            try:
                end = time.time() + 20
                while time.time() < end and not run.lines:
                    time.sleep(0.02)
                self.assertTrue(run.lines, 'no K0 line')
                time.sleep(0.15)
                self.assertGreater(len(run.tagged()), 3)  # wrapper + inner solvers + kids are alive
                if i % 2 == 0:
                    os.kill(run.p.pid, signal.SIGTERM)  # the wrapper alone
                else:  # as run_streaming_subprocess: SIGTERM to the group, SIGKILL 50 ms later
                    os.killpg(run.p.pid, signal.SIGTERM)
                    time.sleep(0.05)
                    try:
                        os.killpg(run.p.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                run.wait(10)
                time.sleep(0.4)
                left, memo = run.tagged(), run.memo_dirs()
                if left or memo:
                    bad.append((i, left, memo))
            finally:
                run.cleanup()
        self.assertEqual(bad, [])

    def test_21_pdeath_hook_kills_forked_child(self):
        """The pvp_solver hook (HEXUDON_P3T_PDEATH=1): a child spawned through subprocess dies when its parent is SIGKILLed."""
        code = ('import os,sys,subprocess,time; sys.path.insert(0, %r); import pvp_solver; '
                'p = subprocess.Popen(["sleep","600"], env=dict(os.environ)); print(p.pid, flush=True); time.sleep(600)') % str(RUNTIME)
        tag = uuid.uuid4().hex
        proc = subprocess.Popen(['nice', sys.executable, '-B', '-c', code], stdout=subprocess.PIPE, text=True,
                                env=dict(os.environ, HEXUDON_P3T_PDEATH='1', FAKE_TAG=tag, PYTHONDONTWRITEBYTECODE='1'))
        child = int(proc.stdout.readline())
        os.kill(proc.pid, signal.SIGKILL)
        proc.wait()
        time.sleep(0.3)
        self.assertFalse(Path(f'/proc/{child}').exists() and Path(f'/proc/{child}/stat').read_text().split(')')[1].split()[0] != 'Z')

    def test_30_provisional_pick_between_k0_and_guard(self):
        run = Run(build_payload(deadline_epoch=time.time() + 3.0), env={
            'FAKE_SIM': '1', 'FAKE_SPEC': spec(K0=K0_FAST, KA={'moved': True}, S1={}, S2={}, roll=SLOW)})
        try:
            self.assertEqual(run.wait(40), 0)
            names = [json.loads(l)['diagnostics'].get('name') for _, l in run.lines]
            self.assertEqual(names[:2], ['K0', 'KA'], names)  # K0 first, then the provisional pick (KA wins key2)
            last = json.loads(run.lines[-1][1])
            self.assertTrue(last['diagnostics']['p3h']['guard']['fired'])
            self.assertEqual(last['diagnostics']['name'], 'KA')
            time.sleep(0.3)
            self.assertEqual(run.tagged(), [])
        finally:
            run.cleanup()

    def test_31_no_provisional_when_single_end_state(self):
        run = Run(build_payload(deadline_epoch=time.time() + 60), env={'FAKE_SIM': '1', 'FAKE_SPEC': spec(K0=K0_FAST)})
        try:
            self.assertEqual(run.wait(40), 0)
            self.assertEqual(len(run.lines), 2, run.lines)  # early K0 + the final write of the same K0 text
            self.assertEqual(json.loads(run.lines[0][1])['actions'], json.loads(run.lines[1][1])['actions'])
            self.assertTrue(any('"fired": false' in l for l in run.err))
        finally:
            run.cleanup()

    def _final(self, env, runtime=RUNTIME, fake_sim=True):
        e = {'FAKE_SPEC': spec(K0={'delay': 0.2}, KA={'moved': True}, S1={'moved': True}, S2={}), 'FAKE_SIM': '1' if fake_sim else '0'}
        e.update(env)
        run = Run(build_payload(deadline_epoch=time.time() + 100), env=e, runtime=runtime)
        try:
            self.assertEqual(run.wait(90), 0, run.err[-3:])
            return [l for _, l in run.lines], run.err
        finally:
            run.cleanup()

    def test_40_fixed_work_output_identical_to_original_and_live_final_line_unchanged(self):
        fw = {'HEXUDON_FIXED_WORK': '1', 'HEXUDON_WORK_BUDGET': '1'}
        new_fw, err = self._final(fw)
        self.assertEqual(len(new_fw), 1)
        self.assertFalse(any('HEXUDON_GUARD' in l for l in err))  # nothing of the safety layer in fixed-work mode
        if ORIG_RUNTIME:
            orig_fw, _ = self._final(fw, runtime=ORIG_RUNTIME)
            self.assertEqual(new_fw, orig_fw)  # byte-identical stdout (diagnostics and final line) vs pkg-cur-x5
        live, err = self._final({})
        self.assertGreaterEqual(len(live), 2)
        self.assertEqual(live[-1], new_fw[0])  # guard armed, never fired: the final line is the fixed-work line
        self.assertTrue(any('"fired": false' in l for l in err))
        self.assertNotIn('guard', json.loads(live[-1])['diagnostics']['p3h'])
        off, _ = self._final({'HEXUDON_EARLY': '0'})
        self.assertEqual(off, new_fw)


if __name__ == '__main__':
    unittest.main(verbosity=2)
