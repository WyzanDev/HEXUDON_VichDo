"""Tighter no-tanker bound: per day a patrol gets at most OP(T_d, f_d) pickups where OP uses exact
orienteering with BOTH a time limit (clear roads) and a fuel limit (fuel-shortest edges), each
relaxed separately; fuel over the match is shared across days (DP over days)."""
import json, os, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'experiments/goal2'))
from bounds import times_from, GAMES
from no_tanker_bound import fuel_from
from hexudon.core.models import Board
BIN = ROOT / 'experiments/goal2/native/orienteer_fuel'
q = sys.argv[1]
board = Board.from_json(json.loads((ROOT / f"benchmarks/comparison-v1/inputs/{GAMES[q]}.json").read_text()))
spots = list(board.spots); n = len(spots)
tm = {s: times_from(board, {}, s) for s in spots}; fm = {s: fuel_from(board, s) for s in spots}
T_mat = [[0]*(n+1)] + [[10**6] + [tm[a][b] if a != b else 0 for b in spots] for a in spots]
F_mat = [[0]*(n+1)] + [[10**6] + [fm[a][b] if a != b else 0 for b in spots] for a in spots]
F = board.fuel_limit; agents = len(board.starts)
cache = {}
def op(T, f):
    if (T, f) in cache: return cache[(T, f)]
    payload = f"{n+1} {T} {f}\n" + "\n".join(" ".join(map(str, r)) for r in T_mat) + "\n" + "\n".join(" ".join(map(str, r)) for r in F_mat) + "\n"
    v, _, ok = subprocess.run([str(BIN), os.environ.get('NT_LIMIT', '30000000')], input=payload, text=True, capture_output=True).stdout.split()
    cache[(T, f)] = int(v) if ok == '1' else n
    return cache[(T, f)]
days = board.day_steps
# value table per day for fuel 0..min(F, cap) -- OP is monotone in f; stop once it reaches time-only value
STEP = int(os.environ.get('NT_STEP', '3'))
tables = []
for T in days:
    top = op(T, F)  # time-limited value with the whole tank: OP never exceeds it
    grid, f = [], 0
    while True:
        grid.append(min(top, op(T, f)))
        if grid[-1] >= top or f >= F:
            break
        f += STEP
    # OP is monotone in fuel: between grid points use the value at the next grid point (valid upper bound)
    row = [grid[min(len(grid) - 1, -(-g // STEP))] for g in range(F + 1)]
    tables.append(row)
    print(json.dumps({'T': T, 'grid': grid}), flush=True)
best = [0] + [-1] * F  # best[g] = max pickups using exactly <= g fuel so far
dp = [0] * (F + 1)
for row in tables:
    nd = [0] * (F + 1)
    for g in range(F + 1):
        nd[g] = max(dp[g - f] + row[f] for f in range(g + 1))
    dp = nd
per = dp[F]
cap = sum(min(s.stocks, agents) for s in board.spots.values())
print(json.dumps({'question': q, 'agents': agents, 'fuel': F, 'per_patrol_bound': per,
                  'UB_no_tanker': min(cap * len(days), agents * per)}))
