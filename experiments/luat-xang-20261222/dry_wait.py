"""Ceiling of JP fuel rule 1 (fuel checked on arrival) on played games: for every patrol wait that ends in a move,
if the patrol's fuel at the wait's start was short of that move and a refueler filled it during the wait, the move
could have started up to (duration - 1) steps before the fill. Sums those steps per game. Upper bound only.

    python3 -I experiments/luat-xang-20261222/dry_wait.py artifacts/mot-loi-20261221/one/*/
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "experiments/jp-rules-20261218"))
import jp_rules as jp  # noqa: E402


def trace(board, positions, fuels, kinds, status, actions, steps):
    """Per agent: list of (start_step, action, duration, fuel_at_start, source) and fill steps."""
    n = len(positions)
    pos, fuel = list(positions), [f if k == 0 else 0 for f, k in zip(fuels, kinds)]
    idx, left, tgt, cost = [0] * n, [0] * n, [-1] * n, [0] * n
    segs = [[] for _ in range(n)]
    fills = [[] for _ in range(n)]

    def act(step):
        for i in range(n):
            if left[i] > 0:
                continue
            a = actions[i][idx[i]]
            idx[i] += 1
            if a < 0:
                left[i], tgt[i], cost[i] = -a, -1, 0
            else:
                dur, f = board.move_cost(pos[i], status)
                left[i], tgt[i], cost[i] = dur, board.neighbor(pos[i], a), (f if kinds[i] == 0 else 0)
            segs[i].append((step, a, left[i], fuel[i], pos[i], cost[i]))
    act(0)
    for step in range(1, steps + 1):
        done = [i for i in range(n) if (left.__setitem__(i, left[i] - 1) or left[i] == 0)]
        for i in done:
            if tgt[i] >= 0 and kinds[i] == 0:
                fuel[i] -= cost[i]
        for i in done:
            if tgt[i] >= 0:
                pos[i] = tgt[i]
        tank = {pos[j] for j in range(n) if kinds[j] == 1}
        for i in range(n):
            if kinds[i] == 0 and pos[i] in tank and fuel[i] < board.fuel_limit:
                fuel[i] = board.fuel_limit
                fills[i].append(step)
        if step < steps:
            act(step)
    return segs, fills


def game(d: Path):
    cfgp = next(d.glob("client_runs/*/run-*/config.json"))
    stp = next(d.glob("client_runs/*/run-*/hexa_state/*.json"))
    cfg, st = json.loads(cfgp.read_text()), json.loads(stp.read_text())
    board = jp.Board.from_config(cfg) if hasattr(jp.Board, "from_config") else jp.board_from_config(cfg)
    total, events = 0, 0
    for day, rec in st["days"].items():
        steps = cfg["daySteps"][int(day)]
        status = {int(c): s for c, s in rec["statuses"].items()}
        segs, fills = trace(board, rec["positions"], rec["fuels"], rec["kinds"], status, rec["actions"], steps)
        for i, ss in enumerate(segs):
            if rec["kinds"][i] != 0:
                continue
            for w, m in zip(ss, ss[1:]):
                if w[1] >= 0 or m[1] < 0:
                    continue
                ws, we = w[0], m[0]
                if w[3] >= m[5]:
                    continue                      # it had the fuel: not a fuel wait
                fill = [t for t in fills[i] if ws < t <= we]
                if not fill:
                    continue
                early = max(ws, fill[0] - m[2] + 1)
                if we - early > 0:
                    total += we - early
                    events += 1
    return total, events


if __name__ == "__main__":
    for a in sys.argv[1:]:
        try:
            t, e = game(Path(a))
            print(f"{Path(a).name:16} saved-steps ceiling {t:4d} over {e} fuel waits")
        except Exception as exc:
            print(Path(a).name, "error", type(exc).__name__, exc)
