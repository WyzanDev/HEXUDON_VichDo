"""Whole-match probe of mechanism 1 on the unmodified live planner (Stage 3 Exact, seed 20261108).

Usage: .venv/bin/python experiments/goal7/rank_probe.py VARIANT Q01 [Q03 ...]   (CPU-heavy; ~3-5 min per map)
  base     the planner as it is; must reproduce the saved live totals (checks this runner)
  tie      end-of-day choice among the day's validated candidate fleets with the SAME servings and at least
           today's brands: fewest sum(status^2) on tomorrow's forecast roads (own traffic of the last two
           days), then the planner's own key. Today's score cannot change.
  trade2   same, but a candidate may give up to 2 servings today; rank = 48*servings - 2*sum(status^2),
           the weights of the offline cross-day beam (experiments/legacy/practice_trajectory.py::search.rank)
Nothing under hexudon/ is edited: hexudon.cover.handoff.choose is replaced inside this process only. The planner
calls it once per day with every candidate fleet it validated (not on the last day, and not on boards the
early-polish guard covers: of the Practice maps that is Q03, where the probe therefore changes nothing).
On days where the planner's own two-day window applies (next day <= 105 steps and shorter than today) the
original choice runs first and the rank is applied to its result only as a tie-break on equal servings.
Writes artifacts/goal7/rank_probe/<variant>-<map>.json. Offline, own-traffic forecast, nothing is submitted.
"""
from __future__ import annotations

from collections import Counter
import json
import sys
import time

from common import GAMES, LIVE_RUN, LIVE_TOTALS, OUT, ROOT, fixture
import hexudon.cover.handoff as handoff
from hexudon.core.models import Board
from hexudon.solvers.planning import day_seed
from hexudon.solvers.research_v3 import plan_day
from hexudon.core.simulator import next_roads

ORIGINAL = handoff.choose


def make_choose(slack, log):
    def choose(board, agents, roads, steps, incumbent, proposals, decoder, *, day, history, seed, keep,
               slack: int = 0, next_limit=105, route_work=0, _trade=slack):
        chosen, diagnostic, continuation = ORIGINAL(
            board, agents, roads, steps, incumbent, proposals, decoder, day=day, history=history, seed=seed,
            keep=keep, slack=slack, next_limit=next_limit, route_work=route_work)
        if day is None or day + 1 >= len(board.day_steps):
            return chosen, diagnostic, continuation
        windowed = diagnostic.get('calls', 0) > 0
        allow = 0 if windowed else _trade
        recent = history[-1] if history else Counter()

        def congestion(plan):
            return sum(s * s for s in next_roads(board, [recent, plan.result.traffic]).values())

        pool = [p for p in [chosen, *proposals] if hasattr(p, 'result')
                and chosen.result.brands <= p.result.brands
                and p.result.servings >= chosen.result.servings - allow]
        scored = {}
        for p in pool:
            signature = tuple(tuple(row) for row in p.actions)
            if signature not in scored:
                scored[signature] = (48 * p.result.servings - 2 * congestion(p), decoder.key(p), p)
        best = max(scored.values(), key=lambda item: item[:2])[2]
        if windowed and best is not chosen:
            continuation = None  # the stored next-day route belongs to the fleet the window chose
        log.append({'day': day, 'candidates': len(scored), 'windowed': windowed,
                    'changed': best is not chosen, 'servings': [chosen.result.servings, best.result.servings],
                    'congestion': [congestion(chosen), congestion(best)]})
        return best, {**diagnostic, 'calls': diagnostic.get('calls', 0), 'goal7_rank': log[-1]}, continuation
    return choose


def run(variant, q):
    data = json.loads((ROOT / 'runs' / GAMES[q] / LIVE_RUN / 'result.json').read_text())
    board = Board.from_json(fixture(q))
    agents = board.initial_agents(data['agent_types'])
    log = []
    handoff.choose = ORIGINAL if variant == 'base' else make_choose({'tie': 0, 'trade2': 2}[variant], log)
    history, brands, continuation, rows = [], set(), None, []
    started = time.perf_counter()
    for day, steps in enumerate(board.day_steps):
        roads = next_roads(board, history)
        t = time.perf_counter()
        plan = plan_day(board, agents, roads, steps, collected_brands=brands,
                        refuel_threshold=data['planner'].get('refuel_threshold', .25),
                        seed=day_seed(data['seed'], board, day), search=data['planner'].get('search', {}),
                        day=day, traffic_history=history, continuation=continuation)
        agents = plan.result.agents
        brands.update(plan.result.brands)
        history.append(plan.result.traffic)
        continuation = getattr(plan, 'continuation', None)
        status = list(next_roads(board, history).values())
        rows.append({'day': day, 'steps': steps, 'servings': plan.result.servings,
                     'types': len(plan.result.brands), 'seconds': round(time.perf_counter() - t, 1),
                     'live_servings': data['rows'][day]['result']['parts_today'],
                     'next_busy_cells': status.count(1), 'next_jam_cells': status.count(2),
                     'actions': plan.actions})
    score = [len(brands), sum(r['types'] for r in rows), sum(r['servings'] for r in rows)]
    out = {'map': q, 'variant': variant, 'score': score, 'live_score': data['final'],
           'delta_servings': score[2] - LIVE_TOTALS[q], 'seconds': round(time.perf_counter() - started, 1),
           'max_day_seconds': max(r['seconds'] for r in rows), 'rank_log': log, 'rows': rows}
    (OUT / 'rank_probe').mkdir(parents=True, exist_ok=True)
    (OUT / 'rank_probe' / f'{variant}-{q}.json').write_text(json.dumps(out) + '\n')
    print(variant, q, 'score', score, 'live', data['final'], 'delta', out['delta_servings'],
          'changed days', sum(1 for r in log if r['changed']), f"{out['seconds']}s", flush=True)


if __name__ == '__main__':
    for name in sys.argv[2:]:
        run(sys.argv[1], name)
