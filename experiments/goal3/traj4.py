"""Road-budget planning (congestion-free by design) on top of traj3. Suffix re-planning for annealed LNS: trajectory beam + exact orienteering columns, optional
no-archive mode and randomized road-rest tolls (see experiments/goal3/anneal.py)."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
import heapq
from pathlib import Path
import random
import subprocess
import sys
import time
import json

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'experiments'))
sys.path.insert(0, str(ROOT / 'experiments/goal3'))
from exactcols import exact_routes, MAX_STEPS as EXACT_MAX_STEPS  # noqa: E402
KEEP_ARCHIVE = True
REMAINING = {}
BUDGET = False
BUDGET_TOLL = 60
BUDGET_PENALTY = 400
import math as _math
_EXACT_PEN_CACHE = {}


def budget_remaining(board, old):
    cap = _math.ceil(board.busy_threshold) - 1
    return {p: cap - old.get(p, 0) for p, t in enumerate(board.cells) if t == Terrain.ROAD}


def exact_routes_pen(board, roads, agent, steps, penalties):
    import exactcols
    key = agent.pos, steps, tuple(sorted(roads.items())), tuple(sorted(penalties))
    if key in _EXACT_PEN_CACHE:
        return _EXACT_PEN_CACHE[key]
    metric = Metric(board, roads, {p: BUDGET_TOLL for p in penalties})
    spots = [p for p, s in board.spots.items() if s.stocks > 0 and p != agent.pos]
    nodes = [agent.pos] + spots
    rows = []
    for a in nodes:
        row = []
        for b in nodes:
            route = metric.route(a, b) if a != b else None
            row.append(0 if a == b else (route.time if route is not None else steps + 1))
        rows.append(row)
    payload = (f"{len(nodes)} {steps} {1 if agent.pos in board.spots else 0} {exactcols.SLACK} {exactcols.NODES}\n" +
               "\n".join(" ".join(map(str, r)) for r in rows) + "\n")
    out = subprocess.run([str(exactcols.BIN)], input=payload, text=True, capture_output=True, check=True,
                         timeout=60).stdout
    routes = []
    for line in out.splitlines():
        end, count, size, *path = map(int, line.split())
        if not path:
            continue
        commands, cur = [], agent.pos
        for index in path:
            commands.extend(metric.route(cur, nodes[index]).directions)
            cur = nodes[index]
        routes.append(commands)
    _EXACT_PEN_CACHE[key] = routes
    return routes

from compare_current_best import replay
from hexudon.solvers.greedy import plan_day as greedy_day, select_kinds
from hexudon.core.models import Agent, Board, Kind, Terrain
from hexudon.patrol.patrol_ils import ensure_native as ensure_ils
from hexudon.core.routing import Route
from hexudon.core.simulator import InvalidPlan, next_roads, simulate_day
from hexudon.tanker.tanker_timeline import TankerScheduler, ensure_native as ensure_tanker, movement_timeline


class Metric:
    """Shortest paths with integer road tolls and separately tracked true duration."""

    def __init__(self, board, roads, penalties):
        self.adjacency = [
            tuple((direction, dest, *board.costs(pos, roads)) for direction, dest in board.neighbors(pos))
            if terrain != Terrain.POND else ()
            for pos, terrain in enumerate(board.cells)
        ]
        self.penalties = penalties
        self.trees = {}
        self.routes = {}

    def route(self, source, target):
        key = source, target
        if key in self.routes:
            return self.routes[key]
        if source not in self.trees:
            best = {source: (0, 0, 0)}
            previous = {}
            queue = [(0, 0, 0, source)]
            while queue:
                price, duration, fuel, pos = heapq.heappop(queue)
                if best[pos] != (price, duration, fuel):
                    continue
                toll = self.penalties.get(pos, 0)
                for direction, dest, dt, df in self.adjacency[pos]:
                    candidate = price + dt * (12 + toll), duration + dt, fuel + df
                    if dest not in best or candidate < best[dest]:
                        best[dest] = candidate
                        previous[dest] = pos, direction
                        heapq.heappush(queue, (*candidate, dest))
            self.trees[source] = best, previous
        best, previous = self.trees[source]
        if target not in best:
            self.routes[key] = None
            return None
        pos, path, commands = target, [target], []
        while pos != source:
            pos, command = previous[pos]
            path.append(pos)
            commands.append(command)
        _, duration, fuel = best[target]
        result = Route(tuple(reversed(commands)), tuple(reversed(path)), duration, fuel)
        self.routes[key] = result
        return result


@dataclass
class Column:
    commands: list[int]
    portions: int
    brands: frozenset[int]
    traffic: Counter
    end_pos: int
    fuel: int


@dataclass
class State:
    agents: list[Agent]
    traffic: tuple[Counter, ...]
    brands: frozenset[int]
    types: int
    portions: int
    rows: tuple[dict, ...]

    def score(self):
        return len(self.brands), self.types, self.portions


def extend(board, state, actions, day, *, roads=None):
    roads = next_roads(board, state.traffic) if roads is None else roads
    try:
        result = simulate_day(board, state.agents, roads, actions, board.day_steps[day])
    except InvalidPlan:
        return None
    updated = State(result.agents, (*state.traffic[-1:], result.traffic),
                    state.brands | result.brands, state.types + len(result.brands),
                    state.portions + result.servings, state.rows)
    updated.rows += ({'day': day, 'actions': actions, 'score': list(updated.score()),
                      'daily_parts': result.servings, 'daily_brands': sorted(result.brands),
                      'traffic': dict(result.traffic), 'end_agents': [vars(a) for a in result.agents]},)
    return updated


def signature(state):
    return (tuple((a.pos, a.fuel) for a in state.agents), state.brands,
            tuple(tuple(sorted(counts.items())) for counts in state.traffic))


def build_matrix(metric, points, point_mask, steps, source):
    routes = [metric.route(source, target) for target in points]
    row = ' '.join(
        f'{route.time} {route.fuel} {sum(point_mask.get(p, 0) for p in set(route.cells))}'
        if route is not None else f'{steps + 1} 0 0' for route in routes
    )
    return routes, row


def column(board, roads, agent, commands, steps):
    cells, spent, _ = movement_timeline(board, roads, agent, commands, steps)
    visited = set(cells[1:]).intersection(board.spots)
    visited = {p for p in visited if board.spots[p].stocks > 0}
    return Column(list(commands), len(visited), frozenset(board.spots[p].brand for p in visited),
                  Counter(p for p in cells[:-1] if board.cells[p] == Terrain.ROAD),
                  cells[-1], spent[-1])


def patrol_columns(board, state, roads, steps, metric, points, index, matrices, brand_row,
                   patrol, orders, *, seed, iterations, limit, covered_brands=None):
    agent = state.agents[patrol]
    point_mask = {p: 1 << i for p, i in index.items()}
    source = agent.pos
    source_routes, source_row = build_matrix(metric, points, point_mask, steps, source)
    matrix_rows = [item[1] for item in matrices]
    unique = {}
    for slot, order in enumerate(orders):
        encoded = [index[p] for p in order if p in index]
        all_points = (1 << len(points)) - 1
        covered = all_points if covered_brands is None else covered_brands
        header = [len(points), steps, limit, iterations, 18, 1, point_mask.get(source, 0),
                  all_points, covered, covered,
                  (seed + slot * 0x9E3779B97F4A7C15) & ((1 << 64) - 1), len(encoded)]
        payload = '\n'.join([' '.join(map(str, header)), brand_row, *matrix_rows, source_row,
                             ' '.join(map(str, encoded))])+'\n'
        result = subprocess.run([str(ensure_ils())], input=payload, text=True, capture_output=True,
                                check=True, timeout=5)
        for line in result.stdout.splitlines():
            count, *path = map(int, line.split())
            if count != len(path):
                raise RuntimeError('Incomplete native patrol proposal')
            commands = []
            routes = source_routes
            for target in path:
                commands.extend(routes[target].directions)
                routes = matrices[target][0]
            unique.setdefault(tuple(commands), commands)
    return [column(board, roads, agent, commands, steps) for commands in unique.values()]


def road_penalty(counts, old, busy, jammed):
    return sum((1 if amount + old[p] >= busy else 0) + (3 if amount + old[p] >= jammed else 0)
               for p, amount in counts.items() if amount)


BURDEN_SCALE = 1
CONGESTION_SCALE = 1


def team_combinations(pools, old, busy, jammed, access, agents, *, seed, attempts, forecast=None):
    rng = random.Random(seed)
    results, emitted = [], set()
    for t in range(attempts):
        weight = (0, 1, 2, 3)[t % 4]
        chosen = [rng.choice(pool[:min(len(pool), 6)]) if t else pool[0] for pool in pools]
        order = list(range(len(pools)))
        if t:
            rng.shuffle(order)
        for _ in range(2):
            for j in order:
                others = chosen[:j] + chosen[j+1:]
                traffic = sum((col.traffic for col in others), Counter())
                covered = frozenset().union(*(col.brands for col in others))
                def score(col):
                    future = access[col.end_pos]
                    if forecast is None:
                        burden = road_penalty(traffic + col.traffic, old, busy, jammed)
                    else:
                        burden = 2 * forecast.marginal(traffic, col.traffic) if weight else 0
                    fuel_debt = max(0, col.fuel - agents[j].fuel)
                    excess = 0
                    if BUDGET:
                        total = traffic + col.traffic
                        excess = sum(max(0, n - REMAINING.get(p, 10**6)) for p, n in total.items())
                    return (len(col.brands | covered), 48 * col.portions - BURDEN_SCALE * weight * burden
                            - BUDGET_PENALTY * excess - (t % 3) * future - fuel_debt // 20, col.portions)
                chosen[j] = max(pools[j], key=score)
        sig = tuple(tuple(col.commands) for col in chosen)
        if sig not in emitted:
            emitted.add(sig)
            results.append(chosen)
    return results


def candidate_states(board, state, day, access, warm, *, seed, iterations, combinations, toll,
                     forecast=None, day_tolls=None):
    roads = next_roads(board, state.traffic)
    steps = board.day_steps[day]
    old = state.traffic[-1] if state.traffic else Counter()
    busy, jammed = board.busy_threshold, board.jammed_threshold
    future_steps = board.day_steps[day+1] if day+1 < len(board.day_steps) else 0
    patrols = [i for i,a in enumerate(state.agents) if a.kind == Kind.PATROL]
    options = []
    fallback = greedy_day(board, state.agents, roads, steps, collected_brands=state.brands).actions
    hint = warm[day] if warm else None
    positions = tuple(a.pos for a in state.agents)
    warm_actions = hint['actions'] if hint and hint['positions'] == positions else None
    for actions in [fallback, warm_actions]:
        if actions is not None:
            updated = extend(board,state,actions,day,roads=roads)
            if updated is not None:
                options.append(updated)
    points = sorted(p for p, spot in board.spots.items() if spot.stocks > 0)
    if not points or len(points) > 63 or not 1 <= len(patrols) <= 6:
        return options
    point_mask = {p: 1 << i for i, p in enumerate(points)}
    index = {p: i for i, p in enumerate(points)}
    brands = {brand: i for i, brand in enumerate(sorted({board.spots[p].brand for p in points}))}
    brand_row = ' '.join(str(1 << brands[board.spots[p].brand]) for p in points)
    pools = [[column(board,roads,state.agents[i],fallback[i],steps)] for i in patrols]
    fallback_brands = [pool[0].brands for pool in pools]
    profiles = [{p: scale * (1 + (old[p] >= busy-2) + (old[p] >= jammed-2)) for p in roads}
                for scale in (0, toll)]
    global REMAINING
    REMAINING = budget_remaining(board, old) if BUDGET else {}
    exhausted = {p for p, r in REMAINING.items() if r <= 0}
    if BUDGET:
        profiles = [{p: v + (BUDGET_TOLL if p in exhausted else 0) for p, v in prof.items()} for prof in profiles]
    if forecast is not None:
        profiles.append(forecast.tolls)
    if day_tolls:
        # Lagrangian road-capacity prices for this day, on top of the base congestion toll.
        profiles.append({p: profiles[1].get(p, 0) + day_tolls.get(p, 0) for p in roads})
    directed = [[] for _ in patrols]
    for k, prices in enumerate(profiles):
        metric = Metric(board,roads,prices)
        matrices = [build_matrix(metric,points,point_mask,steps,p) for p in points]
        for j,i in enumerate(patrols):
            fallback_positions = movement_timeline(board,roads,state.agents[i],fallback[i],steps)[0]
            route_order = list(dict.fromkeys(p for p in fallback_positions if p in point_mask))
            limit = 2 * steps if k == 0 or state.agents[i].fuel < steps // 2 else state.agents[i].fuel
            orders = [route_order]
            if hint and k == 0 and hint['orders'][i] != route_order:
                orders.append(hint['orders'][i])
            covered = None
            if k == 2:
                outside = frozenset().union(*(value for m, value in enumerate(fallback_brands) if m != j))
                covered = sum(1 << brands[brand] for brand in outside)
            columns = patrol_columns(board,state,roads,steps,metric,points,index,matrices,
                                     brand_row,i,orders,seed=seed+i+1009*k,
                                     iterations=iterations,limit=limit,covered_brands=covered)
            if k == 2:
                directed[j] = columns
            pools[j].extend(columns)
    if steps <= EXACT_MAX_STEPS:
        for j, i in enumerate(patrols):
            for commands in (exact_routes_pen(board, roads, state.agents[i], steps, exhausted) if BUDGET
                             else exact_routes(board, roads, state.agents[i], steps)):
                try:
                    pools[j].append(column(board, roads, state.agents[i], commands, steps))
                except Exception:
                    pass
    for j, pool in enumerate(pools):
        pool = list({tuple(c.commands):c for c in pool}.values())
        pools[j] = sorted(pool,key=lambda c:(-c.portions,access[c.end_pos],c.fuel))[:36]
        if directed[j]:
            kept = {tuple(c.commands) for c in pools[j]}
            pools[j].extend(c for c in directed[j] if tuple(c.commands) not in kept)

    tank_penalties = {p: 1 + int(old[p]>=busy-2) + int(old[p]>=jammed-2) + (20 if p in exhausted else 0) for p in roads}
    scheduler = TankerScheduler(board,roads,steps,tank_penalties)
    for initial in [fallback, warm_actions]:
        if initial is not None:
            try:
                planned = scheduler.plan(state.agents,initial,target_fuel=future_steps*6//5,validate=False)
            except InvalidPlan:
                continue
            if planned:
                updated=extend(board,state,planned,day,roads=roads)
                if updated:
                    options.append(updated)
    for choice in team_combinations(pools,old,busy,jammed,access,[state.agents[i] for i in patrols],
                                    seed=seed,attempts=combinations,forecast=forecast):
        actions = [[] for _ in state.agents]
        for i,c in zip(patrols,choice,strict=True):
            actions[i] = c.commands
        planned=scheduler.plan(state.agents,actions,target_fuel=future_steps*6//5,validate=False)
        if planned:
            updated=extend(board,state,planned,day,roads=roads)
            if updated:
                options.append(updated)
    if BUDGET and options:
        def excess(option):
            used = option.rows[-1]['traffic']
            return sum(max(0, n - REMAINING.get(int(p), 10**6)) for p, n in used.items())
        least = min(excess(o) for o in options)
        options = [o for o in options if excess(o) == least]
    return options


def search(board, kinds, *, warm, archived, width, iterations, combinations, seed, toll,
           start_day=0, diversity=0, vfa=None, vfa_weight=40, tolls=None):
    metric = Metric(board, {}, {})
    points = [p for p, spot in board.spots.items() if spot.stocks > 0]
    # Food-cell distances supply a cheap terminal preference. For any other cell,
    # use the nearest food's cost plus the geometric distance to it.
    food_access = {p: sum(sorted(metric.route(p,q).time for q in points if metric.route(p,q))[:5])
                   for p in points}
    access = []
    for p,terrain in enumerate(board.cells):
        if p in food_access:
            access.append(food_access[p])
        elif terrain == Terrain.POND:
            access.append(1000)
        else:
            # Distances to p can reuse trees rooted at each food location.
            choices = [food_access[q]+(route.time*3) for q in points if (route:=metric.route(q,p))]
            access.append(min(choices,default=1000))
    vfa = vfa or {}
    by_day = {}
    for d in range(len(board.day_steps)):
        table = vfa.get(d + 1)
        if not table:
            by_day[d] = (access, False)
            continue
        top = max(v for v in table.values() if v is not None)
        values = [vfa_weight * (top - (table.get(p) if table.get(p) is not None else 0)) if p in table
                  else vfa_weight * (top + 1) + access[p] for p in range(len(board.cells))]
        by_day[d] = (values, True)
    initial = State(board.initial_agents(kinds), (), frozenset(), 0, 0, ())
    beam = [archived[start_day - 1] if start_day else initial]
    history=[]
    for day in range(start_day, len(board.day_steps)):
        expanded=[]
        for j,state in enumerate(beam):
            expanded.extend(candidate_states(board,state,day,by_day[day][0],warm,seed=seed+101*day+211*j,
                                             iterations=iterations,combinations=combinations,toll=toll,
                                             day_tolls=(tolls or {}).get(day)))
        if archived and KEEP_ARCHIVE:
            expanded.append(archived[day])
        final=day+1==len(board.day_steps)
        next_steps=0 if final else board.day_steps[day+1]
        def rank(state):
            if final:
                return state.score()
            projected=next_roads(board,state.traffic)
            congestion=sum(status*status for status in projected.values())
            patrols=[a for a in state.agents if a.kind==Kind.PATROL]
            day_access, exact = by_day[day]
            access_cost=sum(day_access[a.pos] for a in patrols)
            access_cost = access_cost if exact else access_cost//2
            debt=sum(max(0,next_steps-a.fuel) for a in patrols)
            return len(state.brands),state.types,48*state.portions-2*CONGESTION_SCALE*congestion-access_cost-debt//4,state.portions
        expanded.sort(key=rank,reverse=True)
        beam, deferred, seen, sectors = [], [], set(), Counter()
        for state in expanded:
            key=signature(state)
            if key not in seen:
                seen.add(key)
                endpoints = tuple(sorted(a.pos for a in state.agents if a.kind == Kind.PATROL))
                if diversity and not final and sectors[endpoints] >= diversity:
                    deferred.append(state)
                    continue
                beam.append(state)
                sectors[endpoints] += 1
                if len(beam) == width:
                    break
        beam.extend(deferred[:width - len(beam)])
        print(day,len(expanded),[s.score() for s in beam],flush=True)
        history.append({'day':day,'expanded':len(expanded),'retained':[list(s.score()) for s in beam]})
    return max(beam,key=State.score),history


def make_tolls(board, args):
    tolls = ({int(d): {int(c): v for c, v in t.items()} for d, t in json.loads(args.tolls.read_text()).items()}
             if args.tolls else {})
    if args.rest:
        seed, fraction, toll = args.rest.split(',')
        rng = random.Random(int(seed))
        roads = [p for p, t in enumerate(board.cells) if t == Terrain.ROAD]
        for day in range(args.start_day, len(board.day_steps)):
            rested = rng.sample(roads, int(len(roads) * float(fraction)))
            day_tolls = tolls.setdefault(day, {})
            for cell in rested:
                day_tolls[cell] = day_tolls.get(cell, 0) + int(toll)
    return tolls or None


def load_hints(board, kinds, match):
    hints, archive = [], []
    state = State(board.initial_agents(kinds), (), frozenset(), 0, 0, ())
    for d, row in enumerate(match['rows']):
        agents, roads = state.agents, next_roads(board, state.traffic)
        actions = row['actions'] if 'actions' in row else row['plan']['actions']
        orders = []
        for a, commands in zip(agents, actions, strict=True):
            cells = movement_timeline(board, roads, a, commands, board.day_steps[d])[0]
            orders.append(list(dict.fromkeys(p for p in cells if p in board.spots)))
        hints.append({'actions': actions, 'positions': tuple(a.pos for a in agents), 'orders': orders})
        state = extend(board, state, actions, d, roads=roads)
        if state is None:
            raise ValueError(f'Invalid warm trajectory at day {d}')
        archive.append(state)
    score = match['score'] if 'score' in match else match['final']
    if len(archive) != len(board.day_steps) or list(state.score()) != score:
        raise ValueError('Warm run does not replay to its recorded complete-match score')
    return hints, archive


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fixture',type=Path,required=True)
    p.add_argument('--warm-run',type=Path)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--width',type=int,default=4)
    p.add_argument('--iterations',type=int,default=128)
    p.add_argument('--combinations',type=int,default=12)
    p.add_argument('--seed',type=int,default=20261111)
    p.add_argument('--toll',type=int,default=3)
    p.add_argument('--start-day',type=int,default=0,help='Freeze the prefix of a complete warm match')
    p.add_argument('--diversity',type=int,default=0,help='Limit retained states per patrol endpoint set')
    p.add_argument('--vfa',type=Path,help='Exact next-day value tables from vfa_tables.py')
    p.add_argument('--vfa-weight',type=int,default=40)
    p.add_argument('--tolls',type=Path,help='Per-day road tolls {day: {cell: toll}}')
    p.add_argument('--burden-scale',type=int,default=1)
    p.add_argument('--no-archive',action='store_true',help='Do not re-inject the warm trajectory after --start-day')
    p.add_argument('--budget',action='store_true',help='Keep each road cell under the busy threshold (2-day window)')
    p.add_argument('--rest',type=str,help='SEED,FRACTION,TOLL: random road cells rested (tolled) on re-planned days')
    p.add_argument('--congestion-scale',type=int,default=1)
    args=p.parse_args()
    global BURDEN_SCALE, CONGESTION_SCALE, KEEP_ARCHIVE, BUDGET
    KEEP_ARCHIVE = not args.no_archive
    BUDGET = args.budget
    BURDEN_SCALE, CONGESTION_SCALE = args.burden_scale, args.congestion_scale
    if min(args.width,args.iterations,args.combinations)<1 or min(args.toll,args.diversity,args.start_day)<0:
        p.error('Invalid search budget')
    config=json.loads(args.fixture.read_text())
    board=Board.from_json(config)
    if board.players!=1:
        p.error('This trajectory experiment requires a single-team Practice board')
    digest = hashlib.sha256(args.fixture.read_bytes()).hexdigest()
    warm=json.loads(args.warm_run.read_text()) if args.warm_run else None
    if warm and (warm.get('config', config) != config or warm.get('fixture_sha256', digest) != digest):
        p.error('Warm run belongs to a different fixture')
    if args.start_day and (not warm or args.start_day >= len(board.day_steps)):
        p.error('A nonzero --start-day requires a complete warm run and a remaining day')
    kinds = (warm.get('agent_types') or warm['roles']) if warm else select_kinds(board)
    hints, archive = load_hints(board, kinds, warm) if warm else (None, [])
    ensure_ils();ensure_tanker()
    start=time.perf_counter()
    best,history=search(board,kinds,warm=hints,archived=archive,width=args.width,
                        iterations=args.iterations,combinations=args.combinations,seed=args.seed,toll=args.toll,
                        start_day=args.start_day, diversity=args.diversity,
                        vfa={int(d): {int(k): v for k, v in t.items()} for d, t in json.loads(args.vfa.read_text())['tables'].items()} if args.vfa else None,
                        vfa_weight=args.vfa_weight,
                        tolls=make_tolls(board, args))
    score=list(best.score())
    proof=replay(config,best.rows,kinds,final=score,full_record=False)
    print('verified',score,proof,flush=True)
    sources = ['experiments/goal3/traj4.py', 'experiments/goal3/traj3.py', 'experiments/goal3/exactcols.py', 'hexudon/tanker_timeline.py',
               'hexudon/native/src/tanker_timeline.cpp', 'hexudon/native/src/patrol_ils.cpp']
    payload={'fixture':str(args.fixture),'fixture_sha256':digest,
             'warm_run':str(args.warm_run) if args.warm_run else None,'roles':kinds,
             'parameters':{k:(str(getattr(args,k)) if isinstance(getattr(args,k),Path) else getattr(args,k)) for k in ('width','iterations','combinations','seed','toll',
                                                      'start_day','diversity','vfa','vfa_weight','tolls','burden_scale','congestion_scale','no_archive','rest','budget')},
             'source_sha256': {name:hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                               for name in sources},
             'score':score,'elapsed_seconds':time.perf_counter()-start,'rows':best.rows,'beam':history,'replay':proof}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(payload,indent=2)+'\n')


if __name__=='__main__':
    main()
