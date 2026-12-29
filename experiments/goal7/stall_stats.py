"""Zero-fuel stall statistics of dumped replays (maquy_replay.py DUMP=dir): patrol steps at 0 fuel standing still."""
import json, sys, glob
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / 'pvp-workspace'))
from hexudon.models import Agent, Board
from hexudon.simulator import simulate_day
for d in sys.argv[1:]:
    for f in sorted(glob.glob(f'{d}/*.json')):
        run = json.load(open(f)); board = Board.from_json(run['config'])
        stuck = steps = start_empty = types = servings = 0
        for day in run['days']:
            agents = [Agent.from_json(a) for a in day['start']]
            roads = {int(k): v for k, v in day['roads'].items()}
            r = simulate_day(board, agents, roads, day['actions'], board.day_steps[day['day']], capture=True)
            fr = r.frames
            for a, b in zip(fr, fr[1:]):
                for i, ag in enumerate(agents):
                    if int(ag.kind) == 0:
                        steps += 1
                        x, y = a['agents'][i], b['agents'][i]
                        if x['fuel'] == 0 and x['cell'] == y['cell']:
                            stuck += 1
            start_empty += sum(1 for a in day['start'] if a['kind'] == 0 and a['fuel'] == 0)
            types += day['types']; servings += day['servings']
        print(f"{d.split('/')[-1]:4s} {Path(f).stem[:28]:28s} TC2 {types:4d} TC3 {servings:5d} stuck@0 {100*stuck/max(1,steps):5.1f}% "
              f"patrol-days starting empty {start_empty}")
