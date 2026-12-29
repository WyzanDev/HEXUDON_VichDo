"""Where patrol steps go, per team (read-only).

Usage: python experiments/goal7/pvp_budget.py [arm[,arm...]] [suffix...]
Compares live replays (huy, vu, luc) with offline harness runs of the given arms.
Each patrol step is one of: move (by origin road state: plain / clear / busy / jam), stand at 0 fuel,
stand with fuel (waiting, e.g. for the tanker), or idle tail (after the patrol's last move of the day).
Also reports visits (servings) per 100 patrol steps and move steps per visit.
"""
import json
from collections import Counter
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments/goal7/pvp-workspace'))
from hexudon.models import Agent, Board, Kind, Terrain  # noqa: E402
from hexudon.simulator import simulate_day  # noqa: E402

CODEX = ROOT / 'artifacts/pvp-research-20261116'
LIVE = ROOT / 'artifacts/pvp-br-luc-huy-vu-20261116'


def budget(board, roads, frames, out):
    n = len(frames[0]['agents'])
    for i in range(n):
        if frames[0]['agents'][i]['type'] != 'patrol':
            continue
        arrivals = [k for k in range(1, len(frames))
                    if frames[k]['agents'][i]['cell'] != frames[k - 1]['agents'][i]['cell']]
        busy = [None] * (len(frames) - 1)  # label for step k-1 -> k
        for k in arrivals:
            origin = frames[k - 1]['agents'][i]['cell']
            duration = board.costs(origin, roads)[0]
            if board.cells[origin] == Terrain.ROAD:
                label = ('move_clear', 'move_busy', 'move_jam')[roads.get(origin, 0)]
            else:
                label = 'move_plain'
            for s in range(max(0, k - duration), k):
                busy[s] = label
        last = arrivals[-1] if arrivals else 0
        for s, label in enumerate(busy):
            if label is None:
                if s >= last:
                    label = 'idle_tail'
                elif frames[s]['agents'][i]['fuel'] == 0:
                    label = 'stand_fuel0'
                else:
                    label = 'stand_wait'
            out[label] += 1
        out['patrol_steps'] += len(busy)
        out['moves'] += len(arrivals)
    out['visits'] += frames[-1]['servings']


def live(team):
    out = Counter()
    for folder in sorted(p for p in LIVE.iterdir() if p.is_dir()):
        board = Board.from_json(json.loads((CODEX / 'inputs' / f'{folder.name}.json').read_text())['config'])
        for day in json.loads((folder / 'replay.json').read_text())['data']['replay']['days']:
            roads = {int(k): v for k, v in day['road_condition'].items()}
            for t in day['teams']:
                if t['team_id'] == team:
                    frames = t['frames']
                    frames[-1]['servings'] = int(t['servings'])
                    budget(board, roads, frames, out)
    return out


def offline(arm, suffix):
    out = Counter()
    for case in json.loads((CODEX / 'nine-map-topup-plan.json').read_text())['cases']:
        board = Board.from_json(json.loads(Path(case['path']).read_text())['config'])
        report = json.loads((ROOT / 'artifacts/goal7/pvp-screen' / f"{case['label']}-{arm}{suffix}.json").read_text())
        for row in report['rows']:
            agents = [Agent(Kind(a['kind']), a['pos'], a['fuel']) for a in row['start_agents']]
            roads = {int(k): v for k, v in row['roads'].items()}
            result = simulate_day(board, agents, roads, row['actions'], board.day_steps[row['day']], capture=True)
            budget(board, roads, result.frames, out)
    return out


def show(name, c):
    p = c['patrol_steps']
    keys = ['move_plain', 'move_clear', 'move_busy', 'move_jam', 'stand_wait', 'stand_fuel0', 'idle_tail']
    print(f"{name:26} " + ' '.join(f"{k[5:] if k.startswith('move') else k}={c[k] / p:5.1%}" for k in keys)
          + f"  visits/100st={100 * c['visits'] / p:4.2f} movesteps/visit={sum(c[k] for k in keys[:4]) / c['visits']:4.2f}"
          + f" steps/move={sum(c[k] for k in keys[:4]) / c['moves']:4.2f} visits={c['visits']}")


def main(argv):
    for team in ('huy', 'vu', 'luc'):
        show(f'live {team}', live(team))
    arms = argv[0].split(',') if argv else ['topup-hand-inf']
    for arm in arms:
        for suffix in (argv[1:] or ['', '-s2', '-20261112', '-20261113']):
            show(f'{arm}{suffix}', offline(arm, suffix))


if __name__ == '__main__':
    main(sys.argv[1:])
