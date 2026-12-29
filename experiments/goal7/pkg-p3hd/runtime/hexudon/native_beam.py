"""Step 3 (goal7 pkg-cpp2, 25/11/2026): ctypes bridge to experiments/native/coverage_beam.cpp.
run(decoder, width, branches) returns the same list as coordinated.coverage_beam, or None when the native path cannot
be used (load/compile failure, more than 63 brands, a callback error); the caller then runs the Python reference.
HEXUDON_NATIVE_BEAM=0 disables it. Router queries go through Python callbacks (same router calls as the reference)."""
from . import buildprof
import ctypes
import hashlib
import os
import subprocess
from pathlib import Path

_LIB = {'fn': None, 'failed': os.environ.get('HEXUDON_NATIVE_BEAM', '1') == '0'}
LL = ctypes.c_longlong
LEG = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.POINTER(LL))
NEAR = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.POINTER(LL))
FLAGS = ['-std=c++17', '-O3', *buildprof.EXTRA, '-DNDEBUG', '-fPIC', '-shared']


def library_path(root=None):
    root = root or Path(__file__).resolve().parents[1]
    source = buildprof.src(root, 'coverage_beam.cpp')
    digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
    return source, buildprof.bindir(root, 'next') / f'coverage-beam-{digest}.so'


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
            PL = ctypes.POINTER(LL)
            lib.coverage_beam.argtypes = [I, I, P, P, I, P, I, PL, PL, LL, ctypes.c_ulonglong, I, I, LEG, NEAR, PL, I]
            lib.coverage_beam.restype = I
            _LIB['fn'] = lib
        except Exception:
            _LIB['failed'] = True
    return _LIB['fn']


def run(decoder, width, branches):
    lib = _lib()
    if lib is None:
        return None
    board = decoder.board
    spots = board.spots
    brands = sorted({s.brand for s in spots.values() if s.stocks > 0})
    if len(brands) > 63:
        return None
    bits = {b: 1 << i for i, b in enumerate(brands)}
    index = {b: i for i, b in enumerate(brands)}
    points = [p for p, s in sorted(spots.items()) if s.stocks > 0]
    targets = {brand: [p for p in points if spots[p].brand == brand] for brand in brands}
    patrols = decoder.patrols
    router, steps = decoder.router, decoder.steps
    failed = []

    def leg(source, target, fuel, out):
        try:
            route = router.feasible(source, target, steps, fuel)
            if not route:
                return 0
            mask = 0
            for p in route.cells:
                if p in spots and spots[p].stocks > 0:
                    mask |= bits[spots[p].brand]
            out[0], out[1], out[2] = route.time, route.fuel, mask
            return 1
        except BaseException as error:  # noqa: BLE001 - reported through the fallback
            failed.append(error)
            return -1

    def near(pos, brand_index, out):
        try:
            value = min((route.time for p in targets[brands[brand_index]]
                         if (route := router.route(pos, p)) is not None), default=None)
            if value is None:
                return 0
            out[0] = value
            return 1
        except BaseException as error:  # noqa: BLE001
            failed.append(error)
            return -1

    positions = [decoder.agents[i].pos for i in patrols]
    fuels = [decoder.agents[i].fuel for i in patrols]
    mask = 0
    for p in positions:
        if p in spots and spots[p].stocks > 0:
            mask |= bits[spots[p].brand]
    n_agents = len(decoder.agents)
    cap = 16 + 8 * (n_agents + len(brands) + 1)
    out = (LL * cap)()
    leg_cb, near_cb = LEG(leg), NEAR(near)
    P = ctypes.c_int * max(1, len(points))
    written = lib.coverage_beam(len(brands), len(points), P(*points), P(*(index[spots[p].brand] for p in points)),
                                len(patrols), (ctypes.c_int * max(1, len(patrols)))(*patrols), n_agents,
                                (LL * max(1, len(patrols)))(*positions), (LL * max(1, len(patrols)))(*fuels), steps,
                                mask, width, branches, leg_cb, near_cb, out, cap)
    if written < 0 or failed:
        return None
    data = out[:written]
    count, at, result = data[0], 1, []
    for _ in range(count):
        goals = []
        for _ in range(n_agents):
            length = data[at]
            goals.append(tuple(data[at + 1:at + 1 + length]))
            at += 1 + length
        result.append(tuple(goals))
    return result
