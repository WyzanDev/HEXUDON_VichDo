"""Independent patrol ruin/repair under a fixed, simulator-checked tanker plan."""
import os
import random

from .hybrid import HybridPlan, visits_from_actions
from .patrol_dp import command_boundaries, prefix_commands, refuel_boundaries
from .route_master import observed_rendezvous
from .simulator import InvalidPlan, simulate_day


# Step 3 (goal7 pkg-cpp2, 25/11/2026): exact incremental route lengths for the 2-opt and cheapest-insertion loops
# (integer sums, same candidate order, same rng draws). A missing leg (unreachable pair) takes the reference code path,
# which raises exactly where the reference raises. HEXUDON_FAST_PATROL_LOCAL=0 restores the reference loops.
FAST = os.environ.get('HEXUDON_FAST_PATROL_LOCAL', '1') != '0'


def _fast_legs(source, route, leg):
    """Forward legs of [source, *route] as (time, fuel) prefix sums, or None when a leg is missing."""
    nodes = [source, *route]
    times, fuels = [0], [0]
    for a, b in zip(nodes, nodes[1:]):
        r = leg(a, b)
        if r is None:
            return None
        times.append(times[-1] + r.time)
        fuels.append(fuels[-1] + r.fuel)
    return nodes, times, fuels


def _fast_insert(fast, source, trial, target, index, leg):
    """length(trial[:index] + [target] + trial[index:]) from the prefix sums; None if a new leg is missing."""
    nodes, times, fuels = fast
    first = leg(nodes[index], target)
    if first is None:
        return None
    time, used = times[-1] + first.time, fuels[-1] + first.fuel
    if index < len(trial):
        second = leg(target, nodes[index + 1])
        if second is None:
            return None
        time += second.time - (times[index + 1] - times[index])
        used += second.fuel - (fuels[index + 1] - fuels[index])
    return time, used


def _fast_optimize(source, route, leg):
    """The reference 2-opt loop with O(1) candidate lengths; None when any needed leg is missing."""
    current = list(route)
    for _ in range(8):
        m = len(current)
        fast = _fast_legs(source, current, leg)
        if fast is None:
            return None
        nodes, ft, ff = fast
        # backward legs current[t] -> current[t-1], prefix sums over t = 1..m-1
        bt, bf = [0, 0], [0, 0]
        for t in range(1, m):
            r = leg(current[t], current[t - 1])
            if r is None:
                return None
            bt.append(bt[-1] + r.time)
            bf.append(bf[-1] + r.fuel)
        old = ft[-1], ff[-1]
        choice, score = current, old
        for a in range(m):
            for b in range(a + 2, m + 1):
                head = leg(nodes[a], current[b - 1])
                if head is None:
                    return None
                time = ft[a] + head.time + bt[b] - bt[a + 1]
                used = ff[a] + head.fuel + bf[b] - bf[a + 1]
                if b < m:
                    tail = leg(current[a], current[b])
                    if tail is None:
                        return None
                    time += tail.time + ft[m] - ft[b + 1]
                    used += tail.fuel + ff[m] - ff[b + 1]
                value = time, used
                if value < score:
                    choice, score = current[:a] + list(reversed(current[a:b])) + current[b:], value
        if choice is current:
            break
        current = choice
    return current


