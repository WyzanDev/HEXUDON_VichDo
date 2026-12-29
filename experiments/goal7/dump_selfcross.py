"""Self-made crossing steps lost, from a replay dump + case opponents (19/11). For days d>=1: status of each road cell
from all-team 2-day load vs the same without our load; sum over our patrol moves of the extra duration caused by us."""
import json, os, sys
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / 'pvp-workspace'))
from hexudon.models import Agent, Board, Kind, Terrain
from hexudon.simulator import simulate_day
label, dump_file = sys.argv[1], sys.argv[2]
case = json.loads((Path(os.environ['CASE_DIR']) / f'{label}.json').read_text()); dump = json.load(open(dump_file))
board = Board.from_json(case['config']); P = board.players
dur = (1, 2, 4)
st = lambda L: 2 if L / P >= board.jammed_threshold else 1 if L / P >= board.busy_threshold else 0
own, opp, frames = [], [], []
for di, d in enumerate(dump['days']):
    ag = [Agent.from_json(a) for a in d['start']]; roads = {int(k): v for k, v in d['roads'].items()}
    r = simulate_day(board, ag, roads, d['actions'], board.day_steps[di], capture=True)
    own.append(r.traffic); opp.append(Counter({int(k): v for k, v in case['rows'][di]['opponents'].items()})); frames.append((ag, r.frames))
lost = total = 0
for di in range(1, len(own)):
    lo = sum(own[max(0, di-2):di], Counter()); la = lo + sum(opp[max(0, di-2):di], Counter())
    ag, fr = frames[di]
    for k in range(1, len(fr)):
        for i, a in enumerate(ag):
            if a.kind != Kind.PATROL: continue
            p = fr[k-1]['agents'][i]['cell']
            if p != fr[k]['agents'][i]['cell'] and board.cells[p] == Terrain.ROAD:
                s1, s0 = st(la[p]), st(la[p] - lo[p])
                lost += dur[s1] - dur[s0]; total += dur[s1] - 1
print(f"{label[:16]} {Path(dump_file).parent.name}: self-made crossing steps lost {lost} | all busy/jam extra steps {total} | TC3 {sum(d['servings'] for d in dump['days'])}")
