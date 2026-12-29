"""Step 3 (BR12_DIAGNOSIS.md section 21): build a simulated one-tanker witness plan for a day.

Usage: python experiments/goal7/tc2_witness.py <case.json> <result.json> <day> [--combos N] [--cap N]
From the run's day-start state: label DP per patrol over (stall, brand set) where every leg follows one real fastest
path (time and fuel of the same path), optionally through one refuel cell c reached no earlier than tau(c), the
tanker's earliest arrival. Team combinations are enumerated by brand union (descending). For each combination,
every per-patrol-order-preserving order of refuel events is tried for ONE real tanker; patrols wait at the meeting
cell and their remaining route shifts. The first feasible combination is turned into full actions (patrols and
tanker) and checked with simulate_day. Prints the simulated brands versus the run's brands for that day.
"""
import itertools
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'goal7/pvp-workspace'
sys.path.insert(0, str(ROOT))
from hexudon.models import Agent, Board, Kind, Terrain  # noqa: E402
from hexudon.routing import Router  # noqa: E402
from hexudon.simulator import InvalidPlan, simulate_day  # noqa: E402

INF = 1 << 30


def pareto(items, dims):
    items = sorted(set(items))
    keep = []
    for it in items:
        if not any(all(k[i] <= it[i] for i in dims) for k in keep):
            keep.append(it)
    return keep


class Day:
    def __init__(self, board, row):
        self.board = board
        self.steps = board.day_steps[row['day']]
        self.roads = {int(k): v for k, v in row['roads'].items()}
        self.router = Router(board, self.roads)
        self.agents = [Agent(**a) for a in row['start_agents']]
        self.patrols = [i for i, a in enumerate(self.agents) if a.kind == Kind.PATROL]
        self.tankers = [i for i, a in enumerate(self.agents) if a.kind == Kind.REFUEL]
        self.cells = [i for i, c in enumerate(board.cells) if c != Terrain.POND]
        self.stalls = [p for p, s in board.spots.items() if s.stocks > 0]
        self.brand = {p: board.spots[p].brand for p in self.stalls}
        self.limit = board.fuel_limit
        tp = self.agents[self.tankers[0]].pos
        self.tpos = tp
        self.tau = {c: self.tt(tp, c) for c in self.cells}

    def leg(self, a, b):
        if a == b:
            return 0, 0
        r = self.router.route(a, b)
        return (r.time, r.fuel) if r else (INF, INF)

    def tt(self, a, b):
        return self.leg(a, b)[0]


def patrol_labels(day, i, cap):
    a0 = day.agents[i]
    stalls, brand, steps, L = day.stalls, day.brand, day.steps, day.limit
    sources = sorted(set(stalls) | {a0.pos})
    via = {}
    for a in sources:
        for b in stalls:
            if a == b:
                continue
            cand = []
            for c in day.cells:
                tc = day.tau.get(c, INF)
                ac, cb = day.leg(a, c), day.leg(c, b)
                if ac[0] >= INF or cb[0] >= INF or max(ac[0], tc) + cb[0] > steps or cb[1] > L:
                    continue
                cand.append((ac[0], ac[1], tc, cb[0], cb[1], c))
            via[a, b] = pareto(cand, range(5))
    init = frozenset([brand[a0.pos]]) if a0.pos in brand else frozenset()
    recs = [(a0.pos, init, 0, a0.fuel, -1, None, None)]  # stall, set, t, fuel, parent, refuel cell, ready time
    best = {(a0.pos, init): [(0, a0.fuel)]}
    frontier = [0]
    while frontier:
        nxt = []
        for k in frontier:
            pos, held, t, f = recs[k][:4]
            for s in stalls:
                if brand[s] in held:
                    continue
                opts = []
                d = day.leg(pos, s)
                if d[1] <= f and t + d[0] <= steps:
                    opts.append((t + d[0], f - d[1], None, None))
                for ac_t, ac_f, tc, cb_t, cb_f, c in via.get((pos, s), ()):
                    if ac_f > f:
                        continue
                    ready = max(t + ac_t, tc)
                    if ready + cb_t <= steps:
                        opts.append((ready + cb_t, L - cb_f, c, ready))
                key = (s, held | {brand[s]})
                old = best.setdefault(key, [])
                for nt, nf, c, ready in opts:
                    if any(ot <= nt and of >= nf for ot, of in old):
                        continue
                    old[:] = [(ot, of) for ot, of in old if not (nt <= ot and nf >= of)] + [(nt, nf)]
                    recs.append((s, key[1], nt, nf, k, c, ready))
                    nxt.append(len(recs) - 1)
                    if len(recs) > cap:
                        raise RuntimeError('label cap')
        frontier = nxt
    def refuels(k):
        n = 0
        while recs[k][4] >= 0:
            n += recs[k][5] is not None
            k = recs[k][4]
        return n
    fastest, fewest = {}, {}
    for k, r in enumerate(recs):
        if r[1] not in fastest or r[2] < recs[fastest[r[1]]][2]:
            fastest[r[1]] = k
        key = (refuels(k), r[2])
        if r[1] not in fewest or key < fewest[r[1]][0]:
            fewest[r[1]] = (key, k)
    options = {}
    for st, k in fastest.items():
        options[st] = sorted({k, fewest[st][1]})
    return recs, options


