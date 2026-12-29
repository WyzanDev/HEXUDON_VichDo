"""Research (19/11, flag HEXUDON_PARK=<share>): after a tanker's last meeting of the day, drive it to the day-end
cell of the lowest-fuel patrol (end fuel < share * tank), so that patrol is refilled at day end (co-location) or
tomorrow starts next to the tanker. Patrol commands are untouched; the change is kept only if today's types,
servings and brands are unchanged or better."""
from .models import Kind
from .routing import Router
from .simulator import simulate_day


def _cut(board, roads, start, commands, until):
    """Prefix of commands ending at time >= until (split a wait if needed); returns (prefix, pos, time)."""
    pos, t, out = start, 0, []
    for cmd in commands:
        if t >= until:
            break
        if cmd < 0:
            if t - cmd > until:
                out.append(-(until - t)); t = until; break
            out.append(cmd); t -= cmd
        else:
            out.append(cmd); t += board.costs(pos, roads)[0]; pos = board.neighbor(pos, cmd)
    return out, pos, t


def park_tankers(board, agents, roads, actions, steps, share):
    base = simulate_day(board, agents, roads, actions, steps, capture=True)
    frames = base.frames
    end = frames[-1]['agents']
    tankers = [i for i, a in enumerate(agents) if a.kind == Kind.REFUEL]
    low = sorted((end[i]['fuel'], i) for i, a in enumerate(agents)
                 if a.kind == Kind.PATROL and end[i]['fuel'] < share * board.fuel_limit
                 and end[i]['cell'] not in {end[t]['cell'] for t in tankers})
    if not tankers or not low:
        return actions, {'park': 'none'}
    router = Router(board, roads)
    new = [list(r) for r in actions]
    taken, info = set(), []
    for t in tankers:
        meets = [k for k, fr in enumerate(frames)
                 if any(a['type'] == 'patrol' and a['cell'] == fr['agents'][t]['cell'] for a in fr['agents'])]
        last = max(meets) if meets else 0
        prefix, pos, time = _cut(board, roads, agents[t].pos, actions[t], last)
        left = steps - time
        best = None
        for fuel, p in low:
            if p in taken:
                continue
            route = router.route(pos, end[p]['cell'])
            if route is None:
                continue
            key = (route.time > left, fuel, route.time)
            if best is None or key < best[0]:
                best = (key, p, route)
        if best is None:
            continue
        _, p, route = best
        # R9park2 (19/11): do not abandon other weak patrols - the tanker's day-end time to the farthest other patrol
        # with fuel < half a tank must not grow.
        others = [end[q]['cell'] for q in range(len(agents)) if agents[q].kind == Kind.PATROL and q != p
                  and end[q]['fuel'] < 0.5 * board.fuel_limit]
        if others:
            far0 = max(router.route(end[t]['cell'], o).time if router.route(end[t]['cell'], o) else 10**6 for o in others)
            dest = route.cells[min(len(route.cells) - 1, len([d for d in route.directions]))]
        else:
            far0 = None
        tail, used = [], 0
        cur = pos
        for d in route.directions:
            c = board.costs(cur, roads)[0]
            if used + c > left:
                break
            tail.append(d); used += c; cur = board.neighbor(cur, d)
        if left - used > 0:
            tail.append(-(left - used))
        if far0 is not None:
            r2 = Router(board, roads)
            far1 = max(r2.route(cur, o).time if r2.route(cur, o) else 10**6 for o in others)
            if far1 > far0:
                continue
        new[t] = prefix + tail
        taken.add(p)
        info.append({'tanker': t, 'patrol': p, 'fuel': fuel, 'reach': cur == end[p]['cell'], 'from_step': time})
    if not info:
        return actions, {'park': 'unreachable'}
    try:
        trial = simulate_day(board, agents, roads, new, steps)
    except Exception as error:
        return actions, {'park': 'invalid', 'error': repr(error)[:120]}
    if len(trial.brands) < len(base.brands) or trial.servings < base.servings or not base.brands <= trial.brands:
        return actions, {'park': 'worse'}
    return new, {'park': 'applied', 'moves': info}
