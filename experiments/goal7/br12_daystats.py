"""Per-day mechanism stats for paired harness results (BR12 station-loss diagnosis).

Usage: python experiments/goal7/br12_daystats.py <map-key> <armA> <armB> [seed-suffix ...]
Reads artifacts/br12-20261116/screen/<label>-<arm><suffix>.json and prints, per day, for each arm:
types, servings, refuel meetings, patrol wait steps, patrol steps spent at a tanker cell while not refuelling
(detour proxy is the extra moving steps), tanker moving steps, mean start/end patrol fuel share, and the
distinct stalls visited.
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments/goal7/pvp-workspace'))
from hexudon.models import Agent, Board, Kind  # noqa: E402
from hexudon.simulator import simulate_day  # noqa: E402

SCREEN = ROOT / 'artifacts/br12-20261116/screen'
INPUTS = ROOT / 'artifacts/br12-20261116/inputs'


def stats(board, row):
    agents = [Agent(**a) for a in row['start_agents']]
    roads = {int(k): v for k, v in row['roads'].items()}
    res = simulate_day(board, agents, roads, row['actions'], board.day_steps[row['day']], capture=True)
    patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
    tankers = [i for i, a in enumerate(agents) if a.kind == Kind.REFUEL]
    refuels = waits = moves = tmoves = zero = 0
    for i in patrols:
        waits += sum(-c for c in row['actions'][i] if c < 0)
    for i in tankers:
        tmoves += sum(1 for c in row['actions'][i] if c >= 0)
    for i in patrols:
        moves += sum(1 for c in row['actions'][i] if c >= 0)
    for a, b in zip(res.frames, res.frames[1:]):
        for i in patrols:
            refuels += b['agents'][i]['fuel'] > a['agents'][i]['fuel'] or (
                b['agents'][i]['fuel'] == board.fuel_limit and a['agents'][i]['fuel'] < board.fuel_limit)
            zero += b['agents'][i]['fuel'] == 0
    lim = board.fuel_limit
    sf = sum(agents[i].fuel for i in patrols) / len(patrols) / lim
    ef = sum(res.agents[i].fuel for i in patrols) / len(patrols) / lim
    return dict(t=len(res.brands), p=res.servings, ref=refuels, wait=waits, mv=moves, tmv=tmoves,
                sf=sf, ef=ef, zero=zero)


def main(key, arm_a, arm_b, suffixes):
    label = next(p.stem for p in INPUTS.glob('*.json') if key in p.stem)
    case = json.loads((INPUTS / f'{label}.json').read_text())
    board = Board.from_json(case['config'])
    print(f'{label} fuel_limit {board.fuel_limit} patrols '
          f'{sum(r == "patrol" or r == 0 for r in case["roles"]) if isinstance(case["roles"], list) else case["roles"]}')
    for suffix in suffixes:
        suffix = '' if suffix == 's0' else suffix
        a = json.loads((SCREEN / f'{label}-{arm_a}{suffix}.json').read_text())
        b = json.loads((SCREEN / f'{label}-{arm_b}{suffix}.json').read_text())
        print(f'--- seed {suffix or "s0"}  {arm_a} {a["score"]}  {arm_b} {b["score"]}')
        print(f'{"day":>3} | {"t":>3} {"p":>4} {"ref":>3} {"wait":>4} {"mv":>4} {"tmv":>4} {"sf":>4} {"ef":>4} {"zero":>4} |'
              f' {"t":>3} {"p":>4} {"ref":>3} {"wait":>4} {"mv":>4} {"tmv":>4} {"sf":>4} {"ef":>4} {"zero":>4} | dt dp')
        tot = {}
        for ra, rb in zip(a['rows'], b['rows']):
            x, y = stats(board, ra), stats(board, rb)
            for k in x:
                tot.setdefault(k, [0, 0])
                tot[k][0] += x[k]
                tot[k][1] += y[k]

            def f(s):
                return (f'{s["t"]:3} {s["p"]:4} {s["ref"]:3} {s["wait"]:4} {s["mv"]:4} {s["tmv"]:4} '
                        f'{s["sf"]:4.0%} {s["ef"]:4.0%} {s["zero"]:4}')
            print(f'{ra["day"]:3} | {f(x)} | {f(y)} | {y["t"] - x["t"]:+d} {y["p"] - x["p"]:+d}')
        n = len(a['rows'])
        print('sum | ' + ' '.join(f'{k}:{v[0] if k not in ("sf", "ef") else v[0] / n:.2f}->{v[1] if k not in ("sf", "ef") else v[1] / n:.2f}'
                                  for k, v in tot.items()))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:] or ['s0'])
