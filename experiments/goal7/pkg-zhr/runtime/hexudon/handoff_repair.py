"""ZHR: zero-today-cost handoff repair (research flag HEXUDON_ZHR, 24/11/2026).

Post-pass on the final plan of day e (not the last day). A patrol is at risk when it ends the day below LOW x tank, cannot
reach any tanker's end cell on its own fuel (economy route) and the fastest tanker is >= GATE x tomorrow's steps away.
For each at-risk patrol (lowest end fuel first) the pass tries plans that change only idle tails:
  MMk (k = 0, 1, 2): the patrol keeps its commands up to its last move (k = 0) or up to just before its k-th last
       first-visit spot arrival (k >= 1), then walks toward tanker j's end cell on the economy route; for each cell c of
       that walk the tanker keeps its commands up to the latest command boundary from which it still reaches c by the day
       end and then drives to c; c maximizes (boundary, distance walked).
  TAIL: for a tanker with no accepted meeting candidate: the earliest command boundary after which dropping the tanker's
       remaining commands keeps today's key, then drive toward the patrol's end cell as far as the day allows.
A candidate is accepted only if simulate_day gives exactly today's key (match types, types, servings), raises no
InvalidPlan (nothing is truncated), makes no other patrol at risk, and the patrol ends full or the tanker-to-patrol time
falls by >= MIN_GAIN steps. Preference: patrol full, then the largest reduction, then the fewest changed commands. At most
one tanker per at-risk patrol, a tanker moved for one patrol is not moved again, and MAX_CHANGES accepted changes per day. Uses only Router, simulate_day and Board moves;
never calls the planner.
"""
from __future__ import annotations

import heapq
import os
import time

from .models import Kind
from .routing import Router
from .simulator import InvalidPlan, simulate_day

LOW, GATE, MIN_GAIN, MAX_CHANGES = 0.15, 0.2, 10, 3
FAR = 10 ** 9
# Which tankers get a TAIL candidate ("no full meeting possible"): geometric = the tanker cannot reach the patrol's end
# cell within the day even from its start (the probe's PART condition, default); strict = no MMk meeting cell was found
# for it; accepted = no MMk candidate for it was accepted; off = no TAIL candidates (MM-only variant, round 2c).
TAIL_RULE = os.environ.get('HEXUDON_ZHR_TAIL', 'geometric')
# Probe-compatibility switches used only by the Stage 0 check (tests/probe_compat.py); defaults are the spec rule.
CHECK_NEW_RISK, MEET_TIE, ARMS = True, 'far', None


class _Router(Router):
    """Router with the same Dijkstra (same order, same tie-breaks, same routes) on a cached adjacency list."""

    def __init__(self, board, roads):
        super().__init__(board, roads)
        self.adjacency = {}

    def adj(self, pos):
        row = self.adjacency.get(pos)
        if row is None:
            dur, fuel = self.board.costs(pos, self.roads)
            row = self.adjacency[pos] = (dur, fuel, tuple(self.board.neighbors(pos)))
        return row

    def route(self, source, target, *, economy=False):
        key = source, economy
        if key not in self.cache:
            dist, prev = {source: (0, 0)}, {}
            queue = [(0, 0, source)]
            while queue:
                primary, secondary, pos = heapq.heappop(queue)
                if dist[pos] != (primary, secondary):
                    continue
                dur, fuel, nbrs = self.adj(pos)
                c0, c1 = (fuel, dur) if economy else (dur, fuel)
                for direction, dest in nbrs:
                    candidate = primary + c0, secondary + c1
                    if candidate < dist.get(dest, (float('inf'), float('inf'))):
                        dist[dest] = candidate
                        prev[dest] = pos, direction
                        heapq.heappush(queue, (*candidate, dest))
            self.cache[key] = dist, prev
        return super().route(source, target, economy=economy)


def _trace(board, roads, agent, cmds):
    """Per command: (start, end, pos_before, pos_after)."""
    out, pos, t = [], agent.pos, 0
    for c in cmds:
        if c < 0:
            out.append((t, t - c, pos, pos))
            t -= c
        else:
            nxt = board.neighbor(pos, c)
            dur = board.costs(pos, roads)[0]
            out.append((t, t + dur, pos, nxt))
            pos, t = nxt, t + dur
    return out


def _pad(cmds, used, steps):
    cmds = list(cmds)
    if used < steps:
        cmds.append(-(steps - used))
    return cmds


def _padded(board, roads, agents, actions, steps):
    out = []
    for agent, cmds in zip(agents, actions):
        tr = _trace(board, roads, agent, cmds)
        out.append(_pad(cmds, tr[-1][1] if tr else 0, steps))
    return out


def _time(router, source, target):
    if source == target:
        return 0
    route = router.route(source, target)
    return route.time if route else FAR


def _tanker_time(router, ends, p):
    times = [_time(router, a.pos, ends[p].pos) for a in ends if a.kind == Kind.REFUEL]
    return min(times) if times else FAR


