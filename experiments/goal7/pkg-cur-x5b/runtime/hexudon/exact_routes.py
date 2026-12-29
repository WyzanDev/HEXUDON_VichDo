"""Exact single-patrol orienteering routes as a polish step for the competition planner.

On boards where every spot holds at least one serving per patrol, patrols never compete for stock and the
day's pickups are bounded by the sum of independent single-patrol orienteering values. For each patrol a
native branch-and-bound (experiments/native/orienteer_paths.cpp, knapsack bound on cheapest entries)
finds the best route on the day's shortest-time metric, plus the best route ending at each spot. The
step then swaps one patrol at a time to a better route, re-plans the tanker with the existing timeline
scheduler and keeps the fleet only if the full simulator confirms a higher planning key. Fuel and brand
coverage are therefore always checked by the simulator, never assumed.
"""
from __future__ import annotations
from . import buildprof

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import subprocess

from .hybrid import HybridPlan
from .models import Kind
from .route_master import observed_rendezvous
from .simulator import InvalidPlan, simulate_day

_BINARY = None


def ensure_native():
    global _BINARY
    if _BINARY is None:
        root = Path(__file__).resolve().parents[1]
        source = buildprof.src(root, 'orienteer_paths.cpp')
        digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
        binary = buildprof.bindir(root, 'next') / ('orienteer-paths-' + digest)
        binary.parent.mkdir(parents=True, exist_ok=True)
        if not binary.exists():
            temporary = binary.with_name(binary.name + f'.building-{os.getpid()}')
            subprocess.run(['g++', '-std=c++17', '-O3', *buildprof.EXTRA, '-DNDEBUG', str(source), '-o', str(temporary)],
                           check=True, capture_output=True)
            temporary.replace(binary)
        _BINARY = binary
    return _BINARY


def patrol_routes(board, router, agent, steps, *, nodes, slack, fuel_budget=None, required=frozenset()):
    """Return [(pickups, commands)] for the best route found to every end spot, best first.

    With fuel_budget, routes also respect the patrol's fuel (no refuel needed), as a second resource.
    With required brands, a route counts only if it visits at least one spot of each of them.
    """
    points = [p for p, spot in board.spots.items() if spot.stocks > 0 and p != agent.pos]
    nodes_list = [agent.pos] + points
    rows, fuels, routes = [], [], {}
    for a in nodes_list:
        row, fuel = [], []
        for b in nodes_list:
            if a == b:
                row.append(0)
                fuel.append(0)
                continue
            route = router.route(a, b)
            routes[a, b] = route
            row.append(route.time if route is not None else steps + 1)
            fuel.append(route.fuel if route is not None else board.fuel_limit + 1)
        rows.append(row)
        fuels.append(fuel)
    brands = sorted({spot.brand for spot in board.spots.values()})
    bit = {brand: 1 << k for k, brand in enumerate(brands)}
    need = sum(bit[b] for b in required if b in bit)
    header = f"{len(nodes_list)} {steps} {1 if agent.pos in board.spots else 0} {slack} {nodes}"
    if fuel_budget is not None or need:
        header += f" {max(0, fuel_budget) if fuel_budget is not None else -1}"
    if need:
        header += f" {need}"
    payload = header + "\n" + "\n".join(" ".join(map(str, r)) for r in rows) + "\n"
    if fuel_budget is not None:
        payload += "\n".join(" ".join(map(str, r)) for r in fuels) + "\n"
    if need:
        payload += " ".join(str(bit[board.spots[p].brand]) if p in board.spots else '0' for p in nodes_list) + "\n"
    output = subprocess.run([str(ensure_native())], input=payload, text=True, capture_output=True,
                            check=True, timeout=30).stdout
    found = []
    for line in output.splitlines():
        end, count, size, *path = map(int, line.split())
        if not path:
            continue
        commands, source = [], agent.pos
        for index in path:
            target = nodes_list[index]
            commands.extend(routes[source, target].directions)
            source = target
        found.append((count, commands))
    found.sort(key=lambda item: -item[0])
    return found


def patrol_pickups(result, patrols):
    seen = {i: set() for i in patrols}
    for frame in result.frames[1:]:
        for i in patrols:
            cell = frame['agents'][i]['cell']
            if cell in frame['collected']:
                seen[i].add(cell)
    return {i: len(v) for i, v in seen.items()}


