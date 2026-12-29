"""Exact best-start single-patrol orienteering value on clear roads for chosen day lengths,
solving every spot start separately (the max equals the virtual-start bound)."""
import json, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'experiments/goal2'))
from bounds import Day, GAMES
from hexudon.core.models import Board
q = sys.argv[1]; Ts = [int(x) for x in sys.argv[2].split(',')]; limit = int(sys.argv[3]); workers = int(sys.argv[4])
board = Board.from_json(json.loads((ROOT / f"benchmarks/comparison-v1/inputs/{GAMES[q]}.json").read_text()))
for T in Ts:
    day = Day(board, {}, T, limit)
    for p in board.spots: day.dist(p)
    with ThreadPoolExecutor(workers) as pool:
        values = dict(zip(board.spots, pool.map(day.from_start, board.spots)))
    exact = all(v is not None for v in values.values())
    print(json.dumps({'question': q, 'T': T, 'best': max(v for v in values.values() if v is not None),
                      'exact': exact, 'unsolved': [p for p, v in values.items() if v is None]}), flush=True)
