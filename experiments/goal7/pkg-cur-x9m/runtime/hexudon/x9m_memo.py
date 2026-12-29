"""x9m: bounded per-process content memo (byte-capped LRU), safe under threads and fork.

Entries are pure functions of their key (callers key on the exact kernel inputs). Each memo is private to its process:
a forked child starts with a copy of the parent's entries (valid, content keyed) and then diverges. The lock is
recreated in the child after fork (a fork can happen while another thread holds it).
"""
import os
import threading
from collections import OrderedDict

_MB = int(os.environ.get('HEXUDON_X9M_MB', '32')) << 20
_ALL = []
_STATS = os.environ.get('HEXUDON_X9M_STATS')  # diagnostics only: per-process hit counters appended to this file


class ByteLRU:
    def __init__(self, cap=None, name='memo'):
        self.name = name
        self.cap = _MB if cap is None else cap
        self.d = OrderedDict()
        self.bytes = 0
        self.lock = threading.Lock()
        self.hits = self.misses = self.evicted = 0
        _ALL.append(self)

    def get(self, key):
        with self.lock:
            found = self.d.get(key)
            if found is None:
                self.misses += 1
                return None
            self.d.move_to_end(key)
            self.hits += 1
            if _STATS and self.hits % 256 == 0:
                self._log()
            return found[0]

    def _log(self):
        import json
        with open(_STATS, 'a') as handle:  # cumulative per process; aggregate = last line per (pid, name)
            handle.write(json.dumps({'pid': os.getpid(), 'name': self.name, 'hits': self.hits, 'misses': self.misses,
                                     'evicted': self.evicted, 'bytes': self.bytes, 'n': len(self.d)}) + '\n')

    def put(self, key, value, size):
        if size > self.cap // 4:
            return
        with self.lock:
            old = self.d.pop(key, None)
            if old is not None:
                self.bytes -= old[1]
            if _STATS and self.misses % 256 == 0:
                self._log()
            self.d[key] = (value, size)
            self.bytes += size
            while self.bytes > self.cap and self.d:
                _, (_, s) = self.d.popitem(last=False)
                self.bytes -= s
                self.evicted += 1


def _after_fork():
    for m in _ALL:
        m.lock = threading.Lock()


os.register_at_fork(after_in_child=_after_fork)
