"""Step 3 (goal7 pkg-cpp2, 25/11/2026): ctypes bridge to experiments/native/coverage_seed.cpp (coordinated.coverage_seed).
run(decoder, rng, mode) returns the reference's tuple of rows, or None (load/compile failure, unusual inputs, callback
error) so the caller runs the Python reference. rng.uniform(.65, 1.35) is drawn through a callback at the same points
as the reference, so the rng state afterwards is the same. HEXUDON_NATIVE_SEED=0 disables it."""
from . import buildprof
import ctypes
import hashlib
import os
import subprocess
from pathlib import Path

_LIB = {'fn': None, 'failed': os.environ.get('HEXUDON_NATIVE_SEED', '1') == '0'}
ROUTE = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_longlong))
UNIFORM = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(ctypes.c_double))
FLAGS = ['-std=c++17', '-O3', *buildprof.EXTRA, '-DNDEBUG', '-ffp-contract=off', '-fPIC', '-shared']


def library_path(root=None):
    root = root or Path(__file__).resolve().parents[1]
    source = buildprof.src(root, 'coverage_seed.cpp')
    digest = hashlib.sha256(source.read_bytes() + ' '.join(FLAGS).encode()).hexdigest()[:16]
    return source, buildprof.bindir(root, 'next') / f'coverage-seed-{digest}.so'


def _lib():
    if _LIB['fn'] is None and not _LIB['failed']:
        try:
            source, binary = library_path()
            if not binary.exists():
                binary.parent.mkdir(parents=True, exist_ok=True)
                temporary = binary.with_name(binary.name + f'.building-{os.getpid()}')
                subprocess.run(['g++', *FLAGS, str(source), '-o', str(temporary)], check=True, capture_output=True)
                temporary.replace(binary)
            lib = ctypes.CDLL(str(binary))
            I, P = ctypes.c_int, ctypes.POINTER(ctypes.c_int)
            lib.coverage_seed.argtypes = [I, P, P, P, P, I, P, P, I, ctypes.c_longlong, I, ROUTE, UNIFORM, P, I]
            lib.coverage_seed.restype = I
            _LIB['fn'] = lib
        except Exception:
            _LIB['failed'] = True
    return _LIB['fn']


def run(decoder, rng, mode):
    lib = _lib()
    if lib is None or type(mode) is not int or type(decoder.steps) is not int:
        return None
    groups = {}
    for pos, spot in sorted(decoder.board.spots.items()):
        if spot.stocks > 0:
            groups.setdefault(spot.brand, []).append(pos)
    brands = sorted(groups)
    if any(type(b) is not int for b in brands):
        return None
    offsets, flat = [0], []
    for b in brands:
        flat.extend(groups[b])
        offsets.append(len(flat))
    known = [int(b in decoder.brands) for b in brands]
    patrols = list(decoder.patrols)
    router = decoder.router
    failed = []

    def route(a, b, out):
        try:
            r = router.route(a, b)
            if r is None:
                return 0
            if not r:  # route_length tests truthiness, insertion_cost tests None: they must agree
                raise ValueError('falsy route')
            out[0] = r.time
            return 1
        except BaseException as error:  # noqa: BLE001
            failed.append(error)
            return -1

    def uniform(out):
        try:
            out[0] = rng.uniform(.65, 1.35)
            return 0
        except BaseException as error:  # noqa: BLE001
            failed.append(error)
            return -1

    n_agents = len(decoder.agents)
    cap = n_agents + len(flat) + 8
    out = (ctypes.c_int * cap)()
    A = lambda values: (ctypes.c_int * max(1, len(values)))(*values)
    route_cb, uniform_cb = ROUTE(route), UNIFORM(uniform)
    written = lib.coverage_seed(len(brands), A(brands), A(known), A(offsets), A(flat), len(patrols), A(patrols),
                                A([decoder.agents[i].pos for i in patrols]), n_agents, decoder.steps, mode,
                                route_cb, uniform_cb, out, cap)
    if written < 0 or failed:
        if failed and mode >= 3:
            raise RuntimeError('native coverage_seed failed after drawing random numbers') from failed[0]
        return None
    data, at, rows = out[:written], 0, []
    for _ in range(n_agents):
        length = data[at]
        rows.append(tuple(data[at + 1:at + 1 + length]))
        at += 1 + length
    return tuple(rows)
