"""Step 3 (goal7 pkg-cpp2, 25/11/2026): run the stdin/stdout C++ helpers in-process instead of one subprocess per call.

install() wraps subprocess.run. A call [<helper binary>] with input= and capture_output=True, for a helper listed in
HELPERS whose binary name carries the sha256 prefix of its current source, runs the same source compiled as a shared
library (experiments/native/inproc_shim.cpp: main() renamed, std::cin/std::cout redirected to the input/output bytes).
Same flags as the helper binary plus -fPIC -shared -fvisibility=hidden. Output, return code and CalledProcessError
behave like subprocess.run. Everything else (g++ calls, other helpers, a busy library while another thread uses one,
load/compile failure) goes to the original subprocess.run. A timeout (wall guards on) runs the call in a thread and
raises TimeoutExpired when it is exceeded (the thread finishes in the background; later calls use subprocesses until
it does). HEXUDON_NATIVE_INPROC=0 disables everything.
"""
import collections
import ctypes
import hashlib
import os
import re
import subprocess
import threading
import time
from pathlib import Path

from . import buildprof

ROOT = Path(__file__).resolve().parents[1]
NATIVE = buildprof.src(ROOT, '')
SHIM = NATIVE / 'inproc_shim.cpp'
# binary name prefix -> (source, compile flags of the subprocess helper)
HELPERS = {
    'team-cover': ('team_cover.cpp', ['-std=c++17', '-O3', '-DNDEBUG']),
    'tanker-timeline': ('tanker_timeline.cpp', ['-std=c++17', '-O3']),
    'patrol-ils': ('patrol_ils.cpp', ['-std=c++17', '-O3', '-DNDEBUG']),
    'short-routes': ('short_routes.cpp', ['-std=c++17', '-O3', '-DNDEBUG']),
    'route-master': ('route_master.cpp', ['-std=c++17', '-O3', '-DNDEBUG']),
    'patrol-beam': ('patrol_beam.cpp', ['-std=c++17', '-O3', '-DNDEBUG']),
}
EXTRA = ['-fPIC', '-shared', '-fvisibility=hidden', '-Werror=return-type']
ENABLED = os.environ.get('HEXUDON_NATIVE_INPROC', '1') != '0'
_LIBS = {}  # prefix -> lib or None (failed)
_LOCK = threading.Lock()  # std::cin/std::cout are process-wide: one in-process helper call at a time
_ORIGINAL = None
STATS = {}


def _skip(text, i):
    """Index after a comment / string / char literal starting at i, or i when there is none."""
    if text.startswith('//', i):
        j = text.find('\n', i)
        return len(text) if j < 0 else j
    if text.startswith('/*', i):
        return text.index('*/', i + 2) + 2
    if text[i] in '"\'':
        quote, j = text[i], i + 1
        while text[j] != quote:
            j += 2 if text[j] == '\\' else 1
        return j + 1
    return i


def translation_unit(prefix):
    """Helper source with main() -> hx_helper_main() plus 'return 0;' before its closing brace, then the shim."""
    text = (NATIVE / HELPERS[prefix][0]).read_text()
    found = list(re.finditer(r'\bint\s+main\s*\(\s*\)\s*\{', text))
    if len(found) != 1:
        raise RuntimeError('expected exactly one int main()')
    start = found[0].end()
    depth, i = 1, start
    while depth:
        j = _skip(text, i)
        if j != i:
            i = j
            continue
        depth += {'{': 1, '}': -1}.get(text[i], 0)
        i += 1
    close = i - 1
    body = text[:found[0].start()] + 'int hx_helper_main() {' + text[start:close] + '\n    return 0;\n' + text[close:]
    return body + '\n// ---- inproc_shim.cpp ----\n' + SHIM.read_text()


def compile_flags(prefix):
    return [*HELPERS[prefix][1], *buildprof.EXTRA, *EXTRA]


def library_path(prefix):
    h = hashlib.sha256()
    for part in (translation_unit(prefix).encode(), ' '.join(compile_flags(prefix)).encode()):
        h.update(hashlib.sha256(part).digest())
    return buildprof.bindir(ROOT, 'next') / f'inproc-{prefix}-{h.hexdigest()[:16]}.so'


def build(prefix, output, runner=None):
    """Compile helper 'prefix' to the shared library 'output' (g++ reads the translation unit on stdin)."""
    (runner or _ORIGINAL or subprocess.run)(['g++', *compile_flags(prefix), '-x', 'c++', '-', '-o', str(output)],
                                            input=translation_unit(prefix).encode(), check=True, capture_output=True)


