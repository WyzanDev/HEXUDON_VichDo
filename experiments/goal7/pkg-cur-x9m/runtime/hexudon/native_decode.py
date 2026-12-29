"""R16s: ctypes bridge to experiments/native/decode.cpp, the native port of Decoder.decode (default switches).
Returns the raw decode outputs or None when the native path cannot be used (the caller then runs Python)."""
from . import buildprof
import ctypes
import hashlib
import os
import subprocess
import threading
from pathlib import Path

from .models import Terrain
from .x9m_memo import ByteLRU

_LIB = {'fn': None, 'failed': False}
_CTX = {}
# S2 (pkg-cur-x6): HEXUDON_S2_DECODE=1 (default) skips the per-call sorted(roads.items()) key through an identity front cache and
# reuses per-thread ctypes buffers; =0 restores the x5 path; =verify runs both and compares. exact_routes uses a thread pool
# (ctypes releases the GIL), so buffers live in threading.local.
_FAST = {}
_TL = threading.local()
_BOARD_INFO = {}
_TOKEN = [0]  # x9m: monotonic id of a (board, roads content) context; never reused, so a freed handle can never alias a memo key
_DEC_MEMO = ByteLRU(name="dec")


def _s2_mode():
    return os.environ.get('HEXUDON_S2_DECODE', '1')


