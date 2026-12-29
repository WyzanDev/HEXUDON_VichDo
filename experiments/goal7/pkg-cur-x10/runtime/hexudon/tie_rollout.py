"""H-TB (BR12_DIAGNOSIS.md sections 22.4, 23.6): choose among today-tied pool plans by a short next-day rollout.

The day's search already holds many plans with exactly the chosen plan's (match types, day types, servings) but a
different end state. Without extra planning, up to `tie_rollout_candidates` of them (most different end states:
highest patrol end fuel, then nearest tanker) are topped up like the incumbent and scored by one reduced next-day
rollout each; the incumbent is kept unless a candidate's rollout is strictly better (fortified). The incumbent is
published before any rollout, so the live deadline falls back to it (plan_before returns the last checkpoint).
Multiplayer only; research flag `tie_rollout` (default off). `tie_guard` adds the v2 time guard to this v1 path.

v2 (section 23.12, flag `tie_model`): the pool ties are capped at `tie_pool` by raw end fuel before the top-up, scored
by the pairwise logistic ranker (handoff_rank_model.json, trained on BR12 dev states only); only the best candidate
whose learned score beats the incumbent is rolled out (2 rollouts instead of 3). Time guard: no rollout unless the
plan_day elapsed time is below `tie_guard_start` seconds, and the candidate rollout only if elapsed + 1.3 x the
incumbent rollout time stays below `tie_budget` seconds.
"""
from __future__ import annotations

from .lambda_rollout import reduced
from .simulator import next_roads


def end_sig(plan):
    return tuple((a.pos, a.fuel) for a in plan.result.agents)


_MODEL = None


def _model():
    global _MODEL
    if _MODEL is None:
        import json
        from pathlib import Path
        _MODEL = json.loads((Path(__file__).with_name('handoff_rank_model.json')).read_text())['weights']
    return _MODEL


def choose(board, agents, roads, steps, incumbent, plans, decoder, *, day, collected, history, refuel_threshold,
           seed, options, plan_day, topup=None, publish=None, started=None):
    from time import monotonic
    start = monotonic()
    if options.get('tie_model'):
        return _choose_v2(board, agents, roads, steps, incumbent, plans, decoder, day=day, collected=collected,
                          history=history, refuel_threshold=refuel_threshold, seed=seed, options=options,
                          plan_day=plan_day, topup=topup, publish=publish, started=start if started is None else started)
    if options.get('tie_guard') and start - started > float(options.get('tie_guard_start', 10.0)):
        return incumbent, {'status': 'time guard (start)', 'calls': 0, 'elapsed': round(start - started, 3)}
    # step 4 (pkg-wb): deterministic work budget. Nested tie rollouts (inside a rollout) are allowed only up to
    # wb_tie_depth levels; the start guard and the candidate guard compare work units with the day's absolute limits.
    from . import workclock as _wc
    wb = _wc.ENABLED and 'tie_start' in _wc.LIMITS
    depth = int(options.get('wb_depth', 0))
    if wb and depth > int(options.get('wb_tie_depth', 0)):
        return incumbent, {'status': 'wb depth cap', 'calls': 0, 'depth': depth}
    if wb and _wc.day_units() > _wc.LIMITS['tie_start']:
        return incumbent, {'status': 'wb guard (start)', 'calls': 0, 'depth': depth}
    target = decoder.key(incumbent)[:3]
    seen, ties = {end_sig(incumbent)}, []
    for p in plans:
        if not hasattr(p, 'result') or decoder.key(p)[:3] != target:
            continue
        cand = p
        if options.get('tie_guard') and monotonic() - started > float(options.get('tie_guard_start', 10.0)):
            break  # top-ups of large tie pools are expensive: stop collecting once past the start guard
        if wb and _wc.day_units() > _wc.LIMITS['tie_start']:
            break  # pkg-wb: the same rule in work units
        if topup is not None:
            topped = topup(p)
            if decoder.key(topped)[:3] == target:  # keep the top-up only when it costs nothing today
                cand = topped
        sig = end_sig(cand)
        if sig in seen:
            continue
        seen.add(sig)
        ties.append(cand)
    if not ties:
        return incumbent, {'status': 'no tied alternative', 'calls': 0}
    patrols = decoder.patrols
    ties.sort(key=lambda p: -sum(p.result.agents[i].fuel for i in patrols))
    ties = ties[:int(options.get('tie_rollout_candidates', 2))]
    small = reduced(options, float(options.get('tie_rollout_scale', 0.25)))
    if wb:
        small['wb_depth'] = depth + 1
    collected = set(collected or ())
    next_day = day + 1
    next_steps = board.day_steps[next_day]

    def rollout(plan):
        hist = [*history, plan.result.traffic] if history is not None else None
        nroads = next_roads(board, hist) if hist is not None else roads
        nxt = plan_day(board, plan.result.agents, nroads, next_steps,
                       collected_brands=collected | plan.result.brands, refuel_threshold=refuel_threshold,
                       seed=seed, search=small, day=next_day, traffic_history=hist).result
        return (len(collected | plan.result.brands | nxt.brands), len(nxt.brands), nxt.servings)

    guard = bool(options.get('tie_guard'))
    guard_start = float(options.get('tie_guard_start', 10.0))
    budget = float(options.get('tie_budget', 21.0))
    if guard and start - started > guard_start:
        return incumbent, {'status': 'time guard (start)', 'calls': 0, 'elapsed': round(start - started, 3)}
    r0 = monotonic()
    u0 = _wc.day_units() if wb else 0.0
    best, best_score = incumbent, rollout(incumbent)
    dt = monotonic() - r0
    du = _wc.day_units() - u0 if wb else 0.0
    scores = [list(best_score)]
    for cand in ties:
        if guard and monotonic() - started + 1.3 * dt > budget:
            break
        if wb and _wc.day_units() + 1.3 * du > _wc.LIMITS['tie_end']:
            break
        s = rollout(cand)
        scores.append(list(s))
        if s > best_score:
            best, best_score = cand, s
            if publish is not None:
                publish(best, 'tie_rollout')
    return best, {'status': 'checked', 'calls': len(scores), 'ties': len(seen) - 1, 'scores': scores,
                  'switched': best is not incumbent, 'seconds': round(monotonic() - start, 3),
                  **({'depth': depth, 'rollout_units': round(du)} if wb else {})}


