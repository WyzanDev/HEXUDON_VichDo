"""Map features for BR12 / nine-map PvP cases (generalization analysis).

Usage: python experiments/goal7/br12_mapfeatures.py <case.json> [...]
Prints per case: players, patrols, tankers, fuel limit, mean/max day steps, fuel/day ratio, stalls, brands,
rare brands (one stall), cells, road share, mountain share, mean live road level of day 0..9 (from rows[].roads).
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'goal7/pvp-workspace'
sys.path.insert(0, str(ROOT))
from hexudon.models import Board, Terrain  # noqa: E402


def features(path):
    case = json.loads(Path(path).read_text())
    b = Board.from_json(case['config'])
    roles = case['roles']
    pat = sum(1 for r in roles if r in (0, 'patrol'))
    tank = len(roles) - pat
    brands = {}
    for s in b.spots.values():
        brands.setdefault(s.brand, []).append(s)
    cells = [c for c in b.cells if c != Terrain.POND]
    road = sum(c == Terrain.ROAD for c in cells) / len(cells)
    mount = sum(c == Terrain.MOUNTAIN for c in cells) / len(cells)
    jam = [sum(r['roads'].values()) / max(1, len(r['roads'])) for r in case['rows']]
    steps = b.day_steps
    return dict(label=Path(path).stem, players=b.players, patrols=pat, tankers=tank, fuel=b.fuel_limit,
                steps_mean=sum(steps) / len(steps), steps_max=max(steps),
                fuel_ratio=round(b.fuel_limit / max(steps), 2), stalls=len(b.spots), brands=len(brands),
                rare=sum(len(v) == 1 for v in brands.values()), cells=len(cells), road=round(road, 2),
                mountain=round(mount, 2), jam=round(sum(jam) / len(jam), 2),
                stock=round(sum(s.stocks for s in b.spots.values()) / len(b.spots), 1))


if __name__ == '__main__':
    rows = [features(p) for p in sys.argv[1:]]
    keys = list(rows[0])
    print(' '.join(f'{k[:9]:>9}' for k in keys))
    for r in rows:
        print(' '.join(f'{str(r[k])[-9:]:>9}' for k in keys))
