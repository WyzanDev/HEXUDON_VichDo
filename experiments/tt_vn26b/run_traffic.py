"""Pair the original TT package with the traffic-only wrapper. Keep prior runs reproducible."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'tt_vn26'))
import bench
import compatible


def configure(entry, files):
    original = bench.source_record
    def record(names):
        return {**original(names), **{str(p.relative_to(bench.ROOT)): bench.sha(p)
                                     for p in [Path(__file__).resolve(), HERE / 'traffic.py', *files]}}
    bench.source_record = record
    bench.ARMS['new'] = entry


if __name__ == '__main__':
    configure(HERE / 'traffic.py', [])
    compatible.run()
