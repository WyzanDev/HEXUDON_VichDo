"""Tanker-position selector probe (19/11): for a case, run R9's _fleet_worker (scale 0.1, no tie rollout) for every
single-refueler placement in parallel for SECONDS, and print (types, servings) after the common number of days.
Usage: python fleet_position_probe.py <case.json> [seconds]"""
import json, multiprocessing as mp, sys, time
from copy import deepcopy
from pathlib import Path
RT = Path(__file__).resolve().parents[2] / 'deliverables/hexudon-pvp-20261119-h3s-r9/claudesolution/runtime'
sys.path.insert(0, str(RT))
import pvp_solver as P
from hexudon.models import Board
from hexudon.tie_rollout import reduced
case = json.load(open(sys.argv[1])); seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 10.0
board = Board.from_json(case['config'])
selected = P.settings(20261108)
small = deepcopy(selected)
small.planner['search'] = reduced(dict(small.planner['search'], tie_rollout=False), 0.1)
n = len(board.starts)
ctx = mp.get_context('fork'); queues, workers = [], []
for car in range(n):
    kinds = [1 if i == car else 0 for i in range(n)]
    q = ctx.Queue(); w = ctx.Process(target=P._fleet_worker, args=(board, kinds, small, q), daemon=True); w.start()
    queues.append(q); workers.append(w)
done = [[] for _ in range(n)]; t0 = time.monotonic()
while time.monotonic() < t0 + seconds and not all(len(d) == len(board.day_steps) for d in done):
    for q, rows in zip(queues, done):
        while not q.empty():
            rows.append(q.get_nowait())
    time.sleep(0.05)
for w in workers:
    w.terminate()
days = min(len(d) for d in done)
scores = {car: tuple(done[car][days - 1][1:]) if days else None for car in range(n)}
best = max(range(n), key=lambda c: (scores[c] or (0, 0), -c)) if days else 0
print(Path(sys.argv[1]).stem, 'roles live', case['roles'], '| days', days, '| scores', scores, '| pick car', best,
      '| rho %.2f' % P.fuel_reach(board))
