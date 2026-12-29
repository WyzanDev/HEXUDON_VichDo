"""Warm worker pool for P3 inner solves (p3hm, HEXUDON_MT_FORK).

A pristine single-threaded zygote process is forked by the wrapper before any other work. It imports pvp_solver (which
installs native_inproc and loads the planner modules) and then serves fork requests over a SOCK_SEQPACKET socket: each
request carries argv, env additions and three open fds (stdin, stdout, stderr files); the forked child becomes an inner
solver call (pvp_solver.reconfigure_for_task + pvp_solver.main) without paying interpreter start and imports. The zygote never
runs planner code and never starts a thread. Children get their own session and PR_SET_PDEATHSIG, so they die with the zygote,
which dies with the wrapper (socket EOF or its own PDEATHSIG).
"""
import ctypes
import json
import os
import select
import signal
import socket
import sys
import time
import traceback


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
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, signal.SIG_DFL)
    os.environ.update(req['env'])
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
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:  # noqa: BLE001
        pass
    os._exit(code)


def serve(sock):
    _pdeath()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, signal.SIG_DFL)
    import pvp_solver as ps
    try:  # same preparation every inner call does (builds/loads native kernels); no planner state
        from hexudon.planning import prepare_solver
        from solve import settings
        prepare_solver(settings(20261108))
    except Exception:  # noqa: BLE001
        pass
    sock.send(b'{"ready":1}')
    kids = {}
    while True:
        ready, _, _ = select.select([sock], [], [], 0.003)
        while kids:
            try:
                pid, status = os.waitpid(-1, os.WNOHANG)
            except ChildProcessError:
                break
            if pid == 0:
                break
            tid = kids.pop(pid, None)
            if tid is not None:
                sock.send(json.dumps({'id': tid, 'rc': os.waitstatus_to_exitcode(status)}).encode())
        if not ready:
            continue
        data, fds, _, _ = socket.recv_fds(sock, 1 << 20, 3)
        if not data:
            os._exit(0)
        req = json.loads(data)
        pid = os.fork()
        if pid == 0:
            _child(ps, req, fds, sock)
        for fd in fds:
            os.close(fd)
        kids[pid] = req['id']
        sock.send(json.dumps({'id': req['id'], 'pid': pid}).encode())


class Zygote:
    def __init__(self, runtime_dir):
        self.sock, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.next_id = 0
        self.status = {}  # id -> {'pid': int|None, 'rc': int|None}
        self.dead = False
        pid = os.fork()
        if pid == 0:
            self.sock.close()
            try:
                sys.path.insert(0, str(runtime_dir))
                serve(child)
            except BaseException:  # noqa: BLE001
                traceback.print_exc()
            os._exit(1)
        child.close()
        self.pid = pid
        self.ready = False

    def pump(self, wait=0.0):
        """Read every pending message (non-blocking unless wait > 0 for the first one)."""
        flags = socket.MSG_DONTWAIT
        if wait:
            select.select([self.sock], [], [], wait)
        while True:
            try:
                data = self.sock.recv(1 << 16, flags)
            except BlockingIOError:
                return
            except OSError:
                self.dead = True
                return
            if not data:
                self.dead = True
                return
            msg = json.loads(data)
            if 'ready' in msg:
                self.ready = True
            elif 'pid' in msg:
                self.status[msg['id']]['pid'] = msg['pid']
            else:
                self.status[msg['id']]['rc'] = msg['rc']

    def wait_ready(self, timeout=5.0):
        end = time.monotonic() + timeout
        while not self.ready and not self.dead and time.monotonic() < end:
            self.pump(0.05)
        return self.ready

    def submit(self, entry, argv, env, fds):
        self.next_id += 1
        tid = self.next_id
        self.status[tid] = {'pid': None, 'rc': None}
        socket.send_fds(self.sock, [json.dumps({'id': tid, 'entry': str(entry), 'argv': list(argv), 'env': env}).encode()], list(fds))
        return tid

    def close(self):
        try:
            self.sock.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            os.kill(self.pid, signal.SIGKILL)
        except Exception:  # noqa: BLE001
            pass
        try:
            os.waitpid(self.pid, 0)
        except Exception:  # noqa: BLE001
            pass
