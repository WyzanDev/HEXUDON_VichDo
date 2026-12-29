"""Optional C++ acceleration with unchanged Python RNG and search decisions."""
from __future__ import annotations
from . import buildprof

import hashlib
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sysconfig

_MODULE = None
_BINARY = None


def ensure_native():
    global _MODULE, _BINARY
    if _MODULE is not None:
        return _BINARY
    root = Path(__file__).resolve().parents[1]
    source = buildprof.src(root, 'search_accel.cpp')
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    suffix = sysconfig.get_config_var('EXT_SUFFIX')
    folder = buildprof.bindir(root, 'next')
    folder.mkdir(parents=True,exist_ok=True)
    binary = folder/('_hexudon_search-'+digest[:16]+suffix)
    if not binary.exists():
        compiler = shutil.which('g++')
        if not compiler:
            raise RuntimeError('g++ is required for native search acceleration')
        include = sysconfig.get_paths()['include']
        if not (Path(include)/'Python.h').exists():
            raise RuntimeError('CPython development headers are required for native search acceleration')
        temporary = folder/(binary.name+f'.building-{os.getpid()}')
        subprocess.run([compiler,'-std=c++17','-O3', *buildprof.EXTRA,'-DNDEBUG','-ffp-contract=off','-fPIC','-shared',
                        '-I'+include,str(source),'-o',str(temporary)],check=True,capture_output=True,text=True)
        temporary.replace(binary)
    spec = importlib.util.spec_from_file_location('_hexudon_search',binary)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _MODULE, _BINARY = module,binary
    return binary


class NativeSearch:
    def __init__(self,decoder):
        ensure_native()
        positions = sorted(set(decoder.board.spots)|{a.pos for a in decoder.agents})
        indexes = {p:i for i,p in enumerate(positions)}
        times = []
        for source in positions:
            # The native repair only needs scalar costs. Reuse Dijkstra labels
            # directly instead of constructing every geometric Route eagerly.
            decoder.router.route(source, source)
            cached = getattr(decoder.router, 'cache', {}).get((source, False))
            if cached is not None:
                distances = cached[0]
                if any(target not in distances for target in positions):
                    raise ValueError('Native repair requires connected relevant locations')
                times.extend(distances[target][0] for target in positions)
                continue
            for target in positions:
                route = decoder.router.route(source,target)
                if route is None:
                    raise ValueError('Native repair requires connected relevant locations')
                times.append(route.time)
        brands = [decoder.board.spots[p].brand if p in decoder.board.spots else -1 for p in positions]
        stocks = [decoder.board.spots[p].stocks if p in decoder.board.spots else 0 for p in positions]
        self.capsule = _MODULE.create(positions,times,[indexes[a.pos] for a in decoder.agents],
                                      decoder.patrols,brands,stocks,decoder.steps)
        self.binary = _BINARY.name
        self.calls = 0

    def repair(self,rows,remaining):
        self.calls += 1
        return _MODULE.repair(self.capsule,rows,remaining)
