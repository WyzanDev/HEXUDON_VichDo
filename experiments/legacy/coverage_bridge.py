"""Find next-day cover starts, then route today's fleet to those endpoints."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT/'artifacts/coverage-20261114/deps')]
from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from hexudon.core.models import Kind
from hexudon.core.simulator import InvalidPlan, simulate_day, next_roads
from hexudon.tanker.tanker_timeline import TankerScheduler
from hexudon.solvers.hybrid import CachedRouter


def routes(board, roads, agents, steps, *, starts=None, ends=None, capacities=None, seconds=1, variant=0,
           prices=None, start_times=None, required_shops=None, cover_brands=False, minimum_brands=None):
    points = sorted(p for p, s in board.spots.items()
                    if s.stocks > 0 and (required_shops is None or p in required_shops))
    count = len(agents)
    origins = starts if starts is not None else [None] * count
    endpoints = ends if ends is not None else [None] * count
    nodes = [*points, *origins, *endpoints]
    manager = pywrapcp.RoutingIndexManager(len(nodes), count,
                                          list(range(len(points), len(points)+count)),
                                          list(range(len(points)+count, len(nodes))))
    routing = pywrapcp.RoutingModel(manager)
    if prices:
        from practice_trajectory import Metric
        router = Metric(board, roads, prices)
    else:
        router = CachedRouter(board, roads)
    costs = {}
    for a in set(nodes) - {None}:
        for b in set(nodes) - {None}:
            costs[a,b] = router.route(a,b)
    def duration(a,b):
        source, target = nodes[manager.IndexToNode(a)], nodes[manager.IndexToNode(b)]
        if source is None or target is None:return 0
        path=costs[source,target]
        return path.time if path else steps+1
    def fuel(a,b):
        source, target = nodes[manager.IndexToNode(a)], nodes[manager.IndexToNode(b)]
        if source is None or target is None:return 0
        path=costs[source,target]
        return path.fuel if path else 2*steps+1
    ti=routing.RegisterTransitCallback(duration)
    fi=routing.RegisterTransitCallback(fuel)
    routing.SetArcCostEvaluatorOfAllVehicles(ti)
    routing.AddDimension(ti,0,steps,start_times is None,'Time')
    if start_times is not None:
        if len(start_times) != count or any(not 0 <= time <= steps for time in start_times):
            raise ValueError('One start time inside the day is required for each vehicle')
        for vehicle, time in enumerate(start_times):
            routing.GetDimensionOrDie('Time').CumulVar(routing.Start(vehicle)).SetValue(time)
    routing.GetDimensionOrDie('Time').SetGlobalSpanCostCoefficient((1,10,50)[variant%3])
    routing.AddDimensionWithVehicleCapacity(fi,0,capacities or [board.fuel_limit]*count,True,'Fuel')
    groups = {}
    for index, position in enumerate(points):
        key = board.spots[position].brand if cover_brands or minimum_brands is not None else index
        groups.setdefault(key, []).append(manager.NodeToIndex(index))
    for indices in groups.values():
        routing.AddDisjunction(indices, 1_000_000, 1)
    required = len(groups) if minimum_brands is None else minimum_brands
    if type(required) is not int or not 0 <= required <= len(groups):
        raise ValueError('Minimum brand coverage must be between zero and the available brand count')
    if minimum_brands is not None:
        active = [routing.ActiveVar(index) for indices in groups.values() for index in indices]
        routing.solver().Add(routing.solver().Sum(active) >= required)
    params=pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy=(
        routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION,
        routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC,
        routing_enums_pb2.FirstSolutionStrategy.SAVINGS)[variant%3]
    params.local_search_metaheuristic=routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    params.time_limit.FromMilliseconds(int(seconds*1000))
    solution=routing.SolveWithParameters(params)
    if solution is None:return None
    covered = sum(any(solution.Value(routing.NextVar(index)) != index for index in indices)
                  for indices in groups.values())
    if covered < required:
        return None
    paths=[]
    for v in range(count):
        index=routing.Start(v)
        order=[]
        while not routing.IsEnd(index):
            index=solution.Value(routing.NextVar(index))
            target=nodes[manager.IndexToNode(index)]
            if target is not None and (not order or order[-1]!=target):
                order.append(target)
        origin = origins[v]
        if origin is None:
            origin = order[0] if order else agents[v].pos
        commands=[]
        previous=origin
        for target in order:
            commands.extend(costs[previous,target].directions)
            previous=target
        paths.append((origin, previous, commands))
    return paths


def bridge(board, state, day, guess_roads, *, seconds=1.2, variant=0, traffic_scale=0):
    if day+1>=len(board.day_steps):return []
    roads=next_roads(board,state.traffic)
    patrols=[i for i,a in enumerate(state.agents) if a.kind==Kind.PATROL]
    cars=[state.agents[i] for i in patrols]
    tomorrow=routes(board,guess_roads,cars,board.day_steps[day+1],seconds=seconds,variant=variant)
    if tomorrow is None:return []
    prices = {}
    for source, _, commands in tomorrow:
        position = source
        for command in commands:
            if board.cells[position] == 1:
                prices[position] = prices.get(position, 0) + traffic_scale
            position = board.neighbor(position, command)
    ends=[r[0] for r in tomorrow]
    from itertools import permutations
    # Match today's vehicle locations to the proposed terminal regions.
    router=CachedRouter(board,roads)
    assignments=sorted(permutations(ends),key=lambda ps:sum(router.route(a.pos,p).time for a,p in zip(cars,ps)))
    results=[]
    for assignment in assignments[:3]:
        today=routes(board,roads,cars,board.day_steps[day],starts=[a.pos for a in cars],
                     ends=list(assignment),capacities=[board.fuel_limit]*len(cars),
                     seconds=seconds,variant=variant,prices=prices)
        if today is None:continue
        actions=[[] for _ in state.agents]
        for i,(_,_,commands) in zip(patrols,today):
            actions[i]=commands
        scheduler=TankerScheduler(board,roads,board.day_steps[day],{p:1 for p in roads})
        plan=scheduler.plan(state.agents,actions,target_fuel=board.fuel_limit,fuel_weight=5)
        if plan is None:continue
        result=simulate_day(board,state.agents,roads,plan,board.day_steps[day])
        results.append(plan)
    return results
