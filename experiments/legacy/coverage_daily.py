"""Cover the day's missing shops after preserving observed tanker contacts."""
from pathlib import Path
import sys

from hexudon.core.models import Kind
from hexudon.patrol.patrol_dp import command_boundaries
from hexudon.core.simulator import InvalidPlan, simulate_day
from hexudon.tanker.tanker_timeline import TankerScheduler


def covering_actions(board, agents, roads, steps, router, incumbent, *, seconds=1.0, variant=0,
                     allow_full=False, next_steps=0, cover_brands=False):
    root = Path(__file__).resolve().parents[2]
    package = root / 'artifacts/coverage-20261114/deps'
    if str(package) not in sys.path:
        sys.path.insert(0, str(package))
    from ortools.constraint_solver import pywrapcp, routing_enums_pb2

    patrols = [i for i, agent in enumerate(agents) if agent.kind == Kind.PATROL]
    trace = simulate_day(board, agents, roads, incumbent, steps, capture=True)
    prefixes, origins, times, fuels = [], [], [], []
    covered = set()
    for i in patrols:
        checkpoints = [command_boundaries(board, agents[i], roads, incumbent[i], steps)[0]]
        for left, right in zip(trace.frames, trace.frames[1:]):
            if right['agents'][i]['fuel'] > left['agents'][i]['fuel']:
                checkpoints.extend(row for row in command_boundaries(board, agents[i], roads, incumbent[i], steps)
                                   if row[1] == right['step'] and row[1] < steps)
                if len(checkpoints) > 1:
                    break
        index, time, source = checkpoints[-1] if variant < 3 else checkpoints[0]
        prefixes.append(incumbent[i][:index])
        origins.append(source)
        times.append(time)
        fuels.append(trace.frames[time]['agents'][i]['fuel'])
        covered.update(frame['agents'][i]['cell'] for frame in trace.frames[1:time+1])

    covered_brands = {board.spots[p].brand for p in covered if p in board.spots}
    points = sorted(p for p, spot in board.spots.items() if spot.stocks > 0 and p not in covered
                    and (not cover_brands or spot.brand not in covered_brands))
    if (not cover_brands and len(points) > 63) or not patrols:
        return []
    nodes = [*points, *origins, None]
    end = len(nodes) - 1
    manager = pywrapcp.RoutingIndexManager(len(nodes), len(patrols),
                                          list(range(len(points), end)), [end] * len(patrols))
    routing = pywrapcp.RoutingModel(manager)
    matrix = {(source, target): router.route(source, target)
              for source in set(nodes) - {None} for target in points}

    def duration(a, b):
        source, target = nodes[manager.IndexToNode(a)], nodes[manager.IndexToNode(b)]
        if target is None:
            return 0
        path = matrix.get((source, target))
        return path.time if path else steps + 1

    def fuel(a, b):
        source, target = nodes[manager.IndexToNode(a)], nodes[manager.IndexToNode(b)]
        if target is None:
            return 0
        path = matrix.get((source, target))
        return path.fuel if path else 2 * steps + 1

    groups = {}
    for point_index, position in enumerate(points):
        key = board.spots[position].brand if cover_brands else point_index
        groups.setdefault(key, []).append(manager.NodeToIndex(point_index))
    for indices in groups.values():
        routing.AddDisjunction(indices, 1_000_000, 1)
    time_index = routing.RegisterTransitCallback(duration)
    fuel_index = routing.RegisterTransitCallback(fuel)
    routing.SetArcCostEvaluatorOfAllVehicles(time_index)
    routing.AddDimension(time_index, 0, steps, False, 'Time')
    time_dimension = routing.GetDimensionOrDie('Time')
    time_dimension.SetGlobalSpanCostCoefficient((1, 10, 50)[variant % 3])
    routing.AddDimensionWithVehicleCapacity(fuel_index, 0, fuels, True, 'Fuel')
    for v in range(len(patrols)):
        time_dimension.CumulVar(routing.Start(v)).SetValue(times[v])

    parameters = pywrapcp.DefaultRoutingSearchParameters()
    parameters.first_solution_strategy = (
        routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION,
        routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC,
        routing_enums_pb2.FirstSolutionStrategy.SAVINGS,
    )[variant % 3]
    parameters.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    parameters.time_limit.FromMilliseconds(int(seconds * 1000))
    solution = routing.SolveWithParameters(parameters)
    if solution is None:
        return []
    actions = [list(row) for row in incumbent]
    for v, i in enumerate(patrols):
        actions[i] = list(prefixes[v])
        idx = routing.Start(v)
        previous = origins[v]
        while not routing.IsEnd(idx):
            idx = solution.Value(routing.NextVar(idx))
            if routing.IsEnd(idx):
                break
            target = nodes[manager.IndexToNode(idx)]
            actions[i].extend(matrix[previous, target].directions)
            previous = target
    try:
        outcome = simulate_day(board, agents, roads, actions, steps)
    except InvalidPlan:
        return []
    results = []
    available = {spot.brand for spot in board.spots.values() if spot.stocks > 0}
    if len(outcome.brands) > len(trace.brands) or (allow_full and outcome.brands == available):
        results.append(actions)
    if allow_full and outcome.brands == available:
        scheduler = TankerScheduler(board, roads, steps, {p: 1 for p in roads})
        for factor in (1.0, 1.4):
            planned = scheduler.plan(agents, actions,
                                     target_fuel=min(board.fuel_limit, int(next_steps * factor)),
                                     fuel_weight=4)
            if planned is not None:
                results.append(planned)
    return results
