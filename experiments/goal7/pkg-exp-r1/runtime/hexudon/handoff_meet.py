"""H-HM research (goal7, 18/11/2026): no-loss handoff meeting before a patrol's final leg.

A patrol that would end the day far from the tanker with little fuel waits w steps at a cell m on its own route (time
taken from its trailing idle time, so its route and collections are unchanged, only delayed), while the tanker, after
its last scheduled command, drives to m and refuels it there. The fleet replay must keep today's (brands, servings)
exactly; among valid edits the one with the largest gain in clipped fuel of far patrols is kept. Repeated greedily
for several patrols. Opponent traffic and other patrols are untouched.
"""
from .hybrid import CachedRouter
from .models import Kind
from .simulator import InvalidPlan, simulate_day


def timeline(board, roads, agent, commands):
    """(start time, cell) of every command and the end time."""
    pos, t, out = agent.pos, 0, []
    for c in commands:
        out.append((t, pos))
        if c < 0:
            t += -c
        else:
            t += board.costs(pos, roads)[0]
            pos = board.neighbor(pos, c)
    return out, t, pos


def directions(board, cells):
    out = []
    for a, b in zip(cells, cells[1:]):
        d = next(d for d in range(6) if board.neighbor(a, d) == b)
        out.append(d)
    return out


def refine(board, agents, roads, steps, actions, *, far=25, low_share=0.35, max_patrols=3, max_points=60):
    patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
    tankers = [i for i, a in enumerate(agents) if a.kind == Kind.REFUEL]
    info = {'status': 'skip', 'edits': []}
    if len(tankers) != 1 or not patrols or steps <= 0:
        return actions, info
    tk = tankers[0]
    router = CachedRouter(board, roads)
    try:
        base = simulate_day(board, agents, roads, actions, steps)
    except InvalidPlan:
        return actions, info
    target = (base.brands, base.servings)
    low = board.fuel_limit * low_share

    def dist(u, v):
        if u == v:
            return 0
        r = router.route(u, v)
        return r.time if r else 10**6

    def value(result):
        """Usable fuel of patrols ending far from the tanker (clipped), then total patrol fuel."""
        tpos = result.agents[tk].pos
        far_fuel = sum(min(result.agents[i].fuel, board.fuel_limit) for i in patrols
                       if dist(result.agents[i].pos, tpos) > far)
        stranded = sum(1 for i in patrols if dist(result.agents[i].pos, tpos) > far and result.agents[i].fuel < low)
        return (-stranded, far_fuel, sum(result.agents[i].fuel for i in patrols))

    current, current_result = [list(r) for r in actions], base
    current_value = value(base)
    for _ in range(max_patrols):
        tpos_end = current_result.agents[tk].pos
        needy = [i for i in patrols if dist(current_result.agents[i].pos, tpos_end) > far
                 and current_result.agents[i].fuel < low]
        if not needy:
            break
        best = None
        # The tanker's free time: drop its trailing wait.
        trow = current[tk]
        tcore = trow[:-1] if trow and trow[-1] < 0 else trow
        _, t_free, z = timeline(board, roads, agents[tk], tcore)
        for i in needy:
            row = current[i]
            slack = -row[-1] if row and row[-1] < 0 else 0
            core = row[:-1] if slack else row
            starts, _, _ = timeline(board, roads, agents[i], core)
            points = starts[-max_points:]
            for k_rel, (t_m, m) in enumerate(points):
                k = len(starts) - len(points) + k_rel
                route = router.route(z, m) if z != m else None
                if z != m and route is None:
                    continue
                arrive = t_free + (route.time if route else 0)
                wait = max(0, arrive - t_m)
                if wait > slack:
                    continue
                new_i = core[:k] + ([-wait] if wait else []) + core[k:]
                rest = slack - wait
                if rest:
                    new_i = new_i + [-rest]
                new_t = tcore + (directions(board, route.cells) if route else [])
                used = arrive
                if used > steps:
                    continue
                if steps - used:
                    new_t = new_t + [-(steps - used)]
                cand = [list(r) for r in current]
                cand[i], cand[tk] = new_i, new_t
                try:
                    res = simulate_day(board, agents, roads, cand, steps)
                except InvalidPlan:
                    continue
                if (res.brands, res.servings) != target:
                    continue
                v = value(res)
                if v > current_value and (best is None or v > best[0]):
                    best = (v, cand, res, i, m, wait)
        if best is None:
            break
        current_value, current, current_result = best[0], best[1], best[2]
        info['edits'].append({'patrol': best[3], 'cell': best[4], 'wait': best[5], 'value': list(best[0])})
        # The tanker is now committed until its new meeting; only one edit per tanker free window is attempted.
        break
    info['status'] = 'improved' if info['edits'] else 'kept'
    info['value'] = list(current_value)
    return current, info
