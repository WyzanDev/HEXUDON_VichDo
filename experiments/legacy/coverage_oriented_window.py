"""Choose both orientations of next-day shop tours before routing today's fleet."""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
from itertools import permutations, product
from pathlib import Path
from random import Random
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'experiments/legacy')]

from coverage_bridge import routes
from coverage_rollout import load_prefix
from hexudon.solvers.hybrid import CachedRouter
from hexudon.core.models import Board, Kind, Terrain
from hexudon.patrol.patrol_dp import command_boundaries
from hexudon.core.records import read, save
from hexudon.core.simulator import InvalidPlan, next_roads, simulate_day
from hexudon.tanker.tanker_timeline import TankerScheduler
from practice_trajectory import extend, signature


def shop_orders(board, tours):
    orders = []
    for source, _, commands in tours:
        order = [source] if source in board.spots else []
        for command in commands:
            source = board.neighbor(source, command)
            if source in board.spots and source not in order:
                order.append(source)
        orders.append(order)
    return orders


def schedule(board, state, day, actions, prices, target):
    roads = next_roads(board, state.traffic)
    scheduler = TankerScheduler(board, roads, board.day_steps[day], prices)
    try:
        planned = scheduler.plan(state.agents, actions, target_fuel=target, fuel_weight=5)
    except InvalidPlan:
        return None
    return extend(board, state, planned, day, roads=roads) if planned is not None else None


def refuel_prefixes(board, state, day, incumbent, patrols):
    roads = next_roads(board, state.traffic)
    steps = board.day_steps[day]
    trace = simulate_day(board, state.agents, roads, incumbent, steps, capture=True)
    prefixes, starts, times, fuels = [], [], [], []
    covered = set()
    for index in patrols:
        boundaries = command_boundaries(board, state.agents[index], roads, incumbent[index], steps)
        checkpoint = boundaries[0]
        for left, right in zip(trace.frames, trace.frames[1:]):
            if right['agents'][index]['fuel'] > left['agents'][index]['fuel']:
                candidates = [row for row in boundaries if row[1] == right['step'] and row[1] < steps]
                if candidates:
                    checkpoint = candidates[0]
                    break
        count, time, source = checkpoint
        prefixes.append(incumbent[index][:count])
        starts.append(source)
        times.append(time)
        fuels.append(trace.frames[time]['agents'][index]['fuel'])
        covered.update(frame['agents'][index]['cell'] for frame in trace.frames[1:time + 1])
    return prefixes, starts, times, fuels, set(board.spots) - covered


