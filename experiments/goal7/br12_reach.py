"""Tanker-reach structure of each team (Maini et al. 2018 coverage test, measured on replays).

For sampled frames, a patrol is 'in reach' when the fuel needed to drive from its cell to the tanker's cell
(fuel-cheapest route on that day's roads) is at most its current fuel. Reports per team: share of sampled patrol
frames out of reach, median fuel-distance patrol->tanker at day end, and share of patrols ending the day out of reach.
Usage: python experiments/goal7/br12_reach.py <map label>[,<label>...]
"""
import statistics
import sys
sys.path.insert(0, 'experiments/goal7')
sys.path.insert(0, 'experiments/goal7/pvp-workspace')
from br12_replay import load  # noqa: E402
from hexudon.models import road_statuses  # noqa: E402
from hexudon.routing import Router  # noqa: E402


def fuel_to(router, source, target, memo):
    key = source, target
    if key not in memo:
        route = router.route(source, target, economy=True)
        memo[key] = route.fuel if route else 10**6
    return memo[key]


for label in sys.argv[1].split(','):
    print('==', label)
    for team in ['huy', 'vu', 'ban', 'kiet', 'luc']:
        config, board, days, rows = load(label, team)
        out = total = end_out = ends = 0
        end_dist = []
        for day, row in zip(days, rows):
            router, memo = Router(board, road_statuses(day)), {}
            frames = row['frames']
            for k, frame in enumerate(frames):
                last = k == len(frames) - 1
                if k % 5 and not last:
                    continue
                tankers = [a['cell'] for a in frame['agents'] if a['type'] == 'refuel']
                for a in frame['agents']:
                    if a['type'] != 'patrol':
                        continue
                    need = min(fuel_to(router, a['cell'], t, memo) for t in tankers)
                    total += 1
                    out += need > a['fuel']
                    if last:
                        ends += 1
                        end_out += need > a['fuel']
                        end_dist.append(need)
        print(f'  {team:4} out-of-reach frames {out/total:5.1%}  end-of-day out-of-reach {end_out}/{ends}'
              f'  median end fuel-distance {statistics.median(end_dist)}  fuel limit {board.fuel_limit}')
