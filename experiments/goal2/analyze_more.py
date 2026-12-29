import json, sys
from collections import Counter
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hexudon.core.models import Board, Kind, Terrain
from hexudon.core.simulator import next_roads, simulate_day
GOAL = json.loads((ROOT / 'artifacts/research-practice-goal/summary.json').read_text())
GAMES = json.loads((ROOT / 'configs/games.json').read_text())['practice']
for q in GOAL['rows']:
    plan = json.loads((ROOT / GOAL['rows'][q]['best']['path']).read_text())
    board = Board.from_json(json.loads((ROOT / f"benchmarks/comparison-v1/inputs/{GAMES[q]}.json").read_text()))
    agents = board.initial_agents(plan['roles']); hist = []
    end_on_spot = start_collect = 0; boundaries = 0
    tank_tr = pat_tr = 0; tank_wait_road = 0
    revisit_zero = 0
    for d, row in enumerate(plan['rows']):
        roads = next_roads(board, hist); steps = board.day_steps[d]
        res = simulate_day(board, agents, roads, row['actions'], steps, capture=True)
        if d:
            f1 = res.frames[1]
            start_collect += sum(1 for i,a in enumerate(agents) if a.kind==Kind.PATROL and a.pos in f1['collected'] and f1['agents'][i]['cell']==a.pos)
        for fr in res.frames[:-1]:
            for i,a in enumerate(fr['agents']):
                if board.cells[a['cell']] == Terrain.ROAD:
                    if agents[i].kind == Kind.REFUEL: tank_tr += 1
                    else: pat_tr += 1
        if d < len(plan['rows'])-1:
            boundaries += sum(1 for a in res.agents if a.kind==Kind.PATROL)
            end_on_spot += sum(1 for a in res.agents if a.kind==Kind.PATROL and a.pos in board.spots)
        agents = res.agents; hist.append(res.traffic)
    print(q, 'patrol day-ends on spot', end_on_spot, '/', boundaries, '| start-of-day pickups', start_collect,
          '| road-step traffic tanker', tank_tr, 'patrol', pat_tr)