def at_risk(board, roads, start_agents, end_agents, next_steps, *, low=LOW, gate=GATE, router=None):
    """Patrols ending below low x tank that cannot reach any tanker on their own and are >= gate x next_steps away."""
    router = router or Router(board, roads)
    tankers = [a.pos for a in end_agents if a.kind == Kind.REFUEL]
    if not tankers:
        return []
    out = []
    for p, a in enumerate(end_agents):
        if a.kind != Kind.PATROL or a.fuel >= low * board.fuel_limit:
            continue
        need = FAR
        for t in tankers:
            if t == a.pos:
                need = 0
                break
            route = router.route(a.pos, t, economy=True)
            if route:
                need = min(need, route.fuel)
        if need <= a.fuel:
            continue
        if min(_time(router, t, a.pos) for t in tankers) < gate * next_steps:
            continue
        out.append(p)
    return sorted(out, key=lambda p: (end_agents[p].fuel, p))


def _walk(board, roads, cells, start_t, steps, fuel, patrol):
    """Follow cells from cells[0] while time (<= steps) and fuel allow. Returns (directions, end time)."""
    dirs, t, pos = [], start_t, cells[0]
    for nxt in cells[1:]:
        dur, cost = board.costs(pos, roads)
        if t + dur > steps or (patrol and cost > fuel):
            break
        dirs.append(next(d for d, n in board.neighbors(pos) if n == nxt))
        t += dur
        fuel -= cost if patrol else 0
        pos = nxt
    return dirs, t


def _bounds(board, roads, agent, cmds):
    tr = _trace(board, roads, agent, cmds)
    return [(0, agent.pos, 0)] + [(row[1], row[3], k + 1) for k, row in enumerate(tr)]


def _reverse_times(router, targets, limit):
    """Fastest time from every cell to the nearest target (costs charged on departure), pruned above limit."""
    dist = {c: 0 for c in targets}
    queue = [(0, c) for c in dist]
    heapq.heapify(queue)
    while queue:
        d, v = heapq.heappop(queue)
        if d > dist[v]:
            continue
        for _, u in router.adj(v)[2]:
            nd = d + router.adj(u)[0]
            if nd <= limit and nd < dist.get(u, FAR):
                dist[u] = nd
                heapq.heappush(queue, (nd, u))
    return dist


def _meeting(board, roads, router, bounds, cmds, cells, steps):
    """Latest tanker command boundary t from which some cell of cells is reachable by the day end, then the farthest
    such cell. Returns (t, m, tanker actions) or None."""
    reach = _reverse_times(router, cells, steps)
    for t, pos, n in reversed(bounds):
        if t + reach.get(pos, FAR) > steps:
            continue
        for m in (range(len(cells) - 1, -1, -1) if MEET_TIE == 'far' else range(len(cells))):
            if cells[m] == pos:
                return t, m, _pad(cmds[:n], t, steps)
            route = router.route(pos, cells[m])
            if route is not None and t + route.time <= steps:
                return t, m, _pad(list(cmds[:n]) + list(route.directions), t + route.time, steps)
    return None


def _changed(old, new):
    total = 0
    for a, b in zip(old, new):
        if a != b:
            k = 0
            while k < min(len(a), len(b)) and a[k] == b[k]:
                k += 1
            total += len(a) - k + len(b) - k
    return total


def _first_arrivals(board, tr):
    seen, idx = set(), []
    for k, (_, _, before, after) in enumerate(tr):
        if after in board.spots and after not in seen and before != after:
            seen.add(after)
            idx.append(k)
    return idx


