"""Deterministic, independent synthetic benchmark boards (no private inputs)."""
import json
import random
from pathlib import Path

OUT = Path(__file__).resolve().parent / 'datasets'


def rdv():
    return dict(daySteps=[40, 40, 36, 30], daySeconds=[30] * 4,
                map=dict(height=12, width=12, cells=[[int(r == 6)] * 12 for r in range(12)]),
                spots=[dict(pos=p, brand=b, stocks=2) for p, b in zip(
                    [13, 25, 37, 49, 61, 73, 85, 97], [0, 1, 2, 3, 0, 1, 2, 3])],
                fuelLimits=6, busyThreshold=5, jammedThreshold=9, players=1,
                teams=[dict(team_id='synthetic', agents=[0, 1, 2, 3])])


def board(seed, *, fuel, days, steps, road_mode, brands, agents, clustered=False):
    rng = random.Random(seed)
    n = 32
    cells = [[int((r % 7 == 3 or c % 9 == 4) if road_mode == 'grid' else
                   (r in (13, 14) or c == 16) if road_mode == 'bottleneck' else False)
              for c in range(n)] for r in range(n)]
    starts = [n + i * 2 + 1 for i in range(agents)]
    pool = [i for i in range(n*n) if cells[i//n][i%n] == 0 and i not in starts]
    if clustered:
        clusters = [(3, 24), (26, 4), (26, 24), (5, 5)]
        pool = [i for i in pool if min(abs(i//n-r)+abs(i%n-c) for r,c in clusters) <= 5]
    locations = rng.sample(pool, 32)
    spots = [dict(pos=p, brand=i % brands, stocks=rng.randint(1, 3)) for i, p in enumerate(locations)]
    return dict(daySteps=steps if isinstance(steps, list) else [steps]*days,
                daySeconds=[30]*days, map=dict(height=n, width=n, cells=cells), spots=spots,
                fuelLimits=fuel, busyThreshold=4, jammedThreshold=8, players=1,
                teams=[dict(team_id='synthetic', agents=starts)])


def main():
    cases = {'rdv-regression': rdv(),
             'open-grid': board(101, fuel=100, days=5, steps=100, road_mode='none', brands=32, agents=6),
             'road-grid': board(102, fuel=70, days=5, steps=100, road_mode='grid', brands=24, agents=6),
             'low-fuel': board(103, fuel=24, days=5, steps=100, road_mode='grid', brands=16, agents=6),
             'clustered': board(104, fuel=60, days=6, steps=90, road_mode='bottleneck', brands=20, agents=8, clustered=True),
             'variable-days': board(105, fuel=45, days=5, steps=[70,120,45,110,80], road_mode='grid', brands=32, agents=8)}
    OUT.mkdir(parents=True, exist_ok=True)
    for name, q in cases.items():
        (OUT / f'{name}.json').write_text(json.dumps(q, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
