"""Native weighted shortest paths for offline trajectory search."""
from __future__ import annotations
from . import buildprof

from collections import OrderedDict
import ctypes
import hashlib
import os
from pathlib import Path
import subprocess

from .models import Terrain
from .routing import Route

_KERNEL = None
_TOPOLOGY = OrderedDict()


def ensure_native():
    root = Path(__file__).resolve().parents[1]
    source = buildprof.src(root, 'metric_paths.cpp')
    digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
    binary = buildprof.bindir(root, 'next') / f'metric-paths-{digest}.so'
    binary.parent.mkdir(parents=True, exist_ok=True)
    if not binary.exists():
        temporary = binary.with_name(binary.name + f'.building-{os.getpid()}')
        subprocess.run(['g++', '-std=c++17', '-O3', *buildprof.EXTRA, '-fPIC', '-shared', str(source),
                        '-o', str(temporary)], check=True, capture_output=True)
        temporary.replace(binary)
    return binary


def kernel():
    global _KERNEL
    if _KERNEL is None:
        library = ctypes.CDLL(str(ensure_native()))
        _KERNEL = library.metric_tree
        _KERNEL.argtypes = [ctypes.c_int, ctypes.c_int] + [ctypes.POINTER(ctypes.c_int)] * 8
        _KERNEL.restype = None
    return _KERNEL


def topology(board):
    key = board.width, board.height, tuple(board.cells)
    if key in _TOPOLOGY:
        _TOPOLOGY.move_to_end(key)
        return _TOPOLOGY[key]
    neighbors = [-1] * (6 * len(board.cells))
    for pos, terrain in enumerate(board.cells):
        if terrain != Terrain.POND:
            for direction, dest in board.neighbors(pos):
                neighbors[6 * pos + direction] = dest
    result = _TOPOLOGY[key] = (ctypes.c_int * len(neighbors))(*neighbors)
    if len(_TOPOLOGY) > 8:
        _TOPOLOGY.popitem(last=False)
    return result


class NativeMetric:
    def __init__(self, board, roads, tolls):
        if any(not 0 <= value <= 2**31 - 1 for value in tolls.values()):
            raise ValueError('Native road tolls must fit a nonnegative signed int')
        self.array = ctypes.c_int * len(board.cells)
        self.neighbors = topology(board)
        costs = [(0, 0) if terrain == Terrain.POND else board.costs(pos, roads)
                 for pos, terrain in enumerate(board.cells)]
        self.time = self.array(*(time for time, _ in costs))
        self.fuel = self.array(*(fuel for _, fuel in costs))
        self.toll = self.array(*(tolls.get(pos, 0) for pos in range(len(costs))))
        self.trees = {}
        self.routes = {}
        self.solve = kernel()

    def route(self, source, target):
        if not 0 <= source < len(self.time) or not 0 <= target < len(self.time):
            raise ValueError('Route endpoints must be board cells')
        key = source, target
        if key in self.routes:
            return self.routes[key]
        if source not in self.trees:
            tree = tuple(self.array() for _ in range(4))
            self.solve(len(self.time), source, self.neighbors, self.time, self.fuel, self.toll, *tree)
            self.trees[source] = tree
        times, fuels, previous, directions = self.trees[source]
        if times[target] < 0:
            self.routes[key] = None
            return None
        pos, cells, commands = target, [target], []
        while pos != source:
            commands.append(directions[pos])
            pos = previous[pos]
            cells.append(pos)
        result = Route(tuple(reversed(commands)), tuple(reversed(cells)), times[target], fuels[target])
        self.routes[key] = result
        return result