def repair_day(board, agents, roads, steps, actions, next_steps, *, keep_servings=0, collected=None, low=LOW,
               gate=GATE, min_gain=MIN_GAIN, max_changes=MAX_CHANGES):
    """Returns (actions, info); actions is the input list object itself when nothing fired."""
    t0 = time.monotonic()
    router = _Router(board, roads)
    before = set(collected or ())
    current = _padded(board, roads, agents, actions, steps)
    base = simulate_day(board, agents, roads, current, steps)

    def key(res):
        return len(before | res.brands), len(res.brands)

    base_key, base_serv = key(base), base.servings

    def same_today(res):
        return key(res) == base_key and 0 <= base_serv - res.servings <= keep_servings

    def risk_of(res):
        return at_risk(board, roads, agents, res.agents, next_steps, low=low, gate=gate, router=router)

    tankers = [j for j, a in enumerate(agents) if a.kind == Kind.REFUEL]
    res = base
    risk0 = risk_of(res)
    info = {'fired': False, 'at_risk': risk0, 'changes': [], 'tried': 0, 'rejected': {}}

    def reject(why):
        info['rejected'][why] = info['rejected'].get(why, 0) + 1
    tried, used = set(), set()
    while len(info['changes']) < max_changes:
        risk = risk_of(res)
        todo = [p for p in risk if p not in tried]
        if not todo:
            break
        p = todo[0]
        tried.add(p)
        dist_before = _tanker_time(router, res.agents, p)
        best = None

        def consider(arm, j, cand, extra):
            nonlocal best
            if ARMS is not None and arm not in ARMS:
                return
            info['tried'] += 1
            try:
                out = simulate_day(board, agents, roads, cand, steps)
            except InvalidPlan:
                return reject(arm + ':invalid')
            if not same_today(out):
                return reject(arm + ':key')
            if CHECK_NEW_RISK and any(q != p and q not in risk for q in risk_of(out)):
                return reject(arm + ':new_risk')
            full = out.agents[p].fuel >= board.fuel_limit
            dist_after = _tanker_time(router, out.agents, p)
            if not full and dist_before - dist_after < min_gain:
                return reject(arm + ':gain')
            score = (full, dist_before - dist_after, -_changed(current, cand))
            accepted.add(j)
            if best is None or score > best[0]:
                best = (score, cand, out, dict(extra, arm=arm, tanker=j, dist_after=dist_after))

        tr_p = _trace(board, roads, agents[p], current[p])
        arrivals = _first_arrivals(board, tr_p)
        bounds = {j: _bounds(board, roads, agents[j], current[j]) for j in tankers}
        picked, accepted = set(), set()  # tankers with an accepted candidate for p (TAIL is tried for the others)
        free = [j for j in tankers if j not in used]  # a tanker moved for one patrol is not moved again today
        for k in (0, 1, 2):
            if k > len(arrivals):
                break
            n = len(current[p]) if k == 0 else arrivals[len(arrivals) - k]
            while n and current[p][n - 1] < 0:
                n -= 1
            kept = current[p][:n]
            t_p = tr_p[n - 1][1] if n else 0
            pos_p = tr_p[n - 1][3] if n else agents[p].pos
            test = [list(a) for a in current]
            test[p] = _pad(kept, t_p, steps)
            try:
                frames = simulate_day(board, agents, roads, test, steps, capture=True).frames
            except InvalidPlan:
                continue
            fuel_p = frames[t_p]['agents'][p]['fuel']
            for j in free:
                route = router.route(pos_p, res.agents[j].pos, economy=True)
                cells = route.cells if route else (pos_p,)
                dirs, _ = _walk(board, roads, cells, t_p, steps, fuel_p, True)
                pick = _meeting(board, roads, router, bounds[j], current[j], cells[:len(dirs) + 1], steps)
                if pick is None:
                    continue
                tstar, m, tanker_cmds = pick
                picked.add(j)
                walk_dirs = dirs[:m]
                t_end = t_p + sum(board.costs(c, roads)[0] for c in cells[:m])
                cand = [list(a) for a in current]
                cand[p] = _pad(list(kept) + walk_dirs, t_end, steps)
                cand[j] = tanker_cmds
                consider(f'MM{k}', j, cand, {'tstar': tstar, 'meet': cells[m], 'walk': m})
        p_end = res.agents[p].pos
        for j in (free if TAIL_RULE != 'off' else ()):
            if TAIL_RULE == 'accepted' and j in accepted or TAIL_RULE == 'strict' and j in picked:
                continue
            if TAIL_RULE == 'geometric' and _time(router, agents[j].pos, p_end) <= steps:
                continue  # a full meeting from the day start exists: MMk covers this tanker
            bj, cmds = bounds[j], current[j]

            def exact(n):
                cand = [list(a) for a in current]
                cand[j] = _pad(cmds[:n], bj[n][0], steps)
                try:
                    return same_today(simulate_day(board, agents, roads, cand, steps))
                except InvalidPlan:
                    return False
            lo, hi = 0, len(cmds)  # hi is exact (the full plan); find the smallest exact boundary by bisection
            while lo < hi:
                mid = (lo + hi) // 2
                if exact(mid):
                    hi = mid
                else:
                    lo = mid + 1
            t_cut, pos_cut, n_cut = bj[hi]
            route = router.route(pos_cut, p_end)
            if route is None:
                continue
            dirs, t_end = _walk(board, roads, route.cells, t_cut, steps, 0, False)
            if not dirs:
                continue
            cand = [list(a) for a in current]
            cand[j] = _pad(list(cmds[:n_cut]) + dirs, t_end, steps)
            consider('TAIL', j, cand, {'tstar': t_cut, 'walk': len(dirs)})
        if best is None:
            continue
        _, current, res, extra = best
        used.add(extra['tanker'])
        info['changes'].append(dict(extra, patrol=p, dist_before=dist_before, p_end_fuel=res.agents[p].fuel))
    info['secs'] = round(time.monotonic() - t0, 4)
    if not info['changes']:
        return actions, info
    first = info['changes'][0]
    info.update(fired=True, **{k: first.get(k) for k in ('patrol', 'arm', 'tanker', 'tstar', 'dist_before',
                                                          'dist_after', 'p_end_fuel')})
    return current, info
