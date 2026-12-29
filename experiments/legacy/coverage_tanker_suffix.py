"""Replan a tanker suffix after earlier refills, then test the next day's coverage."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from random import Random
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'experiments/legacy')]

from coverage_bridge import routes
from coverage_oriented_window import retimed_actions, schedule
from coverage_rollout import load_prefix
from hexudon.core.models import Board, Kind
from hexudon.core.records import read, save
from hexudon.core.simulator import next_roads, simulate_day
from hexudon.tanker.tanker_timeline import TankerScheduler
from practice_trajectory import extend, signature


def split_commands(board, roads, agent, commands, cut):
    before, time, position = [], 0, agent.pos
    for index, command in enumerate(commands):
        if time == cut:
            return before, commands[index:]
        duration = -command if command < 0 else board.costs(position, roads)[0]
        if time + duration > cut:
            if command >= 0:
                return None
            before.append(-(cut - time))
            return before, [-(time + duration - cut), *commands[index + 1:]]
        before.append(command)
        time += duration
        if command >= 0:
            position = board.neighbor(position, command)
    if time < cut:
        before.append(-(cut - time))
    return before, []


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--handoffs', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--seconds', type=float, default=100)
    args = parser.parse_args()
    records = read(args.handoffs)
    if not records:
        parser.error('At least one replayed handoff is required')
    first = records[0]
    fixture = ROOT / first['fixture']
    board = Board.from_json(read(fixture))
    roles = first['roles']
    patrols = [i for i, role in enumerate(roles) if role == Kind.PATROL]
    day = len(first['rows']) - 1
    full = len({spot.brand for spot in board.spots.values() if spot.stocks > 0})
    records.sort(key=lambda record: bool(record['next_columns']), reverse=True)
    stop = monotonic() + args.seconds
    rng = Random(20261152)
    retained = {}
    tested = 0
    digest = sha256(Path(__file__).read_bytes()).hexdigest()
    print('experiment', vars(args), 'source_sha256', digest, flush=True)
    for entry, record in enumerate(records):
        current = load_prefix(board, roles, record)
        earlier_score = record['rows'][day - 1]['score'] if day else [0, 0, 0]
        state = load_prefix(board, roles, dict(rows=record['rows'][:day], score=earlier_score))
        roads = next_roads(board, state.traffic)
        original = record['rows'][day]['actions']
        for cut in range(5, board.day_steps[day] - 4):
            if monotonic() >= stop:
                break
            pieces = [split_commands(board, roads, agent, commands, cut)
                      for agent, commands in zip(state.agents, original)]
            if any(piece is None for piece in pieces):
                continue
            prefixes, suffixes = zip(*pieces)
            mid = simulate_day(board, state.agents, roads, list(prefixes), cut)
            scheduler = TankerScheduler(board, roads, board.day_steps[day] - cut, dict.fromkeys(roads, 1))
            planned = scheduler.plan(mid.agents, list(suffixes), target_fuel=board.fuel_limit, fuel_weight=5)
            if planned is None:
                continue
            changed = [left + right for left, right in zip(prefixes, planned)]
            handoff = extend(board, state, changed, day, roads=roads)
            if handoff is None or len(handoff.rows[-1]['daily_brands']) != full:
                continue
            if sum(a.fuel for a in handoff.agents) <= sum(a.fuel for a in current.agents):
                continue
            tested += 1
            tomorrow_roads = next_roads(board, handoff.traffic)
            proposals = list(record['next_columns'])
            tours = routes(board, tomorrow_roads, [handoff.agents[i] for i in patrols],
                           board.day_steps[day + 1], starts=[handoff.agents[i].pos for i in patrols],
                           seconds=.3, variant=cut)
            if tours is not None:
                proposals.append([tour[2] for tour in tours])
            for columns in proposals:
                actions = [[] for _ in roles]
                for index, column in zip(patrols, columns):
                    actions[index] = column
                variants = [actions, *retimed_actions(board, handoff, day + 1, actions, patrols, 18, rng)]
                for candidate in variants:
                    outcome = schedule(board, handoff, day + 1, candidate,
                                       dict.fromkeys(tomorrow_roads, 1), board.fuel_limit)
                    if outcome is None:
                        continue
                    retained[signature(outcome)] = outcome
                    leaders = sorted(retained.values(), key=lambda result: result.score(), reverse=True)[:16]
                    save(args.output, [dict(fixture=first['fixture'], fixture_sha256=sha256(fixture.read_bytes()).hexdigest(),
                                           roles=roles, rows=result.rows, score=list(result.score()),
                                           source_sha256=digest, parameters=vars(args), cut=cut)
                                       for result in leaders])
                    print('verified prefix', outcome.score(), 'handoff', entry, 'cut', cut, flush=True)
                    if outcome.types == full * (day + 2):
                        return
            print('replanned', entry, cut, 'fuel', [a.fuel for a in handoff.agents],
                  'proposals', len(proposals), flush=True)
        if monotonic() >= stop:
            break
    print('finished', tested, 'fuel improvements', flush=True)


if __name__ == '__main__':
    main()