def route_of(recs, k):
    """Legs (from, to, refuel cell or None) and undelayed refuel-ready times, in order."""
    legs = []
    while recs[k][4] >= 0:
        p = recs[k][4]
        legs.append((recs[p][0], recs[k][0], recs[k][5], recs[k][6], recs[p][2]))
        k = p
    return legs[::-1]


def combos(per, target_min, limit):
    """Team combinations: per patrol one (set, label) option (or nothing); union >= target_min, larger first."""
    opts = [sorted(per[i], key=lambda o: -len(o[0])) + [(frozenset(), None)] for i in range(len(per))]
    best_len = [max(len(o[0]) for o in opts[i]) for i in range(len(per))]
    found = []

    def go(k, union, pick):
        if len(found) >= limit:
            return
        if k == len(opts):
            if len(union) >= target_min:
                found.append((len(union), list(pick)))
            return
        if len(union) + sum(best_len[k:]) < target_min:
            return
        for st, lab in opts[k]:
            if st and not (st - union) and k < len(opts) - 1 and lab is not None:
                continue  # adds nothing; the empty option covers it
            go(k + 1, union | st, pick + [(st, lab)])
    go(0, frozenset(), [])
    return sorted(found, key=lambda x: -x[0])


def schedule(day, plans):
    """plans: per patrol (legs, end time). Try one tanker over refuel events; return (order, ready times) or None."""
    events = [(i, j, leg[2], leg[3]) for i, (legs, _) in plans.items() for j, leg in enumerate(legs) if leg[2] is not None]
    if not events:
        return [], {}
    if len(events) > 7:
        return None
    for perm in itertools.permutations(events):
        last, valid = {}, True
        for e in perm:
            if e[1] < last.get(e[0], -1):
                valid = False
                break
            last[e[0]] = e[1]
        if not valid:
            continue
        delay = {i: 0 for i in plans}
        pos, t, ok, ready = day.tpos, 0, True, {}
        for i, j, c, base_ready in perm:
            # undelayed arrival at c, shifted by this patrol's current delay; base_ready = max(arrival, tau(c))
            a_from, _, _, _, t_from = plans[i][0][j]
            arrive_p = t_from + day.tt(a_from, c) + delay[i]
            arrive_t = t + day.tt(pos, c)
            r = max(arrive_p, arrive_t)
            delay[i] = r - base_ready  # everything after this refuel shifts by the same amount
            ready[i, j] = r
            pos, t = c, r
        for i, (legs, end) in plans.items():
            if end + delay[i] > day.steps:
                ok = False
        if ok:
            return perm, ready
    return None


def directions(day, a, b):
    if a == b:
        return []
    return list(day.router.route(a, b).directions)


def build(day, plans, ready):
    actions = [[] for _ in day.agents]
    for i, (legs, _) in plans.items():
        t = 0
        for j, (a, b, c, _, _) in enumerate(legs):
            if c is None:
                actions[i] += directions(day, a, b)
                t += day.tt(a, b)
            else:
                actions[i] += directions(day, a, c)
                t += day.tt(a, c)
                w = ready[i, j] - t
                if w > 0:
                    actions[i].append(-w)
                    t += w
                actions[i] += directions(day, c, b)
                t += day.tt(c, b)
    ti = day.tankers[0]
    pos, t = day.tpos, 0
    for (i, j), r in sorted(ready.items(), key=lambda kv: kv[1]):
        c = plans[i][0][j][2]
        actions[ti] += directions(day, pos, c)
        t += day.tt(pos, c)
        if r - t > 0:
            actions[ti].append(-(r - t))
            t = r
        pos = c
    return actions


def main(case_path, result_path, day_index, n_combos=3000, cap=800_000):
    case = json.loads(Path(case_path).read_text())
    res = json.loads(Path(result_path).read_text())
    board = Board.from_json(case['config'])
    row = res['rows'][day_index]
    day = Day(board, row)
    base = len(row['brands'])
    per, recs_of = [], {}
    for i in day.patrols:
        recs, options = patrol_labels(day, i, cap)
        recs_of[i] = recs
        per.append([(st, k) for st, ks in options.items() for k in ks if st])
    cand = combos(per, base + 1, n_combos)
    tried = 0
    for value, pick in cand:
        tried += 1
        plans = {}
        for i, (st, k) in zip(day.patrols, pick):
            recs = recs_of[i]
            if k is None:
                plans[i] = ([], 0)
                continue
            plans[i] = (route_of(recs, k), recs[k][2])
        sched = schedule(day, plans)
        if sched is None:
            continue
        actions = build(day, plans, sched[1])
        try:
            sim = simulate_day(board, day.agents, day.roads, actions, day.steps)
        except InvalidPlan as e:
            print(f'  combo {tried} value {value}: simulator rejected ({e})')
            continue
        got = len(sim.brands)
        print(f'  combo {tried} value {value}: one-tanker schedule found, simulated brands {got} servings {sim.servings}')
        if got > base:
            return base, got, tried, actions
    return base, None, tried, None


if __name__ == '__main__':
    a = sys.argv[1:]
    base, got, tried, actions = main(a[0], a[1], int(a[2]))
    print(f'day {a[2]}: base {base} witness {got} (combos tried {tried})')
    if actions is not None:
        out = Path(a[1]).with_suffix(f'.witness-d{a[2]}.json')
        out.write_text(json.dumps(actions))
        print('actions saved to', out)
