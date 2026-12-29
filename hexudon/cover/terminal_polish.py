"""Spend idle suffix steps on useful endpoints, checked against the whole fleet."""
from hexudon.solvers.hybrid import HybridPlan
from hexudon.core.models import Kind
from hexudon.patrol.patrol_dp import command_boundaries
from hexudon.cover.route_master import observed_rendezvous
from hexudon.core.simulator import InvalidPlan, simulate_day


def reposition(board, agents, roads, steps, incumbent, decoder, *, rounds=1):
    best, evaluated, improved = incumbent, 0, 0
    for _ in range(rounds):
        changed = False
        for i, agent in enumerate(agents):
            if agent.kind != Kind.PATROL:
                continue
            actions = [list(row) for row in best.actions]
            commands = actions[i]
            cut = len(commands)
            while cut and commands[cut-1] < 0:
                cut -= 1
            boundary = next(b for b in command_boundaries(board, agent, roads, commands, steps) if b[0] == cut)
            _, time, source = boundary
            if time >= steps:
                continue
            trace = simulate_day(board, agents, roads, actions, steps, capture=True)
            fuel = trace.frames[time]['agents'][i]['fuel']
            for target in sorted(board.spots):
                if target == source:
                    continue
                route = decoder.router.feasible(source, target, steps-time, fuel)
                if route is None:
                    continue
                candidate_actions = [list(row) for row in actions]
                candidate_actions[i] = commands[:cut] + list(route.directions)
                evaluated += 1
                try:
                    result = simulate_day(board, agents, roads, candidate_actions, steps, capture=True)
                except InvalidPlan:
                    continue
                meetings = observed_rendezvous(result, agents)
                result.frames.clear()
                candidate = HybridPlan(candidate_actions, result, meetings)
                if decoder.key(candidate) > decoder.key(best):
                    best, changed = candidate, True
                    improved += 1
        if not changed:
            break
    return best, {'evaluated': evaluated, 'improvements': improved,
                  'future_day_rollouts': 0, 'status': 'full current-day simulator checked'}