def _lib():
    if _LIB['fn'] is None and not _LIB['failed']:
        try:
            root = Path(__file__).resolve().parents[1]
            source = buildprof.src(root, 'decode.cpp')
            digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
            binary = buildprof.bindir(root, 'next') / f'decode-{digest}.so'
            binary.parent.mkdir(parents=True, exist_ok=True)
            if not binary.exists():
                temporary = binary.with_name(binary.name + f'.building-{os.getpid()}')
                subprocess.run(['g++', '-std=c++17', '-O3', *buildprof.EXTRA, '-fPIC', '-shared', str(source), '-o', str(temporary)],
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
        for _, handle, _ in _CTX.values():
            lib.ctx_free(handle)
        _CTX.clear()
        _FAST.clear()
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
    _TOKEN[0] += 1
    _CTX[key] = (board, handle, _TOKEN[0])
    return handle


def _context_fast(lib, board, roads):
    return _context_fast_tok(lib, board, roads)[0]


def _context_fast_tok(lib, board, roads):
    """(handle, token); token = monotonic id of the (board identity, roads content) context (x9m memo key part)."""
    fk = id(board), id(roads)
    hit = _FAST.get(fk)
    if hit is not None and hit[0] is board and hit[1] is roads and hit[2] == len(roads):
        return hit[3], hit[4]
    handle = _context(lib, board, roads)
    token = _CTX[id(board), tuple(sorted(roads.items()))][2]
    if len(_FAST) > 512:
        _FAST.clear()
    _FAST[fk] = (board, roads, len(roads), handle, token)
    return handle, token


def _buf(name, size):
    bufs = getattr(_TL, 'bufs', None)
    if bufs is None:
        bufs = _TL.bufs = {}
    arr = bufs.get(name)
    if arr is None or len(arr) < size:
        arr = bufs[name] = (ctypes.c_int * max(size, 16))()
    return arr


def _board_info(b):
    found = _BOARD_INFO.get(id(b))
    if found is None or found[0] is not b:
        if len(_BOARD_INFO) > 64:
            _BOARD_INFO.clear()
        spot_brands = [s.brand for s in b.spots.values()]
        found = _BOARD_INFO[id(b)] = (b, spot_brands, any(s.stocks < 0 for s in b.spots.values()), len(b.spots), len(b.cells))
    return found


def decode(decoder, signature, fill):
    mode = _s2_mode()
    if mode != 'verify':
        return _decode(decoder, signature, fill, mode != '0')
    old = _decode(decoder, signature, fill, False)
    new = _decode(decoder, signature, fill, True)
    if repr(old) != repr(new):
        import sys; print('S2 VERIFY decode mismatch', repr(old)[:600], repr(new)[:600], file=sys.stderr, flush=True)
        raise RuntimeError('S2 VERIFY native_decode mismatch')
    return new


def _decode(decoder, signature, fill, fast):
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
    if fast:
        _, spot_brands, neg_stock, nspots, ncells = _board_info(b)
        brand_ids = spot_brands + list(decoder.brands)
    else:
        brand_ids = [s.brand for s in b.spots.values()] + list(decoder.brands)
    if any(type(x) is not int or x < 0 for x in brand_ids):
        return None
    nbrand = max(brand_ids, default=0) + 1
    if (neg_stock if fast else any(s.stocks < 0 for s in b.spots.values())):
        return None
    memo = fast and os.environ.get('HEXUDON_X9M_DEC', '1') != '0'
    if fast:
        handle, token = _context_fast_tok(lib, b, decoder.router.roads)
    else:
        handle = _context(lib, b, decoder.router.roads)
    I = ctypes.c_int
    m = len(agents)
    have = bytes(1 if k in decoder.brands else 0 for k in range(nbrand))
    mkey = hit = None
    if memo:
        # exact kernel inputs; signature is already type-checked all-int above (bool/float cannot collide)
        pa = [a.pos for a in agents]
        fa = [a.fuel for a in agents]
        if (_INT_ONLY.issuperset(map(type, pa)) and _INT_ONLY.issuperset(map(type, fa)) and type(steps) is int
                and type(decoder.refuel_points) is int and type(decoder.threshold) in (int, float)
                and type(b.fuel_limit) is int):
            mkey = (id(b), token, tuple([int(a.kind) for a in agents]), tuple(pa), tuple(fa), steps, b.fuel_limit,
                    float(decoder.threshold), decoder.refuel_points, have, nbrand, len(decoder.patrols), signature,
                    1 if fill else 0)
            hit = _DEC_MEMO.get(mkey)
            if hit is not None and hit[0] is not b:
                hit = None
            if hit is not None and os.environ.get('HEXUDON_X9M_DEC') != 'verify':
                return _dec_rebuild(hit)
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
    ncell = len(b.cells)
    if fast:
        kinds, posa, fuela = _buf('kinds', m), _buf('pos', m), _buf('fuel', m)
        kinds[:m] = [int(a.kind) for a in agents]
        posa[:m] = [a.pos for a in agents]
        fuela[:m] = [a.fuel for a in agents]
        offa, flata = _buf('offs', m + 1), _buf('flat', len(flat))
        offa[:m + 1] = offsets
        if flat:
            flata[:len(flat)] = flat
        out_actions, out_aoff = _buf('oact', action_cap), _buf('oaoff', m + 1)
        out_meet = _buf('omeet', meet_cap)
        out_real, out_roff = _buf('oreal', real_cap), _buf('oroff', m + 1)
        out_state = _buf('ostate', 3 * m)
        out_visit, out_voff = _buf('ovis', visit_cap), _buf('ovoff', m + 1)
        out_stock = _buf('ostock', ncell)
        out_nmeet = I(0)
        in_flat = flata
    else:
        kinds, posa, fuela = (I * m)(*[int(a.kind) for a in agents]), (I * m)(*[a.pos for a in agents]), (I * m)(*[a.fuel for a in agents])
        offa, in_flat = (I * (m + 1))(*offsets), (I * max(1, len(flat)))(*flat)
        out_actions, out_aoff = (I * action_cap)(), (I * (m + 1))()
        out_meet, out_nmeet = (I * meet_cap)(), I(0)
        out_real, out_roff = (I * real_cap)(), (I * (m + 1))()
        out_state = (I * (3 * m))()
        out_visit, out_voff = (I * visit_cap)(), (I * (m + 1))()
        out_stock = (I * len(b.cells))()
    code = lib.decode(handle, m, kinds, posa, fuela, steps, b.fuel_limit, float(decoder.threshold),
                      decoder.refuel_points, have, nbrand, offa, in_flat,
                      1 if fill else 0, out_actions, out_aoff, action_cap, out_meet, ctypes.byref(out_nmeet), meet_cap,
                      out_real, out_roff, real_cap, out_state, out_visit, out_voff, visit_cap, out_stock)
    if code != 0:
        return None
    out = _decode_unpack(m, b, out_actions, out_aoff, out_meet, out_nmeet, out_real, out_roff, out_state, out_visit, out_voff, out_stock)
    if mkey is not None:
        if hit is not None:
            mine = _dec_rebuild(hit)
            if repr(mine) != repr(out):
                import sys; print('X9M VERIFY decode mismatch', repr(mine)[:600], repr(out)[:600], file=sys.stderr, flush=True)
                raise RuntimeError('X9M VERIFY native_decode mismatch')
        else:
            actions, meetings, realized, positions, times, fuels, visited, stock = out
            size = (500 + 8 * (len(flat) + 6 * m + 4 * len(meetings)) + 60 * len(stock) + 200 * len(meetings)
                    + 8 * sum(len(r) for r in realized) + 8 * sum(len(r) for r in actions) + 70 * sum(len(v) for v in visited)
                    + 8 * len(flat))
            _DEC_MEMO.put(mkey, (b, [list(r) for r in actions], [dict(x) for x in meetings], realized, positions, times, fuels,
                                 visited, dict(stock)), size)
    return out


_INT_ONLY = frozenset((int,))


def _dec_rebuild(hit):
    _, actions, meetings, realized, positions, times, fuels, visited, stock = hit
    return [list(r) for r in actions], [dict(x) for x in meetings], realized, positions, times, fuels, visited, dict(stock)


def _decode_unpack(m, b, out_actions, out_aoff, out_meet, out_nmeet, out_real, out_roff, out_state, out_visit, out_voff, out_stock):
    actions = [list(out_actions[out_aoff[i]:out_aoff[i + 1]]) for i in range(m)]
    meetings = [{'patrol': out_meet[4 * k], 'refueler': out_meet[4 * k + 1], 'pos': out_meet[4 * k + 2],
                 'step': out_meet[4 * k + 3]} for k in range(out_nmeet.value)]
    realized = tuple(tuple(out_real[out_roff[i]:out_roff[i + 1]]) for i in range(m))
    positions = tuple(out_state[3 * i] for i in range(m))
    times = tuple(out_state[3 * i + 1] for i in range(m))
    fuels = tuple(out_state[3 * i + 2] for i in range(m))
    visited = tuple(frozenset(out_visit[out_voff[i]:out_voff[i + 1]]) for i in range(m))
    stock = {p: out_stock[p] for p in b.spots}
    return actions, meetings, realized, positions, times, fuels, visited, stock
