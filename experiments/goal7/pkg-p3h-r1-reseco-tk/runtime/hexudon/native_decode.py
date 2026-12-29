"""R16s: ctypes bridge to experiments/native/decode.cpp, the native port of Decoder.decode (default switches).
Returns the raw decode outputs or None when the native path cannot be used (the caller then runs Python)."""
import ctypes
import hashlib
import os
import subprocess
from pathlib import Path

from .models import Terrain

_LIB = {'fn': None, 'failed': False}
_CTX = {}


def _lib():
    if _LIB['fn'] is None and not _LIB['failed']:
        try:
            root = Path(__file__).resolve().parents[1]
            source = root / 'experiments/native/decode.cpp'
            digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
            binary = root / 'artifacts/research-next/bin' / f'decode-{digest}.so'
            binary.parent.mkdir(parents=True, exist_ok=True)
            if not binary.exists():
                temporary = binary.with_name(binary.name + f'.building-{os.getpid()}')
                subprocess.run(['g++', '-std=c++17', '-O3', '-fPIC', '-shared', str(source), '-o', str(temporary)],
                               check=True, capture_output=True)
                temporary.replace(binary)
            lib = ctypes.CDLL(str(binary))
            P = ctypes.POINTER(ctypes.c_int)
            lib.ctx_new.argtypes = [ctypes.c_int, P, P, P, P, P]
            lib.ctx_new.restype = ctypes.c_void_p
            lib.ctx_free.argtypes = [ctypes.c_void_p]
            lib.decode.argtypes = ([ctypes.c_void_p, ctypes.c_int, P, P, P, ctypes.c_int, ctypes.c_int, ctypes.c_double,
                                    ctypes.c_int, ctypes.c_char_p, ctypes.c_int, P, P, ctypes.c_int,
                                    P, P, ctypes.c_int, P, P, ctypes.c_int, P, P, ctypes.c_int, P, P, P, ctypes.c_int, P])
            lib.decode.restype = ctypes.c_int
            _LIB['fn'] = lib
        except Exception:
            _LIB['failed'] = True
    return _LIB['fn']


def _context(lib, board, roads):
    from .native_metric import topology
    key = id(board), tuple(sorted(roads.items()))
    found = _CTX.get(key)
    if found is not None and found[0] is board:
        return found[1]
    if len(_CTX) > 24:
        for _, handle in _CTX.values():
            lib.ctx_free(handle)
        _CTX.clear()
    n = len(board.cells)
    I = ctypes.c_int
    costs = [(0, 0) if t == Terrain.POND else board.costs(p, roads) for p, t in enumerate(board.cells)]
    stock = [-1] * n
    brand = [0] * n
    for p, spot in board.spots.items():
        stock[p] = spot.stocks
        brand[p] = spot.brand
    handle = lib.ctx_new(n, topology(board), (I * n)(*[c[0] for c in costs]), (I * n)(*[c[1] for c in costs]),
                         (I * n)(*stock), (I * n)(*brand))
    _CTX[key] = (board, handle)
    return handle


def decode(decoder, signature, fill):
    if os.environ.get('HEXUDON_NATIVE_DECODE', '1') != '1':
        return None
    lib = _lib()
    if lib is None:
        return None
    b, agents, steps = decoder.board, decoder.agents, decoder.steps
    if len(signature) != len(agents) or not 0 <= decoder.refuel_points < 64:
        return None
    if any(type(x) is not int for row in signature for x in row):
        return None
    brand_ids = [s.brand for s in b.spots.values()] + list(decoder.brands)
    if any(type(x) is not int or x < 0 for x in brand_ids):
        return None
    nbrand = max(brand_ids, default=0) + 1
    if any(s.stocks < 0 for s in b.spots.values()):
        return None
    handle = _context(lib, b, decoder.router.roads)
    I = ctypes.c_int
    m = len(agents)
    have = bytes(1 if k in decoder.brands else 0 for k in range(nbrand))
    offsets, flat = [0], []
    for row in signature:
        flat.extend(row)
        offsets.append(len(flat))
    npatrols = len(decoder.patrols)
    nspots = len(b.spots)
    action_cap = m * (2 * steps + 8) + 8
    real_cap = len(flat) + nspots * max(1, npatrols) + 8
    meet_cap = 4 * real_cap
    visit_cap = m * nspots + 8
    out_actions, out_aoff = (I * action_cap)(), (I * (m + 1))()
    out_meet, out_nmeet = (I * meet_cap)(), I(0)
    out_real, out_roff = (I * real_cap)(), (I * (m + 1))()
    out_state = (I * (3 * m))()
    out_visit, out_voff = (I * visit_cap)(), (I * (m + 1))()
    out_stock = (I * len(b.cells))()
    code = lib.decode(handle, m, (I * m)(*[int(a.kind) for a in agents]), (I * m)(*[a.pos for a in agents]),
                      (I * m)(*[a.fuel for a in agents]), steps, b.fuel_limit, float(decoder.threshold),
                      decoder.refuel_points, have, nbrand, (I * (m + 1))(*offsets), (I * max(1, len(flat)))(*flat),
                      1 if fill else 0, out_actions, out_aoff, action_cap, out_meet, ctypes.byref(out_nmeet), meet_cap,
                      out_real, out_roff, real_cap, out_state, out_visit, out_voff, visit_cap, out_stock)
    if code != 0:
        return None
    actions = [list(out_actions[out_aoff[i]:out_aoff[i + 1]]) for i in range(m)]
    meetings = [{'patrol': out_meet[4 * k], 'refueler': out_meet[4 * k + 1], 'pos': out_meet[4 * k + 2],
                 'step': out_meet[4 * k + 3]} for k in range(out_nmeet.value)]
    _log = os.environ.get('HEXUDON_TK_MEETLOG')
    if _log:
        import json as _j
        _h = hashlib.sha1(_j.dumps(actions).encode()).hexdigest()[:16]
        with open(_log + '.%d' % os.getpid(), 'a') as _f:
            _f.write(_j.dumps({'h': _h, 'meet': [[x['patrol'], x['refueler'], x['pos'], x['step']] for x in meetings]}) + '\n')
    realized = tuple(tuple(out_real[out_roff[i]:out_roff[i + 1]]) for i in range(m))
    positions = tuple(out_state[3 * i] for i in range(m))
    times = tuple(out_state[3 * i + 1] for i in range(m))
    fuels = tuple(out_state[3 * i + 2] for i in range(m))
    visited = tuple(frozenset(out_visit[out_voff[i]:out_voff[i + 1]]) for i in range(m))
    stock = {p: out_stock[p] for p in b.spots}
    return actions, meetings, realized, positions, times, fuels, visited, stock
