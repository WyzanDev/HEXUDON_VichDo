"""Run/verify bench.py with the shop name compatibility fix for M13-G1."""
from pathlib import Path

import bench


def normalize(name, cfg):
    if name != 'M13-G1':
        return cfg
    spots = []
    for spot in cfg['spots']:
        bench.require(set(spot) == {'pos', 'stocks', 'brand', 'name'}, (name, 'unexpected spot'))
        spots.append({k: v for k, v in spot.items() if k != 'name'})
    return dict(cfg, spots=spots)


def run():
    solve = bench.solve
    source = bench.source_record

    def solve_compatible(path, arm, name, cfg, day_data, past):
        return solve(path, arm, name, normalize(name, cfg), day_data, past)

    def sources(names):
        path = Path(__file__).resolve()
        return {**source(names), str(path.relative_to(bench.ROOT)): bench.sha(path)}

    bench.solve = solve_compatible
    bench.source_record = sources
    bench.main()


if __name__ == '__main__':
    run()
