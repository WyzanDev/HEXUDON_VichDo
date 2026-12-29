"""Manipulation check for H-A: tanker-reach share and end-of-day fuel of harness results.

Usage: python experiments/goal7/br12_reach_eval.py <result.json> [...]
Replays each day of a pvp_eval result with frame capture and reports the share of sampled patrol frames (every 5
steps plus day end) that cannot drive back to a tanker on their own fuel, patrol-days starting stranded
(fuel <= 2 away from a tanker) and mean end-of-day patrol fuel share.
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments/goal7/pvp-workspace'))
from hexudon.models import Agent, Board, Kind  # noqa: E402
from hexudon.routing import Router  # noqa: E402
from hexudon.simulator import simulate_day  # noqa: E402


def check(path):
    data = json.loads(Path(path).read_text())
    case = json.loads(Path(data['manifest'].get('case_path', '')).read_text()) if data['manifest'].get(
        'case_path') else None
    label = Path(path).name.rsplit('-', 1)[0]
    case = case or json.loads((ROOT / 'artifacts/br12-20261116/inputs' / f'{label}.json').read_text())
    board = Board.from_json(case['config'])
    out = total = stranded = 0
    end_share = []
    for row in data['rows']:
        roads = {int(k): v for k, v in row['roads'].items()}
        agents = [Agent(**a) for a in row['start_agents']]
        tanks = {a.pos for a in agents if a.kind == Kind.REFUEL}
        stranded += sum(a.kind == Kind.PATROL and a.fuel <= 2 and a.pos not in tanks for a in agents)
        result = simulate_day(board, agents, roads, row['actions'], board.day_steps[row['day']], capture=True)
        router, memo = Router(board, roads), {}
        for k, frame in enumerate(result.frames):
            if k % 5 and k != len(result.frames) - 1:
                continue
            tankers = [a['cell'] for a in frame['agents'] if a['type'] == 'refuel']
            for a in frame['agents']:
                if a['type'] != 'patrol':
                    continue
                need = []
                for t in tankers:
                    if (a['cell'], t) not in memo:
                        r = router.route(a['cell'], t, economy=True)
                        memo[a['cell'], t] = r.fuel if r else 10**6
                    need.append(memo[a['cell'], t])
                total += 1
                out += min(need) > a['fuel']
        end_share += [a.fuel / board.fuel_limit for a in result.agents if a.kind == Kind.PATROL]
    return label, out / total, stranded, sum(end_share) / len(end_share), data['score']


if __name__ == '__main__':
    for p in sys.argv[1:]:
        label, share, stranded, fuel, score = check(p)
        print(f'{label:50} {Path(p).stem.rsplit("-", 1)[1]:8} out-of-reach {share:5.1%} stranded-days {stranded:2} '
              f'end-fuel {fuel:4.0%} score {score}')
