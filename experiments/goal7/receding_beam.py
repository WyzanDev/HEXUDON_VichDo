"""Smallest test of mechanism 1: does a RECEDING-HORIZON version of the cross-day beam keep its gain?

Usage: .venv/bin/python experiments/goal7/receding_beam.py WIDTH HORIZON Q01 [Q03 ...]   (CPU-heavy)
The offline beam (experiments/goal2/trajectory_vfa.py) carries WIDTH states over all ten days, which a live
match cannot do: only the submitted day becomes real. Here, each day starts from the single real state:
  1. generate today's candidate fleets with the beam's own generator (candidate_states, cold, no warm run),
     keep the WIDTH best by the beam's rank;
  2. look HORIZON days ahead with a WIDTH-wide beam started from those candidates (own-traffic forecast);
  3. commit the candidate whose descendant ranks best, then move to the next day and repeat.
HORIZON 0 is the greedy-by-day planner and must equal beam_ablation's w1c1 result (checks this wrapper).
Same generator budget as the ablation: iterations 90, combinations 10, seed 20261203, toll 0.
Only board data and the plan's own simulated traffic are used. Each run is replayed with
hexudon.core.simulator.simulate_day from the fixture and must reproduce its score.
Writes artifacts/goal7/receding_beam/w<WIDTH>h<HORIZON>-<map>.json (score, per-day seconds, actions).
"""
from __future__ import annotations

import json
import sys
import time

from common import LIVE_TOTALS, OUT, ROOT, fixture
sys.path.insert(0, str(ROOT / 'experiments/goal2'))
import trajectory_vfa as tv  # noqa: E402
from hexudon.solvers.greedy import select_kinds  # noqa: E402
from hexudon.core.models import Board, Kind, Terrain  # noqa: E402
from hexudon.core.simulator import next_roads, simulate_day  # noqa: E402

ITERATIONS, COMBINATIONS, SEED = 90, 10, 20261203


def access_table(board):
    """End-position preference of trajectory_vfa.search (sum of the 5 nearest spots on clear roads)."""
    metric = tv.Metric(board, {}, {})
    points = [p for p, spot in board.spots.items() if spot.stocks > 0]
    food = {p: sum(sorted(metric.route(p, q).time for q in points if metric.route(p, q))[:5]) for p in points}
    access = []
    for p, terrain in enumerate(board.cells):
        if p in food:
            access.append(food[p])
        elif terrain == Terrain.POND:
            access.append(1000)
        else:
            access.append(min((food[q] + route.time * 3 for q in points if (route := metric.route(q, p))),
                              default=1000))
    return access


def rank(board, state, day, access):
    if day + 1 == len(board.day_steps):
        return state.score()
    congestion = sum(s * s for s in next_roads(board, state.traffic).values())
    patrols = [a for a in state.agents if a.kind == Kind.PATROL]
    debt = sum(max(0, board.day_steps[day + 1] - a.fuel) for a in patrols)
    return (len(state.brands), state.types,
            48 * state.portions - 2 * congestion - sum(access[a.pos] for a in patrols) // 2 - debt // 4,
            state.portions)


def expand(board, state, day, access, slot):
    return tv.candidate_states(board, state, day, access, None, seed=SEED + 101 * day + 211 * slot,
                               iterations=ITERATIONS, combinations=COMBINATIONS, toll=0)


def keep(board, tagged, day, access, width):
    tagged.sort(key=lambda item: rank(board, item[0], day, access), reverse=True)
    out, seen = [], set()
    for state, root in tagged:
        key = tv.signature(state)
        if key not in seen:
            seen.add(key)
            out.append((state, root))
            if len(out) == width:
                break
    return out


def run(width, horizon, q):
    config = fixture(q)
    board = Board.from_json(config)
    kinds = select_kinds(board)
    tv.ensure_ils()
    tv.ensure_tanker()
    access = access_table(board)
    state = tv.State(board.initial_agents(kinds), (), frozenset(), 0, 0, ())
    days, seconds, expansions = len(board.day_steps), [], 0
    for day in range(days):
        started = time.perf_counter()
        first = keep(board, [(s, None) for s in expand(board, state, day, access, 0)], day, access,
                     width if horizon and day + 1 < days else 1)
        roots = [s for s, _ in first]
        frontier = [(s, k) for k, s in enumerate(roots)]
        expansions += 1
        last = day
        for depth in range(1, horizon + 1):
            if day + depth >= days or len(roots) == 1:
                break
            last = day + depth
            grown = []
            for slot, (s, root) in enumerate(frontier):
                grown.extend((n, root) for n in expand(board, s, last, access, slot))
                expansions += 1
            frontier = keep(board, grown, last, access, width)
        best = max(frontier, key=lambda item: rank(board, item[0], last, access))
        state = roots[best[1]]
        seconds.append(round(time.perf_counter() - started, 2))
    # Independent replay from the fixture.
    agents, history, brands, types, servings = board.initial_agents(kinds), [], set(), 0, 0
    for row in state.rows:
        result = simulate_day(board, agents, next_roads(board, history), row['actions'], board.day_steps[row['day']])
        agents = result.agents
        history.append(result.traffic)
        brands |= result.brands
        types += len(result.brands)
        servings += result.servings
    score = [len(brands), types, servings]
    if score != list(state.score()):
        raise SystemExit(f'{q}: replay {score} differs from the search score {list(state.score())}')
    out = {'map': q, 'width': width, 'horizon': horizon, 'score': score, 'delta_servings': servings - LIVE_TOTALS[q],
           'day_seconds': seconds, 'max_day_seconds': max(seconds), 'total_seconds': round(sum(seconds), 1),
           'expansions': expansions, 'iterations': ITERATIONS, 'combinations': COMBINATIONS, 'seed': SEED,
           'roles': kinds, 'daily_parts': [r['daily_parts'] for r in state.rows],
           'rows': [{'day': r['day'], 'actions': r['actions']} for r in state.rows]}
    (OUT / 'receding_beam').mkdir(parents=True, exist_ok=True)
    (OUT / 'receding_beam' / f'w{width}h{horizon}-{q}.json').write_text(json.dumps(out) + '\n')
    print(f'w{width}h{horizon}', q, 'score', score, 'live', LIVE_TOTALS[q], 'delta', out['delta_servings'],
          'max day', out['max_day_seconds'], 'total', out['total_seconds'], flush=True)


if __name__ == '__main__':
    for name in sys.argv[3:]:
        run(int(sys.argv[1]), int(sys.argv[2]), name)