def retimed_actions(board, state, day, actions, patrols, attempts, rng):
    roads = next_roads(board, state.traffic)
    steps = board.day_steps[day]
    choices = []
    for index in patrols:
        commands = actions[index]
        boundaries = command_boundaries(board, state.agents[index], roads, commands, steps)
        elapsed = next(row[1] for row in boundaries if row[0] == len(commands))
        slack = steps - elapsed
        if slack < 0:
            return
        used = 0
        reachable = [0]
        for count, _, position in boundaries[:-1]:
            if count < len(commands) and commands[count] >= 0:
                used += board.costs(position, roads)[1]
                if used <= state.agents[index].fuel:
                    reachable.append(count)
        choices.append((slack, reachable))
    for attempt in range(attempts):
        delayed = [list(row) for row in actions]
        for index, (slack, reachable) in zip(patrols, choices):
            if not slack:
                continue
            wait = rng.randrange(slack + 1) if attempt % 3 else slack
            at = rng.choice(reachable) if attempt % 2 else 0
            if wait:
                delayed[index][at:at] = [-wait]
        yield delayed


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--warm', required=True)
    parser.add_argument('--prefix', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--incumbent', help='A verified prefix containing the following day and its refuel contacts')
    parser.add_argument('--wait-variants', type=int, default=0)
    parser.add_argument('--day', required=True, type=int)
    parser.add_argument('--seconds', type=float, default=150)
    parser.add_argument('--seed', type=int, default=20261151)
    args = parser.parse_args()
    source_digest = sha256(Path(__file__).read_bytes()).hexdigest()
    print('experiment', vars(args), 'source_sha256', source_digest, flush=True)
    warm = read(args.warm)
    fixture = ROOT / warm['fixture']
    board = Board.from_json(read(fixture))
    roles = warm['roles']
    day = args.day - 1
    if not 0 <= day < len(board.day_steps) - 1 or args.seconds <= 0:
        parser.error('Choose two consecutive playable days and a positive research budget')
    payload = read(args.prefix)
    entries = payload if isinstance(payload, list) else [payload]
    states = [load_prefix(board, roles, entry) for entry in entries]
    if any(len(state.rows) != day for state in states):
        parser.error('Every prefix must end immediately before the requested day')
    patrols = [i for i, agent in enumerate(states[0].agents) if agent.kind == Kind.PATROL]
    if board.players != 1 or roles.count(Kind.REFUEL) != 1 or len(patrols) > 4:
        parser.error('This experiment supports one Practice team, one tanker, and at most four patrols')
    reference = load_prefix(board, roles, dict(rows=warm['rows'][:day + 1], score=warm['rows'][day]['score']))
    archived_roads = next_roads(board, reference.traffic)
    road_cells = [p for p, cell in enumerate(board.cells) if cell == Terrain.ROAD]
    full = len({spot.brand for spot in board.spots.values() if spot.stocks > 0})
    rng = Random(args.seed)
    began = monotonic()
    stop = began + args.seconds
    counts = Counter()
    retained = {}
    handoffs = {}
    contact_records = read(args.incumbent) if args.incumbent else []
    if isinstance(contact_records, dict):
        contact_records = [contact_records]
    profile = 0
    while monotonic() < stop:
        state = states[profile % len(states)]
        roads = next_roads(board, state.traffic)
        unavoidable = next_roads(board, state.traffic[-1:])
        retain = (0, .1, .25, .4)[profile % 4]
        forecast = {p: max(unavoidable[p], archived_roads[p] if rng.random() < retain else 0)
                    for p in road_cells}
        cars = [state.agents[i] for i in patrols]
        prefix_commands = [[] for _ in patrols]
        origins = [car.pos for car in cars]
        start_times = None
        capacities = None
        required_shops = None
        if contact_records:
            record = contact_records[profile % len(contact_records)]
            earlier_score = record['rows'][day - 1]['score'] if day else [0, 0, 0]
            earlier = load_prefix(board, roles, dict(rows=record['rows'][:day], score=earlier_score))
            if signature(earlier) != signature(state):
                raise ValueError('Incumbent refuel contacts start from a different prefix state')
            prefix_commands, origins, start_times, capacities, required_shops = refuel_prefixes(
                board, state, day, record['rows'][day]['actions'], patrols)
        template = routes(board, forecast, cars, board.day_steps[day + 1],
                          seconds=.35, variant=profile, prices={p: rng.randrange(6) for p in road_cells})
        profile += 1
        counts['profiles'] += 1
        if template is None:
            continue
        orders = shop_orders(board, template)
        if any(not order for order in orders):
            continue
        counts['templates'] += 1
        before = CachedRouter(board, roads)
        tomorrow = CachedRouter(board, forecast)
        assignments = []
        for orientations in product((0, 1), repeat=len(patrols)):
            oriented = [list(reversed(order)) if flip else order for order, flip in zip(orders, orientations)]
            if any(sum(tomorrow.route(a, b).time for a, b in zip(order, order[1:])) > board.day_steps[day + 1]
                   for order in oriented):
                continue
            for permutation in permutations(range(len(patrols))):
                selected = [oriented[i] for i in permutation]
                cost = sum(before.route(origin, order[0]).time for origin, order in zip(origins, selected))
                assignments.append((cost, selected))
        seen = set()
        tried = 0
        for _, selected in sorted(assignments, key=lambda pair: pair[0]):
            if monotonic() >= stop or tried >= 12:
                break
            starts = tuple(order[0] for order in selected)
            if starts in seen:
                continue
            seen.add(starts)
            tried += 1
            counts['orientations'] += 1
            used = Counter(p for order in selected for a, b in zip(order, order[1:])
                           for p in tomorrow.route(a, b).cells[:-1] if board.cells[p] == Terrain.ROAD)
            weight = (3, 9, 24)[(profile + tried) % 3]
            prices = {p: weight * used[p] for p in road_cells}
            today = routes(board, roads, cars, board.day_steps[day], starts=origins,
                           ends=list(starts), seconds=.3, variant=profile + tried, prices=prices,
                           start_times=start_times, capacities=capacities, required_shops=required_shops)
            if today is None:
                continue
            counts['today_routes'] += 1
            actions = [[] for _ in state.agents]
            for index, prefix, tour in zip(patrols, prefix_commands, today):
                actions[index] = [*prefix, *tour[2]]
            handoff = schedule(board, state, day, actions,
                               {p: 1 + prices[p] for p in road_cells}, board.fuel_limit)
            if handoff is None or len(handoff.rows[-1]['daily_brands']) != full:
                continue
            counts['today_full'] += 1
            actual_roads = next_roads(board, handoff.traffic)
            actual_router = CachedRouter(board, actual_roads)
            durations = [sum(actual_router.route(a, b).time for a, b in zip(order, order[1:]))
                         for order in selected]
            proposals = []
            if max(durations) <= board.day_steps[day + 1]:
                columns = [[move for a, b in zip(order, order[1:])
                            for move in actual_router.route(a, b).directions] for order in selected]
                proposals.append(columns)
                counts['template_fits'] += 1
            repaired = routes(board, actual_roads, [handoff.agents[i] for i in patrols],
                              board.day_steps[day + 1], starts=list(starts), seconds=.35, variant=profile)
            if repaired is not None:
                proposals.append([tour[2] for tour in repaired])
                counts['repaired_routes'] += 1
            handoffs[signature(handoff)] = dict(fixture=warm['fixture'], roles=roles,
                fixture_sha256=sha256(fixture.read_bytes()).hexdigest(),
                source_sha256=source_digest, parameters=vars(args),
                rows=handoff.rows, score=list(handoff.score()), next_columns=proposals,
                next_template_durations=durations, counts=dict(counts))
            save(str(Path(args.output).with_suffix('.handoffs.json')), list(handoffs.values()))
            for columns in proposals:
                actions = [[] for _ in handoff.agents]
                for index, column in zip(patrols, columns):
                    actions[index] = column
                outcome = schedule(board, handoff, day + 1, actions,
                                   dict.fromkeys(road_cells, 1), board.fuel_limit)
                if outcome is None and args.wait_variants:
                    for delayed in retimed_actions(board, handoff, day + 1, actions, patrols, args.wait_variants, rng):
                        if monotonic() >= stop:
                            break
                        counts['wait_variants'] += 1
                        outcome = schedule(board, handoff, day + 1, delayed,
                                           dict.fromkeys(road_cells, 1), board.fuel_limit)
                        if outcome is not None:
                            break
                if outcome is None:
                    continue
                key = signature(outcome)
                if key in retained and retained[key].score() >= outcome.score():
                    continue
                retained[key] = outcome
                best = sorted(retained.values(), key=lambda candidate: candidate.score(), reverse=True)[:16]
                metadata = dict(fixture=warm['fixture'], fixture_sha256=sha256(fixture.read_bytes()).hexdigest(),
                                roles=roles, source_sha256=source_digest,
                                parameters=vars(args), counts=dict(counts), elapsed_seconds=monotonic() - began)
                save(args.output, [{**metadata, 'score': list(candidate.score()), 'rows': candidate.rows}
                                   for candidate in best])
                print('verified prefix', outcome.score(), dict(counts), flush=True)
        print('progress', dict(counts), 'best', max((s.score() for s in retained.values()), default=None), flush=True)
    print('finished', dict(counts), 'seconds', monotonic() - began, flush=True)


if __name__ == '__main__':
    main()
