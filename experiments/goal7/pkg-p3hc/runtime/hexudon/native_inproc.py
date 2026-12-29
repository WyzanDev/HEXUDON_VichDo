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
import ctypes
import hashlib
import os
import re
import subprocess
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / 'experiments/native'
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
    return [*HELPERS[prefix][1], *EXTRA]


def library_path(prefix):
    h = hashlib.sha256()
    for part in (translation_unit(prefix).encode(), ' '.join(compile_flags(prefix)).encode()):
        h.update(hashlib.sha256(part).digest())
    return ROOT / 'artifacts/research-next/bin' / f'inproc-{prefix}-{h.hexdigest()[:16]}.so'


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


def run(*popenargs, **kwargs):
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


def _run(*popenargs, **kwargs):
    original = _ORIGINAL
    args = popenargs[0] if popenargs else kwargs.get('args')
    _count(args, kwargs)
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
