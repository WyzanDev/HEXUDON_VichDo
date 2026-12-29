"""Offline coverage-first match search with replay checks and resumable checkpoints."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT/'experiments')]

from coverage_daily import covering_actions
from hexudon.solvers.hybrid import CachedRouter
from hexudon.core.records import read, save
from hexudon.core.simulator import next_roads
from hexudon.core.models import Board
from practice_rollout import RolloutBeam, shortlist
from practice_trajectory import State, extend, load_hints, replay


class CoverageRollout(RolloutBeam):
    def expand(self, state, day, slot, *, probe):
        result = super().expand(state, day, slot, probe=probe)
        full = self.coverage_ceiling
        best = max(result, key=State.score)
        if len(best.rows[-1]['daily_brands']) < full or self.args.redistribute:
            roads = next_roads(self.board, state.traffic)
            router = CachedRouter(self.board, roads)
            offsets = range(3, 3+self.args.coverage_variants) if self.args.redistribute else range(self.args.coverage_variants)
            for variant in offsets:
                variants = covering_actions(
                    self.board, state.agents, roads, self.board.day_steps[day], router,
                    best.rows[-1]['actions'], seconds=self.args.coverage_seconds, variant=variant,
                    allow_full=self.args.redistribute,
                    cover_brands=getattr(self.args, 'brand_coverage', False),
                    next_steps=self.board.day_steps[day+1] if day+1 < self.horizon else 0)
                for actions in variants:
                    improved = extend(self.board, state, actions, day, roads=roads)
                    if improved is not None:
                        result.append(improved)
        return result

    def search_from(self, checkpoint=None, prefixes=()):
        if checkpoint:
            beam = checkpoint['validated_beam']
            cached = checkpoint['validated_cached']
            first_day = checkpoint['next_day']
        else:
            beam = list(prefixes) or [self.initial]
            cached, first_day = [], len(beam[0].rows)
        for day in range(first_day, self.horizon):
            expanded = [*cached, *(archive[day] for _, archive in self.elites)]
            for slot, state in enumerate(beam):
                expanded.extend(self.expand(state, day, slot, probe=False))
            if self.args.require_full_prefix:
                target = self.coverage_ceiling * (day + 1)
                expanded = [state for state in expanded if state.types == target]
                if not expanded:
                    raise RuntimeError(f'No full-coverage prefix found through day {day + 1}')
            if day + 1 == self.horizon:
                return max(expanded, key=State.score)
            scores = {id(state): self.estimate(state, day) for state in expanded}
            orderings = []
            for traffic, access in ((1, 1), (1, 4), (3, 2), (0, 0)):
                def rank(state):
                    score, congestion, cost = scores[id(state)]
                    return (*score[:2], -traffic*congestion-access*cost, score[2])
                orderings.append(sorted(expanded, key=rank, reverse=True))
            candidates = shortlist(orderings, self.args.probes)
            future = {}
            for slot, state in enumerate(candidates):
                options = self.expand(state, day+1, slot, probe=True)
                future[id(state)] = max(options, key=State.score)
            for _, archive in self.elites:
                state = archive[day]
                if id(state) in future and archive[day+1].score() > future[id(state)].score():
                    future[id(state)] = archive[day+1]

            def projected(state):
                tomorrow = future[id(state)]
                _, congestion, access = scores[id(state)]
                return (*tomorrow.score()[:2], *state.score()[:2],
                        -congestion-access, tomorrow.portions)
            ranked = sorted(candidates, key=projected, reverse=True)
            beam = shortlist([ranked], self.args.width)
            cached = [future[id(state)] for state in beam]
            def serialized(state):
                return {'score': list(state.score()), 'rows': state.rows}
            save(self.args.checkpoint, {
                'next_day': day+1, 'fixture_sha256': self.fixture_sha256,
                'parameters': vars(self.args), 'roles': self.initial_roles,
                'beam': [serialized(s) for s in beam],
                'cached': [serialized(s) for s in cached],
            })
            print(day+1, 'current', [s.score() for s in beam],
                  'tomorrow', [s.score() for s in cached], flush=True)
        raise RuntimeError('No remaining match days')


def load_prefix(board, roles, payload):
    """Verify prefix trajectories without requiring a completed match."""
    state = State(board.initial_agents(roles), (), frozenset(), 0, 0, ())
    for day, row in enumerate(payload['rows']):
        state = extend(board, state, row['actions'], day)
        if state is None or list(state.score()) != row['score']:
            raise ValueError('Checkpoint prefix does not replay')
    if list(state.score()) != payload['score']:
        raise ValueError('Checkpoint score differs')
    return state


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--fixture', required=True)
    parser.add_argument('--warm-run', action='append', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--checkpoint', required=True)
    parser.add_argument('--prefix', action='append', default=[],
                        help='Start from independently replayed prefixes of the same length')
    parser.add_argument('--width', type=int, default=6)
    parser.add_argument('--probes', type=int, default=10)
    parser.add_argument('--iterations', type=int, default=140)
    parser.add_argument('--combinations', type=int, default=30)
    parser.add_argument('--probe-iterations', type=int, default=70)
    parser.add_argument('--probe-combinations', type=int, default=16)
    parser.add_argument('--toll', type=int, default=5)
    parser.add_argument('--directed-traffic', type=int, default=4)
    parser.add_argument('--seed', type=int, default=20261130)
    parser.add_argument('--coverage-variants', type=int, default=2)
    parser.add_argument('--coverage-seconds', type=float, default=.8)
    parser.add_argument('--redistribute', action='store_true')
    parser.add_argument('--brand-coverage', action='store_true',
                        help='Choose one representative shop per missing brand in the routing repair')
    parser.add_argument('--require-full-prefix', action='store_true',
                        help='Keep only trajectories that covered every available brand on each completed day')
    args = parser.parse_args()
    config = read(args.fixture)
    board = Board.from_json(config)
    matches = [read(path) for path in args.warm_run]
    roles = matches[0].get('agent_types') or matches[0]['roles']
    if any((match.get('agent_types') or match['roles']) != roles for match in matches):
        parser.error('Warm runs must use the same vehicle roles')
    elites = [load_hints(board, roles, match) for match in matches]
    search = CoverageRollout(board, roles, elites, args)
    search.initial_roles = roles
    search.coverage_ceiling = len({spot.brand for spot in board.spots.values() if spot.stocks > 0})
    search.fixture_sha256 = sha256(Path(args.fixture).read_bytes()).hexdigest()
    checkpoint = read(args.checkpoint) if Path(args.checkpoint).exists() else None
    if checkpoint:
        if checkpoint['fixture_sha256'] != search.fixture_sha256 or checkpoint['roles'] != roles:
            parser.error('Checkpoint fixture or roles differ from the requested run')
        historical_parameters = {'prefix': [], 'require_full_prefix': False, 'brand_coverage': False,
                                 **checkpoint['parameters']}
        if historical_parameters != vars(args):
            parser.error('Checkpoint parameters differ. Use the original arguments or a new checkpoint')
        beam = [load_prefix(board, roles, payload) for payload in checkpoint['beam']]
        cached = [load_prefix(board, roles, payload) for payload in checkpoint['cached']]
        # Prefix validation above uses the same current simulator as a fresh search.
        checkpoint = {**checkpoint, 'validated_beam': beam, 'validated_cached': cached}
    prefixes = []
    for path in args.prefix:
        payload = read(path)
        candidates = payload if isinstance(payload, list) else [payload]
        prefixes.extend(load_prefix(board, roles, candidate) for candidate in candidates)
    if prefixes:
        lengths = {len(state.rows) for state in prefixes}
        if len(lengths) != 1 or not 0 < next(iter(lengths)) < len(board.day_steps):
            parser.error('Prefixes must end on the same day before the end of the match')
    began = time.perf_counter()
    best = search.search_from(checkpoint, prefixes)
    proof = replay(config, best.rows, roles, final=list(best.score()), full_record=False)
    save(args.output, {
        'fixture': args.fixture, 'fixture_sha256': search.fixture_sha256, 'roles': roles,
        'parameters': vars(args), 'score': list(best.score()), 'rows': best.rows, 'replay': proof,
        'elapsed_seconds': time.perf_counter()-began,
    })
    print('verified', best.score(), proof, flush=True)


if __name__ == '__main__':
    main()