def _load(prefix):
    if prefix in _LIBS:
        return _LIBS[prefix]
    lib = None
    try:
        path = library_path(prefix)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name(path.name + f'.building-{os.getpid()}')
            build(prefix, temporary)
            temporary.replace(path)
        lib = ctypes.CDLL(str(path))
        lib.hx_run.argtypes = [ctypes.c_char_p, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p),
                               ctypes.POINTER(ctypes.c_long)]
        lib.hx_run.restype = ctypes.c_int
        lib.hx_free.argtypes = [ctypes.c_void_p]
        lib.hx_free.restype = None
    except Exception:
        lib = None
    _LIBS[prefix] = lib
    return lib


_DIGEST_OK = {}


def helper_of(args):
    """Prefix of a supported helper binary whose name matches its current source, else None."""
    if not isinstance(args, (list, tuple)) or len(args) != 1:
        return None
    name = os.path.basename(str(args[0]))
    prefix, _, digest = name.rpartition('-')
    if prefix not in HELPERS or len(digest) != 16:
        return None
    key = prefix, digest
    if key not in _DIGEST_OK:
        try:
            _DIGEST_OK[key] = hashlib.sha256((NATIVE / HELPERS[prefix][0]).read_bytes()).hexdigest()[:16] == digest
        except OSError:
            _DIGEST_OK[key] = False
    return prefix if _DIGEST_OK[key] else None


def call(prefix, data):
    """Run helper 'prefix' on input bytes; returns (returncode, stdout bytes). The caller holds _LOCK."""
    lib = _LIBS[prefix]
    out, size = ctypes.c_void_p(), ctypes.c_long()
    code = lib.hx_run(data, len(data), ctypes.byref(out), ctypes.byref(size))
    try:
        result = ctypes.string_at(out, size.value) if out.value else b''
    finally:
        if out.value:
            lib.hx_free(out)
    return code, result


def _count(args, kwargs):
    """step 4 (pkg-wb): count every helper call with input (in-process or subprocess) and its input size."""
    data = kwargs.get('input')
    if data is None or not isinstance(args, (list, tuple)) or len(args) != 1:
        return
    name = os.path.basename(str(args[0])).rpartition('-')[0] or os.path.basename(str(args[0]))
    from . import workclock
    workclock.add('h:' + name)
    workclock.add('hb:' + name, len(data))
    try:
        text = data if isinstance(data, str) else data.decode('ascii', 'replace')
        first, _, rest = text.partition('\n')
        t = first.split()
        x = [int(v) for v in t[1:]] if t and t[0] in ('solve', 'evaluate') else [int(v) for v in t]
    except ValueError:
        return
    # helper work parameters (the C++ search limits and sizes in the request header), counted per call
    if name == 'team-cover' and len(x) >= 5:
        if t[0] == 'evaluate':
            fleets = max(1, rest.count('\n') - 2 - x[1])  # rows after the network block and the cells row (approx.)
            workclock.add('tc:eval_fleets', fleets)
            workclock.add('tc:eval_fleet_nodes', fleets * x[4])
            workclock.add('tc:eval_fleet_states', fleets * x[3])
        else:
            workclock.add('tc:solve_states', x[3])
            workclock.add('tc:solve_nodes', x[4])
            workclock.add('tc:solve_pts_steps', x[1] * x[2])
    elif name == 'short-routes' and len(x) >= 7:
        workclock.add('sr:work', x[6])
        workclock.add('sr:pts_steps', x[1] * x[2])
    elif name == 'route-master' and len(x) >= 6:
        workclock.add('rm:nodes', x[4])
        workclock.add('rm:work', x[5])
    elif name == 'orienteer-paths' and len(x) >= 5:
        workclock.add('op:nodes', x[4])
        workclock.add('op:n_steps', x[0] * x[1])
    elif name == 'patrol-beam' and len(x) >= 6:
        workclock.add('pb:work', x[5])
        workclock.add('pb:width_n', x[3] * x[0])
    elif name == 'tanker-timeline' and len(x) >= 6:
        workclock.add('tt:grid_steps', x[0] * x[1])
        workclock.add('tt:contacts_steps', x[5] * x[1])
    elif name == 'patrol-ils' and len(x) >= 4:
        workclock.add('pi:iter_pts', x[3] * x[0])


_HLOG = os.environ.get('HEXUDON_HELPER_LOG')
_HLOG_FD = None


