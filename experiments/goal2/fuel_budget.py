import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hexudon.core.models import Board, Kind, Terrain
from hexudon.core.simulator import next_roads, simulate_day
GOAL = json.loads((ROOT / 'artifacts/research-practice-goal/summary.json').read_text())
GAMES = json.loads((ROOT / 'configs/games.json').read_text())['practice']
for q in GOAL['rows']:
    plan = json.loads((ROOT / GOAL['rows'][q]['best']['path']).read_text())
    cfg = json.loads((ROOT / f"benchmarks/comparison-v1/inputs/{GAMES[q]}.json").read_text())
    board = Board.from_json(cfg)
    agents = board.initial_agents(plan['roles']); hist = []
    fuel_used = 0; road_moves = plain_moves = mtn_moves = 0
    for d, row in enumerate(plan['rows']):
        roads = next_roads(board, hist)
        for i, a in enumerate(agents):
            if a.kind != Kind.PATROL: continue
            pos = a.pos
            for c in row['actions'][i]:
                if c < 0: continue
                dt, f = board.costs(pos, roads); fuel_used += f
                t = board.cells[pos]
                road_moves += t == Terrain.ROAD; plain_moves += t == Terrain.PLAIN; mtn_moves += t == Terrain.MOUNTAIN
                pos = board.neighbor(pos, c)
        res = simulate_day(board, agents, roads, row['actions'], board.day_steps[d])
        agents = res.agents; hist.append(res.traffic)
    P = plan['roles'].count(0); A = len(plan['roles'])
    stocks = [s.stocks for s in board.spots.values()]
    capP = sum(min(s, P) for s in stocks); capA = sum(min(s, A) for s in stocks)
    terr = [board.cells.count(k) for k in range(4)]
    print(f"{q} parts={plan['score'][2]} P={P} fuelLimit={board.fuel_limit} total_fuel_used={fuel_used} per_patrol={fuel_used/P:.0f} "
          f"budget_if_no_tanker={A*board.fuel_limit} | moves plain/road/mtn={plain_moves}/{road_moves}/{mtn_moves} "
          f"| cap/day P={capP} A={capA} | match steps={sum(board.day_steps)} terrain p/r/m/pond={terr}")
