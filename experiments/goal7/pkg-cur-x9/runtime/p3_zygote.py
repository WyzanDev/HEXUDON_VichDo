"""Warm interpreter for inner solves (x8 S3, HEXUDON_ZYGOTE, 1/12/2026). Adapted from pkg-p3hm/runtime/p3_zygote.py.

The wrapper starts this file as a fresh interpreter (PYTHONHASHSEED and every other inner-call environment variable as a
spawned inner solve would get them, except the per-candidate ones). The zygote imports pvp_solver, loads the native kernels
(prepare_solver) and then serves fork requests over a SOCK_SEQPACKET socket: each request carries argv, the complete
environment of the task and three open fds (stdin, stdout, stderr). The forked child replaces its environment, calls
pvp_solver.reconfigure_for_task() (recomputes every environment-derived module constant and resets per-process state) and runs
pvp_solver.main(), i.e. exactly what `python pvp_solver.py <argv>` does, without interpreter start and imports.
Rules: the zygote never runs planner code, never calls native code (decode.cpp latches HEXUDON_ECO_SLACK on its first call),
never starts a thread. Children get their own session and PR_SET_PDEATHSIG, and the zygote dies with the wrapper.
Client side (class Zygote): a reader thread turns pid/exit messages into events; run() is thread safe.
"""
import ctypes
import json
import os
import select
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback

# Variables that may differ between the zygote's own environment and a task's environment. Anything else differing means
# the preloaded modules could carry stale module-level values: the client then uses the spawn path for that task.
PER_TASK_ENV = frozenset({'HEXUDON_P2_KEY', 'HEXUDON_ECO_SLACK', 'HEXUDON_RES_REALL', 'HEXUDON_P3_INNER', 'HEXUDON_WB_SCALE'})


def _pdeath():
    ctypes.CDLL(None).prctl(1, int(signal.SIGKILL), 0, 0, 0)


def _child(ps, req, fds, sock):
    sock.close()
    os.setsid()
    _pdeath()
    os.dup2(fds[0], 0)
    os.dup2(fds[1], 1)
    os.dup2(fds[2], 2)
    for fd in fds:
        if fd > 2:
            os.close(fd)
    # what a fresh interpreter has (Python: SIGINT -> KeyboardInterrupt handler, SIGTERM/SIGHUP default)
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    signal.signal(signal.SIGHUP, signal.SIG_DFL)
    env = req['env']
    for key in list(os.environ):
        if key not in env:
            del os.environ[key]
    os.environ.update(env)
    sys.argv = [req['entry'], *req['argv']]
    sys.stdin = open(0, 'r', closefd=False)
    sys.stdout = open(1, 'w', closefd=False)
    sys.stderr = open(2, 'w', closefd=False)
    code = 0
    try:
        ps.reconfigure_for_task()
        ps.main()
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    except BaseException:  # noqa: BLE001
        traceback.print_exc()
        code = 1
    try:  # what interpreter shutdown does: join non-daemon threads, then atexit handlers
        threading._shutdown()
        import atexit
        atexit._run_exitfuncs()
    except BaseException:  # noqa: BLE001
        pass
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:  # noqa: BLE001
        pass
    os._exit(code)


def serve(sock):
    _pdeath()
    import pvp_solver as ps
    from hexudon.planning import prepare_solver
    from solve import settings
    prepare_solver(settings(20261108))  # same preparation every inner call does (loads native kernels, no kernel call)
    sock.send(b'{"ready":1}')
    kids = {}      # pidfd -> (pid, task id)
    while True:
        ready, _, _ = select.select([sock, *kids], [], [])
        for fd in ready:
            if fd == sock:
                continue
            pid, tid = kids.pop(fd)
            try:
                _, status = os.waitpid(pid, 0)
                rc = os.waitstatus_to_exitcode(status)
            except ChildProcessError:
                rc = -1
            os.close(fd)
            sock.send(json.dumps({'id': tid, 'rc': rc}).encode())
        if sock in ready:
            data, fds, _, _ = socket.recv_fds(sock, 1 << 22, 3)
            if not data:
                os._exit(0)
            req = json.loads(data)
            pid = os.fork()
            if pid == 0:
                _child(ps, req, fds, sock)
            for fd in fds:
                os.close(fd)
            kids[os.pidfd_open(pid)] = (pid, req['id'])
            sock.send(json.dumps({'id': req['id'], 'pid': pid}).encode())


