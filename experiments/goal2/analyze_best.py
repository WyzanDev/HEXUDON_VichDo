"""Diagnose where the best saved Practice plans spend time, fuel and stock."""
from __future__ import annotations
import json, sys
from collections import Counter
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hexudon.core.models import Board, Kind, Terrain
from hexudon.core.simulator import next_roads, simulate_day

GOAL = json.loads((ROOT / 'artifacts/research-practice-goal/summary.json').read_text())
GAMES = json.loads((ROOT / 'configs/games.json').read_text())['practice']

def analyze(q):
    plan = json.loads((ROOT / GOAL['rows'][q]['best']['path']).read_text())
    cfg = json.loads((ROOT / f"benchmarks/comparison-v1/inputs/{GAMES[q]}.json").read_text())
    board = Board.from_json(cfg)
    agents = board.initial_agents(plan['roles'])
    patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
    cap = sum(min(s.stocks, len(patrols)) for s in board.spots.values())
    hist = []
    tot = Counter()
    days = []
    for d, row in enumerate(plan['rows']):
        roads = next_roads(board, hist)
        steps = board.day_steps[d]
        res = simulate_day(board, agents, roads, row['actions'], steps, capture=True)
        # per patrol accounting from commands
        move = wait = cong = 0
        for i in patrols:
            pos = agents[i].pos
            used = 0
            for c in row['actions'][i]:
                if c < 0:
                    wait += -c; used += -c
                else:
                    dt, _ = board.costs(pos, roads)
                    move += dt; used += dt
                    if board.cells[pos] == Terrain.ROAD:
                        cong += dt - 1
                    pos = board.neighbor(pos, c)
            wait += steps - used
        # visits to empty spots
        jammed = sum(1 for s in roads.values() if s == 2); busy = sum(1 for s in roads.values() if s == 1)
        refuels = 0
        for k in range(1, len(res.frames)):
            for i in patrols:
                if res.frames[k]['agents'][i]['fuel'] > res.frames[k-1]['agents'][i]['fuel']:
                    refuels += 1
        days.append(dict(day=d, steps=steps, parts=res.servings, cap=cap, util=round(res.servings/cap, 2),
                         move=move, wait=wait, cong=cong, busy=busy, jam=jammed, refuels=refuels,
                         fuel_end=[a.fuel for a in res.agents if a.kind == Kind.PATROL]))
        tot.update(move=move, wait=wait, cong=cong, parts=res.servings, refuels=refuels)
        agents = res.agents
        hist.append(res.traffic)
    return board, plan, cap, days, tot

for q in GOAL['rows']:
    board, plan, cap, days, tot = analyze(q)
    np = plan['roles'].count(0)
    print(f"== {q} score={plan['score']} patrols={np} fuel={board.fuel_limit} cap/day={cap} spots={len(board.spots)} roles={plan['roles']}")
    print(f"   total move={tot['move']} wait={tot['wait']} congestion_extra={tot['cong']} refuel_events={tot['refuels']}")
    for r in days:
        print(f"   d{r['day']} steps={r['steps']:3} parts={r['parts']:3}/{r['cap']} util={r['util']:.2f} move={r['move']:4} wait={r['wait']:4} cong+={r['cong']:3} roads b/j={r['busy']}/{r['jam']} refuel={r['refuels']} fuel_end={r['fuel_end']}")
