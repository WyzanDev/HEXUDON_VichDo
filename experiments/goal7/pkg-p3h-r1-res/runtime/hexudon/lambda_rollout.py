"""Goal H-E1 (BR12): choose between the lambda=0 incumbent and a station-style (lambda=1) re-decode by a short
next-day rollout. Multiplayer only, research flag `lambda_rollout` (default off).

Parallel/fortified rollout (Bertsekas 2013 survey, sec. 2): the incumbent is kept unless the rollout of day+1 from
the alternative's handoff state is strictly better on (match types, today+next types, today+next servings).
The alternative keeps the incumbent's stall sequences and re-decodes meetings with Decoder.station_weight = weight.
"""
from __future__ import annotations

from .hybrid import Decoder, visits_from_actions
from .simulator import InvalidPlan, next_roads, simulate_day

WORK_KEYS = ('alns_iterations', 'coverage_seeds', 'master_work', 'master_nodes', 'patrol_beam_work',
             'patrol_ils_iterations', 'patrol_ils_final_iterations', 'exact_route_nodes', 'team_cover_states',
             'team_cover_nodes', 'short_route_work', 'patrol_dp_work', 'cover_handoff_rollout', 'handoff_work',
             'master_columns')


def reduced(options, scale):
    out = dict(options)
    for key in WORK_KEYS:
        if key in out and type(out[key]) is int:
            out[key] = int(out[key] * scale)
    out.update(lambda_rollout=False, multiplayer_topup=False, handoff_candidates=0, cover_handoff_steps=0,
               final_restarts=0, truncate_meet=False, topup_last_leg=False)
    return out


def choose(board, agents, roads, steps, incumbent, decoder, *, day, collected, history, refuel_threshold, seed,
           options, plan_day, topup=None):
    from time import monotonic
    start = monotonic()
    weight = float(options.get('lambda_rollout_weight', 1.0))
    goals = visits_from_actions(board, agents, incumbent.actions)
    saved = Decoder.station_weight
    alternatives = []
    try:
        Decoder.station_weight = weight
        fresh = type(decoder)(board, agents, roads, steps, collected, decoder.threshold,
                              router=decoder.router, refuel_points=decoder.refuel_points)
        for fill in options.get('lambda_rollout_fills', (True,)):
            try:
                alt = fresh.decode(goals, fill=fill).plan
            except InvalidPlan:
                continue
            if topup is not None:
                alt = topup(alt)
            alternatives.append((f'fill={fill}', alt))
    finally:
        Decoder.station_weight = saved
    # Drop alternatives identical to the incumbent's handoff (same actions) or to each other.
    seen, candidates = {tuple(map(tuple, incumbent.actions))}, []
    for name, alt in alternatives:
        sig = tuple(map(tuple, alt.actions))
        if sig not in seen:
            seen.add(sig)
            candidates.append((name, alt))
    if not candidates:
        return incumbent, {'status': 'no distinct alternative', 'calls': 0, 'seconds': monotonic() - start}
    next_day = day + 1
    next_steps = board.day_steps[next_day]
    small = reduced(options, float(options.get('lambda_rollout_scale', 0.1)))
    collected = set(collected or ())

    def rollout(plan):
        hist = [*history, plan.result.traffic] if history is not None else None
        next_r = next_roads(board, hist) if hist is not None else roads
        nxt = plan_day(board, plan.result.agents, next_r, next_steps, collected_brands=collected | plan.result.brands,
                       refuel_threshold=refuel_threshold, seed=seed, search=small, day=next_day,
                       traffic_history=hist)
        res = nxt.result
        return (len(collected | plan.result.brands | res.brands), len(plan.result.brands) + len(res.brands),
                plan.result.servings + res.servings)

    rows = [('incumbent', rollout(incumbent))]
    best, best_score = incumbent, rows[0][1]
    for name, alt in candidates:
        score = rollout(alt)
        rows.append((name, score))
        if score > best_score:
            best, best_score = alt, score
    return best, {'status': 'checked', 'calls': len(rows), 'scores': [[n, list(s)] for n, s in rows],
                  'selected': next(n for n, s in rows if s == best_score), 'seconds': round(monotonic() - start, 3),
                  'today_incumbent': [len(incumbent.result.brands), incumbent.result.servings],
                  'today_selected': [len(best.result.brands), best.result.servings]}