def refine(board, agents, roads, steps, incumbent, decoder, *, nodes, slack, top, next_steps, history):
    from .tanker_timeline import TankerScheduler

    patrols = list(decoder.patrols)
    points = [p for p, spot in board.spots.items() if spot.stocks > 0]
    if not patrols or len(decoder.tankers) != 1 or not points or len(points) > 60:
        return incumbent, {'status': 'unsupported fleet or map size'}
    if any(board.spots[p].stocks < len(patrols) for p in points):
        return incumbent, {'status': 'shared stock can bind'}
    tanker_cells = {agents[i].pos for i in decoder.tankers}
    first = simulate_day(board, agents, roads, incumbent.actions, steps, capture=True)
    brands_of = {i: set() for i in patrols}
    for frame in first.frames[1:]:
        for i in patrols:
            cell = frame['agents'][i]['cell']
            if cell in frame['collected']:
                brands_of[i].add(board.spots[cell].brand)
    first.frames.clear()

    def required(i):
        # Brands only patrol i brings today: a replacement route must keep visiting them.
        others = set().union(*(brands_of[j] for j in patrols if j != i))
        return frozenset(brands_of[i] - others)

    with ThreadPoolExecutor(int(os.environ.get('HEXUDON_EXACT_POOL') or 0) or 2 * len(patrols)) as pool:
        free = {i: pool.submit(patrol_routes, board, decoder.router, agents[i], steps, nodes=nodes, slack=slack,
                               required=required(i)) for i in patrols}
        # Fuel-feasible routes need no tanker meeting; a patrol sharing the tanker's cell starts full.
        fuel_ok = {i: pool.submit(patrol_routes, board, decoder.router, agents[i], steps, nodes=nodes, slack=slack,
                                  fuel_budget=board.fuel_limit if agents[i].pos in tanker_cells else agents[i].fuel,
                                  required=required(i))
                   for i in patrols}
        options = {}
        for i in patrols:
            merged, seen = [], set()
            # At equal pickups, try the fuel-feasible route first.
            for count, commands in sorted(fuel_ok[i].result(), key=lambda x: -x[0]) + free[i].result():
                key = tuple(commands)
                if key not in seen:
                    seen.add(key)
                    merged.append((count, commands))
            merged.sort(key=lambda item: -item[0])
            options[i] = merged
    trace = simulate_day(board, agents, roads, incumbent.actions, steps, capture=True)
    current = patrol_pickups(trace, patrols)
    upper = sum(options[i][0][0] if options[i] else 0 for i in patrols)
    diagnostic = {'status': 'checked', 'route_upper': upper, 'incumbent': trace.servings, 'tries': 0,
                  'accepted': 0}
    if upper <= trace.servings:
        diagnostic['status'] = 'incumbent attains the route bound'
        return incumbent, diagnostic
    recent = history[-1] if history else Counter()
    penalties = {p: 1 + int(recent.get(p, 0) >= board.busy_threshold - 2)
                 + int(recent.get(p, 0) >= board.jammed_threshold - 2) for p in roads}
    target = min(board.fuel_limit, next_steps * 6 // 5) if next_steps else 0
    scheduler = TankerScheduler(board, roads, steps, penalties)
    best, best_key = incumbent, decoder.key(incumbent)
    order = sorted(patrols, key=lambda i: -((options[i][0][0] if options[i] else 0) - current[i]))
    for i in order:
        for count, commands in options[i][:top]:
            if count <= current[i]:
                break
            actions = [list(row) for row in best.actions]
            actions[i] = list(commands)
            diagnostic['tries'] += 1
            try:
                planned = scheduler.plan(agents, actions, target_fuel=target, validate=False)
            except subprocess.TimeoutExpired:
                planned = None
            for candidate in ([planned] if planned else []) + [actions]:
                try:
                    result = simulate_day(board, agents, roads, candidate, steps, capture=True)
                except InvalidPlan:
                    continue
                plan = HybridPlan(candidate, result, observed_rendezvous(result, agents))
                key = decoder.key(plan)
                if key[:3] > best_key[:3] or (key[:3] == best_key[:3] and key > best_key):
                    best, best_key = plan, key
                    current = patrol_pickups(result, patrols)
                    diagnostic['accepted'] += 1
                    break
                result.frames.clear()
            if best is not incumbent and best.actions[i] == commands:
                break
    if best is not incumbent:
        best.result.frames.clear()
        diagnostic['gain'] = best.result.servings - trace.servings
    return best, diagnostic
