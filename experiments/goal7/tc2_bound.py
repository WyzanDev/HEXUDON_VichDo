"""Step 0 (BR12_DIAGNOSIS.md section 18): per-day TC2 upper bound from a run's day-start states.

Usage: python experiments/goal7/tc2_bound.py <case.json> <result.json> [--cap N]
Relaxation: no fuel (a tanker is always at hand), no stock limits (one serving per brand suffices); travel time
follows the day's road state with origin-cell costs. Exact team orienteering on brands:
  1. reach bound: brands with some stall reachable by some patrol within the day's steps;
  2. per patrol, label-setting DP over (stall, brand set) -> earliest time, extending only to stalls of new
     brands (shortest paths satisfy the triangle inequality, so stalls of brands already held are never needed);
  3. team: branch and bound over each patrol's inclusion-maximal brand sets for the largest union.
If a patrol's DP exceeds --cap labels the day is reported as 'uncertified' with the reach bound only.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'goal7/pvp-workspace'
sys.path.insert(0, str(ROOT))
from hexudon.models import Agent, Board, Kind  # noqa: E402
from hexudon.routing import Router  # noqa: E402


def patrol_sets(start, budget, stalls, brand_of, dist, cap, fuel=None, fuel_of=None):
    """All inclusion-maximal brand sets one patrol can collect within budget (None if cap hit).

    With fuel (no tanker): each label also tracks fuel used on the fastest paths; a label is kept unless another
    label at the same (stall, set) is no later and uses no more fuel. Such routes are feasible as driven."""
    labels = {}
    frontier = []
    init = frozenset([brand_of[start]]) if start in brand_of else frozenset()
    # staying on a start stall collects it after the first step
    labels[(start, init)] = [(0, 0)]
    frontier.append((start, init, 0, 0))
    count = 1
    while frontier:
        nxt = []
        for pos, held, t, f in frontier:
            for s in stalls:
                b = brand_of[s]
                if b in held:
                    continue
                d = dist(pos, s)
                if d is None or t + d > budget:
                    continue
                g = f + (fuel_of(pos, s) if fuel is not None else 0)
                if fuel is not None and g > fuel:
                    continue
                key = (s, held | {b})
                old = labels.setdefault(key, [])
                if any(ot <= t + d and of <= g for ot, of in old):
                    continue
                old[:] = [(ot, of) for ot, of in old if not (t + d <= ot and g <= of)] + [(t + d, g)]
                nxt.append((s, key[1], t + d, g))
                count += 1
                if count > cap:
                    return None
        frontier = nxt
    sets = {held for (_, held) in labels}
    sets = sorted(sets, key=len, reverse=True)
    maximal = []
    for s in sets:
        if not any(s <= m for m in maximal):
            maximal.append(s)
    return maximal


def team_best(per_patrol, total_brands):
    best = [0]
    order = sorted(range(len(per_patrol)), key=lambda i: -max((len(s) for s in per_patrol[i]), default=0))
    rest = [0] * (len(order) + 1)
    for k in range(len(order) - 1, -1, -1):
        rest[k] = rest[k + 1] + max((len(s) for s in per_patrol[order[k]]), default=0)

    def go(k, union):
        if len(union) > best[0]:
            best[0] = len(union)
        if k == len(order) or best[0] == total_brands or len(union) + rest[k] <= best[0]:
            return
        for s in sorted(per_patrol[order[k]], key=lambda s: -len(s - union)):
            if len(union | s) + rest[k + 1] <= best[0]:
                continue
            go(k + 1, union | s)
    go(0, frozenset())
    return best[0]


def main(case_path, result_path, cap=400_000, with_fuel=False):
    case = json.loads(Path(case_path).read_text())
    res = json.loads(Path(result_path).read_text())
    board = Board.from_json(case['config'])
    stalls = [p for p, s in board.spots.items() if s.stocks > 0]
    brand_of = {p: board.spots[p].brand for p in stalls}
    total_brands = len(set(brand_of.values()))
    out = []
    for row in res['rows']:
        steps = board.day_steps[row['day']]
        roads = {int(k): v for k, v in row['roads'].items()}
        router = Router(board, roads)
        memo = {}

        def dist(a, b):
            if (a, b) not in memo:
                r = router.route(a, b)
                memo[a, b] = (r.time, r.fuel) if r else None
            return memo[a, b][0] if memo[a, b] else None

        def fuel_of(a, b):
            dist(a, b)
            return memo[a, b][1]
        agents = [Agent(**a) for a in row['start_agents']]
        patrols = [a for a in agents if a.kind == Kind.PATROL]
        reach = set()
        for a in patrols:
            for s in stalls:
                d = 0 if s == a.pos else dist(a.pos, s)
                if d is not None and d <= steps:
                    reach.add(brand_of[s])
        per = [patrol_sets(a.pos, steps, stalls, brand_of, dist, cap,
                           fuel=a.fuel if with_fuel else None, fuel_of=fuel_of) for a in patrols]
        if any(p is None for p in per):
            bound, status = len(reach), 'uncertified(reach)'
        else:
            bound, status = min(team_best(per, total_brands), len(reach)), 'exact-nofuel-achievable' if with_fuel else 'exact'
        got = len(row['brands'])
        out.append((row['day'], steps, got, bound, len(reach), status))
    return out, total_brands


if __name__ == '__main__':
    args = sys.argv[1:]
    cap = 400_000
    if '--cap' in args:
        i = args.index('--cap')
        cap = int(args[i + 1])
        args = args[:i] + args[i + 2:]
    fuel = '--fuel' in args
    args = [a for a in args if a != '--fuel']
    rows, nb = main(args[0], args[1], cap, fuel)
    gap = sum(b - g for _, _, g, b, _, _ in rows)
    for r in rows:
        print('day %d steps %3d base %2d bound %2d reach %2d %s' % r)
    print(f'brands {nb} base TC2 {sum(r[2] for r in rows)} bound {sum(r[3] for r in rows)} gap {gap}')
