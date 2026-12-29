"""Road occupancy split (patrol/tanker, moving/still) from a replay dump (our solver), same rule as rival_roadocc."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / 'pvp-workspace'))
from hexudon.models import Agent, Board, Kind, Terrain
from hexudon.simulator import simulate_day
from collections import Counter
dump = json.load(open(sys.argv[1])); board = Board.from_json(dump['config'])
c = Counter(); n = 0
for di, d in enumerate(dump['days']):
    agents = [Agent.from_json(a) for a in d['start']]; roads = {int(k): v for k, v in d['roads'].items()}
    r = simulate_day(board, agents, roads, d['actions'], board.day_steps[di], capture=True); fr = r.frames; n += 1
    for k in range(len(fr) - 1):
        for i, a in enumerate(fr[k]['agents']):
            if board.cells[a['cell']] != Terrain.ROAD: continue
            still = fr[k+1]['agents'][i]['cell'] == a['cell'] and (k == 0 or fr[k-1]['agents'][i]['cell'] == a['cell'])
            c[(a['type'], 'still' if still else 'moving')] += 1
print(Path(sys.argv[1]).name[:30], 'road step-cells per day:', ' '.join(f"{k[0]}-{k[1]} {v/n:6.1f}" for k, v in sorted(c.items())))