def refine(board, agents, roads, steps, incumbent, decoder, *, iterations=8, seed=0, refuel_boundary_detection=False):
    rng = random.Random(seed ^ 0x94D049BB133111EB)
    points = sorted(p for p, spot in board.spots.items() if spot.stocks > 0)
    best, evaluated, accepted, invalid = incumbent, 0, 0, 0
    for i in decoder.patrols:
        actions = [list(row) for row in best.actions]
        trace = simulate_day(board, agents, roads, actions, steps, capture=True)
        boundaries = command_boundaries(board, agents[i], roads, actions[i], steps)
        prefixes = [boundaries[0]]
        refills = refuel_boundaries(board, agents[i], roads, actions[i], trace.frames, i,
                                    account_for_spending=refuel_boundary_detection)
        if refills and refills[0][1] < steps:
            prefixes.append(refills[0])
        for prefix_index, prefix_time, source in prefixes:
            fuel = trace.frames[prefix_time]['agents'][i]['fuel']
            if any(a.kind == 1 and a.pos == source for a in agents) and prefix_time == 0:
                fuel = board.fuel_limit
            budget = steps-prefix_time
            # Extract actual suffix pickups in trajectory order, including points
            # incidentally crossed by the old geometric route.
            visited = {f['agents'][i]['cell'] for f in trace.frames[1:prefix_time+1]}
            visited.add(source)
            row = []
            for frame in trace.frames[prefix_time+1:]:
                p = frame['agents'][i]['cell']
                if p in board.spots and p not in visited:
                    visited.add(p)
                    row.append(p)
            fixed = {f['agents'][i]['cell'] for f in trace.frames[1:prefix_time+1]} | {source}
            costs = {}

            def leg(a, b):
                if (a,b) not in costs:
                    costs[a,b] = decoder.router.route(a,b)
                return costs[a,b]

            def length(route):
                nodes = [source, *route]
                edges = [leg(a,b) for a,b in zip(nodes,nodes[1:])]
                return sum(r.time for r in edges), sum(r.fuel for r in edges)

            def optimize(route):
                if FAST:
                    found = _fast_optimize(source, route, leg)
                    if found is not None:
                        return found
                return optimize_reference(route)

            def optimize_reference(route):
                current = list(route)
                for _ in range(8):
                    old = length(current)
                    choice, score = current, old
                    for a in range(len(current)):
                        for b in range(a+2,len(current)+1):
                            changed = current[:a]+list(reversed(current[a:b]))+current[b:]
                            value = length(changed)
                            if value < score:
                                choice, score = changed, value
                    if choice is current:
                        break
                    current = choice
                return current

            for iteration in range(iterations):
                trial = list(row)
                if iteration and trial:
                    removed = set(rng.sample(trial, max(1,len(trial)//4)))
                    trial = [p for p in trial if p not in removed]
                trial = optimize(trial)
                while True:
                    options = []
                    fast = _fast_legs(source, trial, leg) if FAST else None
                    for target in points:
                        if target in trial or target in fixed:
                            continue
                        for index in range(len(trial)+1):
                            if fast is not None:
                                found = _fast_insert(fast, source, trial, target, index, leg)
                                if found is not None:
                                    time, used = found
                                    if time <= budget and used <= fuel:
                                        options.append((time + (rng.random()*4 if iteration else 0),used,target,index))
                                    continue
                            changed = trial[:index]+[target]+trial[index:]
                            time, used = length(changed)
                            if time <= budget and used <= fuel:
                                options.append((time + (rng.random()*4 if iteration else 0),used,target,index))
                    if not options:
                        break
                    _,_,target,index = min(options)
                    trial.insert(index,target)
                trial = optimize(trial)
                time, used = length(trial)
                if time > budget or used > fuel:
                    continue
                commands = prefix_commands(actions[i], boundaries, prefix_index, prefix_time)
                previous = source
                for target in trial:
                    commands.extend(leg(previous,target).directions)
                    previous = target
                proposed = [list(r) for r in actions]
                proposed[i] = commands
                evaluated += 1
                try:
                    result = simulate_day(board, agents, roads, proposed, steps, capture=True)
                except InvalidPlan:
                    invalid += 1
                    continue
                meetings = observed_rendezvous(result, agents)
                result.frames.clear()
                candidate = HybridPlan(proposed,result,meetings)
                if decoder.key(candidate) > decoder.key(best):
                    best = candidate
                    accepted += 1
    return best, {'evaluated': evaluated, 'improvements': accepted, 'invalid_candidates': invalid,
                  'status': 'fixed-tanker patrol ruin/repair with current-day full simulation'}