def _run_logged(*popenargs, **kwargs):
    """Stage 0 (p3hc): with HEXUDON_HELPER_LOG=<file>, append one JSON line per helper call (diagnostics only)."""
    global _HLOG_FD
    if not _HLOG:
        return _run(*popenargs, **kwargs)
    import json
    import sys
    import time
    args = popenargs[0] if popenargs else kwargs.get('args')
    data = kwargs.get('input')
    before = sum(STATS.values())
    w0, c0 = time.perf_counter(), time.thread_time()
    try:
        return _run(*popenargs, **kwargs)
    finally:
        w1, c1 = time.perf_counter(), time.thread_time()
        if isinstance(args, (list, tuple)) and len(args) == 1 and data is not None:
            raw = data if isinstance(data, bytes) else str(data).encode()
            row = {'pid': os.getpid(), 'seed': (sys.argv[sys.argv.index('--seed') + 1] if '--seed' in sys.argv else None),
                   'key': os.environ.get('HEXUDON_P2_KEY'), 'scale': os.environ.get('HEXUDON_WB_SCALE'),
                   'helper': os.path.basename(str(args[0])), 'sha': hashlib.sha256(raw).hexdigest()[:16],
                   'bytes': len(raw), 'wall': round(w1 - w0, 6), 'cpu': round(c1 - c0, 6),
                   'inproc': sum(STATS.values()) > before}
            if _HLOG_FD is None:
                _HLOG_FD = os.open(_HLOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
            os.write(_HLOG_FD, (json.dumps(row) + '\n').encode())


# ---- Stage 2 (p3hd): content-addressed memo of pure helper calls -------------------------------------------------------
# Every helper (in-process or subprocess, incl. orienteer-paths) is a pure function of its stdin. Key = helper binary name
# (source digest) + input sha256 + text flag. Level 1: per-process LRU; level 2: HEXUDON_MEMO_DIR (one directory per P3 day,
# created and removed by p3_wrapper; shared by the candidate/rollout processes). _count() runs before the lookup, so work
# units are identical with or without the memo. Only returncode 0 with empty stderr is stored. HEXUDON_MEMO=0 disables,
# HEXUDON_MEMO_VERIFY=1 recomputes every hit and compares (mismatch -> RuntimeError + HEXUDON_P3C_VERIFY_LOG line).
_MEMO_ON = os.environ.get('HEXUDON_MEMO', '1') != '0'
_MEMO_VERIFY = os.environ.get('HEXUDON_MEMO_VERIFY') == '1'
_MEMO_CAP = int(os.environ.get('HEXUDON_MEMO_LRU_MB', '256')) << 20
_MEMO_ENTRY_MAX = 16 << 20
_MEMO_SHARED_CAP = int(os.environ.get('HEXUDON_MEMO_SHARED_MB', '512')) << 20
_MEMO_LRU = collections.OrderedDict()
_MEMO_BYTES = 0
_MEMO_SHARED_WRITTEN = 0
MEMO_STATS = {'local': 0, 'shared': 0, 'miss': 0, 'skip': 0, 'cpu_saved': 0.0, 'verified': 0}
_MEMO_COST = {}  # key -> cpu seconds of the first computation (diagnostics only)
_MEMO_HELPERS = frozenset(HELPERS) | {'orienteer-paths'}
_MEMO_PROFILE = os.environ.get('HEXUDON_BUILD', 'base')


def _memo_key(popenargs, kwargs):
    """-> (key string, text flag, data bytes) or None when the call is not memoisable."""
    if not _MEMO_ON or len(popenargs) != 1 or not set(kwargs) <= {'input', 'text', 'capture_output', 'check', 'timeout'}:
        return None
    args = popenargs[0]
    if (not isinstance(args, (list, tuple)) or len(args) != 1 or not kwargs.get('capture_output')
            or kwargs.get('input') is None):
        return None
    name = os.path.basename(str(args[0]))
    prefix, _, digest = name.rpartition('-')
    if prefix not in _MEMO_HELPERS or len(digest) != 16:
        return None
    text = bool(kwargs.get('text'))
    data = kwargs['input'].encode() if text else bytes(kwargs['input'])
    return f'{name}-{"t" if text else "b"}-{hashlib.sha256(data).hexdigest()}', text


def _memo_shared_path(key):
    directory = os.environ.get('HEXUDON_MEMO_DIR')
    return os.path.join(directory, key) if directory else None


def _memo_shared_get(key):
    path = _memo_shared_path(key)
    if path is None:
        return None
    try:
        with open(path, 'rb') as handle:
            blob = handle.read()
    except OSError:
        return None
    if len(blob) < 40:
        return None
    size, check, payload = int.from_bytes(blob[:8], 'little'), blob[8:40], blob[40:]
    if size != len(payload) or hashlib.sha256(payload).digest() != check:
        return None
    return payload


def _memo_shared_put(key, payload):
    global _MEMO_SHARED_WRITTEN
    path = _memo_shared_path(key)
    if path is None or len(payload) > _MEMO_ENTRY_MAX or _MEMO_SHARED_WRITTEN > _MEMO_SHARED_CAP:
        return
    try:
        if os.path.exists(path):
            return
        temporary = f'{path}.tmp{os.getpid()}-{threading.get_ident()}'
        with open(temporary, 'wb') as handle:
            handle.write(len(payload).to_bytes(8, 'little') + hashlib.sha256(payload).digest() + payload)
        os.replace(temporary, path)
        _MEMO_SHARED_WRITTEN += len(payload) + 40
    except OSError:
        pass


def _memo_local_put(key, payload):
    global _MEMO_BYTES
    if len(payload) > _MEMO_ENTRY_MAX:
        return
    with _MEMO_MUTEX:
        if key in _MEMO_LRU:
            return
        _MEMO_LRU[key] = payload
        _MEMO_BYTES += len(payload)
        while _MEMO_BYTES > _MEMO_CAP and _MEMO_LRU:
            _, old = _MEMO_LRU.popitem(last=False)
            _MEMO_BYTES -= len(old)


_MEMO_MUTEX = threading.Lock()
_MEMO_LOG = os.environ.get('HEXUDON_MEMO_STATS')
_MEMO_DUMP = os.environ.get('HEXUDON_HELPER_DUMP')
if _MEMO_DUMP:
    os.makedirs(_MEMO_DUMP, exist_ok=True)


def _memo_after_fork():
    global _MEMO_MUTEX
    _MEMO_MUTEX = threading.Lock()


if hasattr(os, 'register_at_fork'):
    os.register_at_fork(after_in_child=_memo_after_fork)


def _memo_log(kind, key, cost=0.0):
    """Diagnostics only: HEXUDON_MEMO_STATS=<file> appends one line per memoised helper call."""
    if _MEMO_LOG:
        fd = os.open(_MEMO_LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
        try:
            os.write(fd, f'{os.getpid()} {kind} {key.rpartition("-")[0]} {key[-8:]} {cost:.6f}\n'.encode())
        finally:
            os.close(fd)


def _memo_pack(result, text):
    """stdout and stderr of a successful call as one blob (None when a universal-newline translation could differ)."""
    out, err = result.stdout, result.stderr
    if text:
        if '\r' in out or '\r' in err:
            return None
        out, err = out.encode(), err.encode()
    return len(out).to_bytes(8, 'little') + out + err


def _memo_result(popenargs, kwargs, text, payload):
    args = popenargs[0]
    size = int.from_bytes(payload[:8], 'little')
    out, err = payload[8:8 + size], payload[8 + size:]
    return subprocess.CompletedProcess(args, 0, out.decode() if text else out, err.decode() if text else err)


TIMING_DIR = os.environ.get('HEXUDON_HELPER_TIMING')
TIMES = {}  # helper -> [calls, seconds, input bytes, in-process calls]


def dump_timing():
    """HEXUDON_HELPER_TIMING=dir: per-process helper call counts and seconds (profiling only)."""
    if TIMING_DIR and TIMES:
        import json
        os.makedirs(TIMING_DIR, exist_ok=True)
        with open(os.path.join(TIMING_DIR, f'{os.getpid()}.json'), 'w') as f:
            json.dump(TIMES, f)


def run(*popenargs, **kwargs):
    if not TIMING_DIR:
        return _run_logged(*popenargs, **kwargs)
    import time
    args = popenargs[0] if popenargs else kwargs.get('args')
    name = os.path.basename(str(args[0])).rpartition('-')[0] if isinstance(args, (list, tuple)) and args else 'other'
    before = STATS.get(helper_of(args) or '', 0)
    t = time.perf_counter()
    try:
        return _run_logged(*popenargs, **kwargs)
    finally:
        row = TIMES.setdefault(name, [0, 0.0, 0, 0])
        row[0] += 1
        row[1] += time.perf_counter() - t
        data = kwargs.get('input')
        row[2] += len(data) if data is not None else 0
        row[3] += int(STATS.get(helper_of(args) or '', 0) > before)


def _run(*popenargs, **kwargs):
    args = popenargs[0] if popenargs else kwargs.get('args')
    _count(args, kwargs)
    memo = _memo_key(popenargs, kwargs)
    if memo is None:
        MEMO_STATS['skip'] += 1
        return _dispatch(*popenargs, **kwargs)
    key, text = memo
    hit = None
    with _MEMO_MUTEX:
        payload = _MEMO_LRU.get(key)
        if payload is not None:
            _MEMO_LRU.move_to_end(key)
    if payload is not None:
        hit = 'local'
    else:
        payload = _memo_shared_get(key)
        if payload is not None:
            hit = 'shared'
            _memo_local_put(key, payload)
    if hit:
        MEMO_STATS[hit] += 1
        MEMO_STATS['cpu_saved'] += _MEMO_COST.get(key, 0.0)
        _memo_log(hit, key, _MEMO_COST.get(key, 0.0))
        if _MEMO_VERIFY:
            fresh = _dispatch(*popenargs, **kwargs)
            expect = _memo_pack(fresh, text)
            MEMO_STATS['verified'] += 1
            if expect != payload or fresh.returncode != 0:
                log = os.environ.get('HEXUDON_P3C_VERIFY_LOG')
                if log:
                    with open(log, 'a') as handle:
                        handle.write(f'MEMO MISMATCH {key} hit={hit}\n')
                raise RuntimeError(f'helper memo mismatch {key}')
        return _memo_result(popenargs, kwargs, text, payload)
    MEMO_STATS['miss'] += 1
    c0 = time.perf_counter()
    result = _dispatch(*popenargs, **kwargs)
    cost = time.perf_counter() - c0
    if result.returncode == 0:
        stdout = _memo_pack(result, text)
        if stdout is None:
            return result
        if _MEMO_DUMP:  # diagnostics only: T0 corpus (helper stdin / stdout pairs)
            raw = kwargs['input'].encode() if text else bytes(kwargs['input'])
            stem = os.path.join(_MEMO_DUMP, key.rsplit('-', 1)[0].rsplit('-', 1)[0] + '-' + key.rsplit('-', 1)[1][:16])
            if not os.path.exists(stem + '.in'):
                for suffix, blob in (('.out', stdout[8:8 + int.from_bytes(stdout[:8], 'little')]), ('.in', raw)):
                    with open(stem + suffix + f'.tmp{os.getpid()}', 'wb') as handle:
                        handle.write(blob)
                    os.replace(stem + suffix + f'.tmp{os.getpid()}', stem + suffix)
        _MEMO_COST[key] = cost
        _memo_log('miss', key, cost)
        _memo_local_put(key, stdout)
        _memo_shared_put(key, stdout)
    return result


def _dispatch(*popenargs, **kwargs):
    original = _ORIGINAL
    args = popenargs[0] if popenargs else kwargs.get('args')
    allowed = {'input', 'text', 'capture_output', 'check', 'timeout'}
    prefix = helper_of(args) if ENABLED and len(popenargs) == 1 and set(kwargs) <= allowed else None
    if (prefix is None or not kwargs.get('capture_output') or kwargs.get('input') is None
            or _load(prefix) is None or not _LOCK.acquire(blocking=False)):
        return original(*popenargs, **kwargs)
    text = bool(kwargs.get('text'))
    data = kwargs['input'].encode() if text else bytes(kwargs['input'])
    timeout = kwargs.get('timeout')
    STATS[prefix] = STATS.get(prefix, 0) + 1
    if timeout is None:
        try:
            code, out = call(prefix, data)
        finally:
            _LOCK.release()
    else:
        box = {}

        def work():
            try:
                box['result'] = call(prefix, data)
            finally:
                _LOCK.release()
        worker = threading.Thread(target=work, daemon=True)
        worker.start()
        worker.join(timeout)
        if worker.is_alive():
            raise subprocess.TimeoutExpired(args, timeout)
        if 'result' not in box:
            return original(*popenargs, **kwargs)
        code, out = box['result']
    stdout = out.decode().replace('\r\n', '\n') if text else out
    completed = subprocess.CompletedProcess(args, code, stdout, '' if text else b'')
    if kwargs.get('check') and code:
        raise subprocess.CalledProcessError(code, args, stdout, completed.stderr)
    return completed


def install():
    """Wrap subprocess.run once (idempotent)."""
    global _ORIGINAL
    if not ENABLED or _ORIGINAL is not None:
        return
    _ORIGINAL = subprocess.run
    subprocess.run = run