def _choose_v2(board, agents, roads, steps, incumbent, plans, decoder, *, day, collected, history, refuel_threshold,
               seed, options, plan_day, topup, publish, started):
    from time import monotonic
    from .handoff_features import state_features
    t0 = monotonic()
    diag = {'status': 'checked', 'version': 2, 'calls': 0}
    guard_start = float(options.get('tie_guard_start', 10.0))
    budget = float(options.get('tie_budget', 21.0))
    if t0 - started > guard_start:
        return incumbent, {**diag, 'status': 'time guard (start)', 'elapsed': round(t0 - started, 3)}
    target = decoder.key(incumbent)[:3]
    seen, raw = {end_sig(incumbent)}, []
    for p in plans:
        if not hasattr(p, 'result') or decoder.key(p)[:3] != target:
            continue
        sig = end_sig(p)
        if sig in seen:
            continue
        seen.add(sig)
        raw.append(p)
    if not raw:
        return incumbent, {**diag, 'status': 'no tied alternative'}
    patrols = decoder.patrols
    raw.sort(key=lambda p: -sum(p.result.agents[i].fuel for i in patrols))
    raw = raw[:int(options.get('tie_pool', 6))]
    ties, sigs = [], {end_sig(incumbent)}
    for p in raw:
        cand = p
        if topup is not None:
            topped = topup(p)
            if decoder.key(topped)[:3] == target:
                cand = topped
        sig = end_sig(cand)
        if sig not in sigs:
            sigs.add(sig)
            ties.append(cand)
    if not ties:
        return incumbent, {**diag, 'status': 'no tied alternative after top-up'}
    collected = set(collected or ())
    next_day = day + 1
    next_steps = board.day_steps[next_day]
    days = len(board.day_steps)
    w = _model()

    def nroads_of(plan):
        hist = [*history, plan.result.traffic] if history is not None else None
        return (next_roads(board, hist) if hist is not None else roads), hist

    def score(plan):
        nr, _ = nroads_of(plan)
        f = state_features(board, plan.result.agents, nr, next_steps, collected | plan.result.brands,
                           (days - day - 1) / days, (day + 1) / days)
        f = f + [len(plan.result.brands) - len(incumbent.result.brands),
                 plan.result.servings - incumbent.result.servings]
        return sum(a * b for a, b in zip(w, f))

    s_inc = score(incumbent)
    scored = sorted(((score(c), i) for i, c in enumerate(ties)), reverse=True)
    diag.update(ties=len(ties), model_margin=round(scored[0][0] - s_inc, 4),
                feature_seconds=round(monotonic() - t0, 3))
    if scored[0][0] <= s_inc:
        return incumbent, {**diag, 'status': 'model keeps incumbent', 'seconds': round(monotonic() - t0, 3)}
    cand = ties[scored[0][1]]
    small = reduced(options, float(options.get('tie_rollout_scale', 0.25)))

    def rollout(plan):
        nr, hist = nroads_of(plan)
        nxt = plan_day(board, plan.result.agents, nr, next_steps,
                       collected_brands=collected | plan.result.brands, refuel_threshold=refuel_threshold,
                       seed=seed, search=small, day=next_day, traffic_history=hist).result
        return (len(collected | plan.result.brands | nxt.brands), len(nxt.brands), nxt.servings)

    r0 = monotonic()
    s0 = rollout(incumbent)
    dt = monotonic() - r0
    diag['calls'] = 1
    if monotonic() - started + 1.3 * dt > budget:
        return incumbent, {**diag, 'status': 'time guard (candidate)', 'rollout_seconds': round(dt, 3),
                           'seconds': round(monotonic() - t0, 3)}
    s1 = rollout(cand)
    diag['calls'] = 2
    switched = s1 > s0
    if switched and publish is not None:
        publish(cand, 'tie_rollout')
    return (cand if switched else incumbent), {**diag, 'scores': [list(s0), list(s1)], 'switched': switched,
                                               'rollout_seconds': round(dt, 3), 'seconds': round(monotonic() - t0, 3)}
