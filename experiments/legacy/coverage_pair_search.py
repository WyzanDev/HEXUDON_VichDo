"""Build verified coverage prefixes by choosing next-day positions before today's routes."""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
from itertools import permutations
from pathlib import Path
import random
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from coverage_bridge import routes
from coverage_rollout import load_prefix
from hexudon.solvers.hybrid import CachedRouter
from hexudon.core.models import Board, Kind, Terrain
from hexudon.core.records import read, save
from hexudon.core.simulator import InvalidPlan, next_roads
from hexudon.tanker.tanker_timeline import TankerScheduler
from practice_rollout import endpoint_key
from practice_trajectory import State, extend, load_hints, signature


def solve_pair(board, state, day, reference, randomizer, profile, minimum_brands=None,
               routing_seconds=.25, diagnostics=None):
    diagnostics = diagnostics if diagnostics is not None else Counter()
    steps, next_steps = board.day_steps[day:day + 2]
    today_roads = next_roads(board, state.traffic)
    patrols = [index for index, agent in enumerate(state.agents) if agent.kind == Kind.PATROL]
    agents = [state.agents[index] for index in patrols]
    starts = [agent.pos for agent in agents]
    road_cells = {p for p, terrain in enumerate(board.cells) if terrain == Terrain.ROAD}
    recent = state.traffic[-1] if state.traffic else Counter()
    unavoidable = next_roads(board, [recent])
    template = next_roads(board, reference.traffic)
    retain = (.0, .1, .25, .4)[profile % 4]
    forecast = {p: max(unavoidable[p], template[p] if randomizer.random() < retain else 0)
                for p in road_cells}
    tomorrow = routes(board, forecast, agents, next_steps, seconds=routing_seconds, variant=profile)
    if tomorrow is None:
        diagnostics['future_template_failed'] += 1
        return
    diagnostics['future_template_found'] += 1
    targets = [tour[0] for tour in tomorrow]
    router = CachedRouter(board, today_roads)
    assignments = sorted(permutations(range(len(starts))), key=lambda indices: sum(
        (route.time if (route := router.route(start, targets[index])) else 100_000)
        for start, index in zip(starts, indices, strict=True)
    ))
    uses = Counter()
    for position, _, commands in tomorrow:
        for command in commands:
            if position in road_cells:
                uses[position] += 1
            position = board.neighbor(position, command)
    weight = (2, 5, 10)[profile % 3]
    today_prices = {position: weight * count for position, count in uses.items()}
    today_tanker = TankerScheduler(board, today_roads, steps, {p: 1 + today_prices.get(p, 0) for p in road_cells})
    full_count = len({spot.brand for spot in board.spots.values() if spot.stocks > 0})
    for assignment in assignments[:3]:
        ends = [targets[index] for index in assignment]
        today = routes(board, today_roads, agents, steps, starts=starts, ends=ends, prices=today_prices,
                       seconds=routing_seconds, variant=profile,
                       capacities=[board.fuel_limit] * len(patrols), minimum_brands=minimum_brands)
        if today is None:
            diagnostics['today_routes_failed'] += 1
            continue
        diagnostics['today_routes_found'] += 1
        plan = [[] for _ in state.agents]
        for index, route in zip(patrols, today, strict=True):
            plan[index] = route[2]
        plan = today_tanker.plan(state.agents, plan, target_fuel=board.fuel_limit, fuel_weight=5)
        if plan is None:
            diagnostics['today_tanker_failed'] += 1
            continue
        first = extend(board, state, plan, day, roads=today_roads)
        target = full_count if minimum_brands is None else minimum_brands
        if first is None or len(first.rows[-1]['daily_brands']) < target:
            diagnostics['today_replay_failed_target'] += 1
            continue
        diagnostics['today_target_replayed'] += 1

        roads = next_roads(board, first.traffic)
        tanker = TankerScheduler(board, roads, next_steps, dict.fromkeys(road_cells, 1))
        next_agents = [first.agents[index] for index in patrols]
        predicted = [tomorrow[index][2] for index in assignment]
        repaired = routes(board, roads, next_agents, next_steps, starts=ends,
                          seconds=routing_seconds, variant=profile)
        diagnostics['next_routes_found' if repaired is not None else 'next_routes_failed'] += 1
        if repaired is None:
            alternatives = [predicted]
        else:
            alternatives = [predicted, [route[2] for route in repaired]]
        for columns in alternatives:
            commands = [[] for _ in first.agents]
            for index, route in zip(patrols, columns, strict=True):
                commands[index] = route
            try:
                scheduled = tanker.plan(first.agents, commands, target_fuel=board.fuel_limit)
            except InvalidPlan:
                diagnostics['next_schedule_invalid'] += 1
                continue
            if scheduled is not None:
                second = extend(board, first, scheduled, day + 1, roads=roads)
                if second is not None:
                    diagnostics['next_prefix_replayed'] += 1
                    yield second
            else:
                diagnostics['next_tanker_failed'] += 1


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('warm')
    parser.add_argument('output')
    parser.add_argument('--day', type=int, required=True, help='First of the two days, numbered from 1')
    parser.add_argument('--seconds', type=float, default=180)
    parser.add_argument('--seed', type=int, default=20261114)
    parser.add_argument('--prefix', action='append', default=[])
    parser.add_argument('--minimum-brands', type=int,
                        help='Minimum distinct brands on the first day of the two-day window')
    parser.add_argument('--routing-seconds', type=float, default=.25)
    args = parser.parse_args()
    warm = read(args.warm)
    fixture = ROOT / warm['fixture']
    board = Board.from_json(read(fixture))
    roles = warm['roles']
    available = len({spot.brand for spot in board.spots.values() if spot.stocks > 0})
    if args.minimum_brands is not None and not 0 <= args.minimum_brands <= available:
        parser.error('Choose a minimum brand count inside the map catalog')
    if board.players != 1 or roles.count(Kind.REFUEL) != 1:
        parser.error('This experiment requires one Practice team and one tanker')
    day = args.day - 1
    if not 0 <= day < len(board.day_steps) - 1 or min(args.seconds, args.routing_seconds) <= 0:
        parser.error('Choose two consecutive playable days and a positive budget')
    _, archive = load_hints(board, roles, warm)
    states = [archive[day - 1] if day else State(board.initial_agents(roles), (), frozenset(), 0, 0, ())]
    for path in args.prefix:
        payload = read(path)
        for row in payload if isinstance(payload, list) else [payload]:
            state = load_prefix(board, roles, row)
            if len(state.rows) == day:
                states.append(state)
    states.sort(key=State.score, reverse=True)
    states = list({signature(state): state for state in states}.values())
    randomizer = random.Random(args.seed)
    beginnings = monotonic()
    profile = 0
    best_by_endpoint = {}
    source_digest = sha256(Path(__file__).read_bytes()).hexdigest()
    snapshot = Path(args.output).with_suffix('.source.py')
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    snapshot.write_bytes(Path(__file__).read_bytes())
    source_fingerprints = {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in
                           ('experiments/legacy/coverage_bridge.py', 'experiments/legacy/practice_trajectory.py',
                            'hexudon/hybrid.py', 'hexudon/models.py', 'hexudon/simulator.py',
                            'hexudon/tanker_timeline.py')}
    bridge_snapshot = Path(args.output).with_suffix('.bridge-source.py')
    bridge_snapshot.write_bytes((ROOT / 'experiments/legacy/coverage_bridge.py').read_bytes())
    print('experiment', vars(args), 'source_sha256', source_digest, flush=True)
    diagnostics = Counter()
    while monotonic() - beginnings < args.seconds:
        state = states[profile % len(states)]
        for outcome in solve_pair(board, state, day, archive[day], randomizer, profile, args.minimum_brands,
                                  args.routing_seconds, diagnostics):
            key = endpoint_key(outcome)
            incumbent = best_by_endpoint.get(key)
            if incumbent is not None and incumbent.score() >= outcome.score():
                continue
            best_by_endpoint[key] = outcome
            best = sorted(best_by_endpoint.values(), key=State.score, reverse=True)[:12]
            save(args.output, [
                {'fixture': warm['fixture'], 'fixture_sha256': sha256(fixture.read_bytes()).hexdigest(), 'roles': roles,
                 'parameters': vars(args), 'source_sha256': source_digest, 'source_snapshot': str(snapshot),
                 'source_fingerprints': source_fingerprints, 'bridge_source_snapshot': str(bridge_snapshot),
                 'score': list(plan.score()), 'rows': plan.rows} for plan in best
            ])
            print('profile', profile, 'score', outcome.score(), 'leader', best[0].score(), flush=True)
        profile += 1
        if profile % 10 == 0:
            print('profiles', profile, dict(diagnostics), flush=True)
    save(Path(args.output).with_suffix('.diagnostic.json'), {
        'parameters': vars(args), 'source_sha256': source_digest,
        'source_fingerprints': source_fingerprints, 'profiles': profile,
        'counts': dict(diagnostics), 'retained_endpoints': len(best_by_endpoint),
        'elapsed_seconds': monotonic() - beginnings,
    })
    print('searched', profile, 'profiles and retained', len(best_by_endpoint), 'distinct endpoints',
          dict(diagnostics), flush=True)


if __name__ == '__main__':
    main()