class Zygote:
    """Client. run() blocks until the forked task exits and returns (returncode, stdout bytes, stderr bytes)."""

    def __init__(self, runtime_dir, base_env):
        self.base_env = dict(base_env)
        self.sock, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.lock = threading.Lock()
        self.next_id = 0
        self.tasks = {}
        self.ready = threading.Event()
        self.dead = False
        script = os.path.abspath(__file__)
        self.proc = subprocess.Popen([sys.executable, script, str(child.fileno()), str(runtime_dir)], env=self.base_env,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, pass_fds=[child.fileno()])
        child.close()
        self.pid = self.proc.pid
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        while True:
            try:
                data = self.sock.recv(1 << 16)
            except OSError:
                data = b''
            if not data:
                self.dead = True
                self.ready.set()
                for t in list(self.tasks.values()):
                    t['done'].set()
                    t['started'].set()
                return
            msg = json.loads(data)
            if 'ready' in msg:
                self.ready.set()
            elif 'pid' in msg:
                t = self.tasks.get(msg['id'])
                if t:
                    t['pid'] = msg['pid']
                    t['started'].set()
            else:
                t = self.tasks.get(msg['id'])
                if t:
                    t['rc'] = msg['rc']
                    t['done'].set()

    def usable(self, timeout=15.0):
        return self.ready.wait(timeout) and not self.dead and self.proc.poll() is None

    def env_ok(self, env):
        """True when the task's environment differs from the zygote's only in per-task variables (and the hash seed is fixed)."""
        if self.base_env.get('PYTHONHASHSEED') != '0' or env.get('PYTHONHASHSEED') != '0':
            return False
        for key in set(env) | set(self.base_env):
            if key not in PER_TASK_ENV and env.get(key) != self.base_env.get(key):
                return False
        return True

    def run(self, entry, argv, stdin_text, env):
        """-> (rc, stdout bytes, stderr bytes), or None when the zygote could not take the task (caller uses the spawn path)."""
        if self.dead or not self.env_ok(env):
            return None
        fin = os.memfd_create('zy-in')
        fout = os.memfd_create('zy-out')
        ferr = os.memfd_create('zy-err')
        try:
            data = stdin_text.encode()
            view = memoryview(data)
            while view:
                view = view[os.write(fin, view):]
            os.lseek(fin, 0, os.SEEK_SET)
            task = {'pid': None, 'rc': None, 'done': threading.Event(), 'started': threading.Event()}
            with self.lock:
                if self.dead:
                    return None
                self.next_id += 1
                tid = self.next_id
                self.tasks[tid] = task
                socket.send_fds(self.sock, [json.dumps({'id': tid, 'entry': str(entry), 'argv': list(argv),
                                                        'env': env}).encode()], [fin, fout, ferr])
            task['done'].wait()
            self.tasks.pop(tid, None)
            if task['rc'] is None:  # zygote died
                return None if task['pid'] is None else (-9, b'', b'zygote died')
            out = os.pread(fout, os.fstat(fout).st_size, 0)
            err = os.pread(ferr, os.fstat(ferr).st_size, 0)
            return task['rc'], out, err
        finally:
            for fd in (fin, fout, ferr):
                os.close(fd)

    def close(self):
        self.dead = True
        for t in list(self.tasks.values()):
            pid = t.get('pid')
            if pid and not t['done'].is_set():
                for fn, arg in ((os.killpg, pid), (os.kill, pid)):
                    try:
                        fn(arg, signal.SIGKILL)
                    except Exception:  # noqa: BLE001
                        pass
        try:
            os.kill(self.pid, signal.SIGKILL)
        except Exception:  # noqa: BLE001
            pass
        try:
            self.proc.wait(timeout=2)
        except Exception:  # noqa: BLE001
            pass
        try:
            self.sock.close()
        except Exception:  # noqa: BLE001
            pass


if __name__ == '__main__':
    _fd = int(sys.argv[1])
    sys.path.insert(0, sys.argv[2])
    try:
        serve(socket.socket(fileno=_fd))
    except BaseException:  # noqa: BLE001
        traceback.print_exc()
    os._exit(1)
