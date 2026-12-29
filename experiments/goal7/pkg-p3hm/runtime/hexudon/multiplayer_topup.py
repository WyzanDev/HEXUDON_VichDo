"""Try one tanker-only fuel handoff using the observed multiplayer road state.

This is a bounded candidate search, not an optimality or next-day traffic claim.
Patrol commands are fixed and the simultaneous fleet replay is authoritative.
"""
from __future__ import annotations

import os
import subprocess
import time

from .hybrid import HybridPlan
from .models import Kind
from .route_master import observed_rendezvous
from .simulator import InvalidPlan, simulate_day
from .tanker_timeline import TankerScheduler


def refine(board, agents, roads, steps, incumbent, *, next_steps, floor_share=0.0):
    """Keep a tanker reschedule only if usable terminal patrol fuel increases.

    Search rewards full-capacity fills; acceptance clips each patrol's fuel to
    the next day's nominal fuel demand. A small individual loss is allowed when
    the clipped fleet sum strictly improves. No opponent history is inferred.
    """
    info = {'status': 'unsupported', 'mode': 'multiplayer_tanker_topup',
            'selected': False, 'certified': False}
    patrols = [i for i, agent in enumerate(agents) if agent.kind == Kind.PATROL]
    tankers = [i for i, agent in enumerate(agents) if agent.kind == Kind.REFUEL]
    if (board.players <= 1 or next_steps <= 0 or steps <= 0
            or len(tankers) != 1 or not 1 <= len(patrols) <= 6):
        return incumbent, info

    tanker = tankers[0]
    cap = min(board.fuel_limit, next_steps * 6 // 5)
    info.update(target_fuel=board.fuel_limit, acceptance_fuel_cap=cap)
    try:
        # Uniform current-road occupancy costs; do not forecast unseen teams.
        scheduler = TankerScheduler(board, roads, steps, {pos: 1 for pos in roads})
        actions = scheduler.plan(agents, [list(row) for row in incumbent.actions],
                                 target_fuel=board.fuel_limit, fuel_weight=5,
                                 validate=False)
    except subprocess.TimeoutExpired:
        info['status'] = 'native timeout'
        return incumbent, info
    except (InvalidPlan, OSError, subprocess.SubprocessError, ValueError) as error:
        info.update(status='schedule unavailable or invalid', error=type(error).__name__)
        return incumbent, info
    if actions is None or actions == incumbent.actions:
        info['status'] = 'no alternate schedule'
        return incumbent, info
    if (len(actions) != len(agents)
            or any(actions[i] != incumbent.actions[i] for i in range(len(agents))
                   if i != tanker)):
        info['status'] = 'alternate changed fixed commands'
        return incumbent, info
    try:
        result = simulate_day(board, agents, roads, actions, steps, capture=True)
    except InvalidPlan:
        info['status'] = 'alternate failed fleet replay'
        return incumbent, info
    if (result.brands, result.servings) != (incumbent.result.brands,
                                          incumbent.result.servings):
        info['status'] = 'alternate changed current score'
        return incumbent, info

    before = [incumbent.result.agents[i].fuel for i in patrols]
    after = [result.agents[i].fuel for i in patrols]
    old_sum = sum(min(cap, fuel) for fuel in before)
    new_sum = sum(min(cap, fuel) for fuel in after)
    if floor_share:
        # goal7: shortfall below the floor first (summed over patrols), then the capped sum.
        floor = int(board.fuel_limit * floor_share)
        old_sum = (-sum(max(0, floor - f) for f in before), old_sum)
        new_sum = (-sum(max(0, floor - f) for f in after), new_sum)
    old_endpoint = incumbent.result.agents[tanker].pos
    new_endpoint = result.agents[tanker].pos
    info.update(status='checked', before=old_sum, after=new_sum,
                patrol_indices=patrols, patrol_fuel_before=before,
                patrol_fuel_after=after,
                patrol_fuel_delta=[new - old for old, new in zip(before, after)],
                tanker_endpoint_before=old_endpoint, tanker_endpoint_after=new_endpoint,
                tanker_endpoint_changed=new_endpoint != old_endpoint,
                selected=new_sum > old_sum)
    if new_sum <= old_sum:
        return incumbent, info
    meetings = observed_rendezvous(result, agents)
    result.frames.clear()
    return HybridPlan(actions, result, meetings), info


def memoized_topup(board, agents, roads, steps, *, next_steps, floor_share=0.0):
    """Stage 1b (p3hc): topup callable for one plan_day call, memoised on the plan's actions.

    refine() is a pure function of incumbent.actions within a plan_day call (board, agents, roads, steps and
    next_steps are fixed, incumbent.result follows from the actions). A hit replays the work-count increments
    recorded on the first computation (same keys, same order) so fixed-work accounting is unchanged.
    HEXUDON_TOPUP_MEMO=0 disables; HEXUDON_P3C_VERIFY=1 recomputes every hit and asserts equal plan and counts."""
    from . import workclock

    def compute(plan):
        return refine(board, agents, roads, steps, plan, next_steps=next_steps, floor_share=floor_share)

    if os.environ.get('HEXUDON_TOPUP_MEMO', '1') == '0':
        return lambda plan: compute(plan)[0]
    verify = os.environ.get('HEXUDON_P3C_VERIFY') == '1'
    stats_file = os.environ.get('HEXUDON_P3C_STATS')
    memo = {}
    memo_wall = {}

    def stat(hit, wall):
        if stats_file:
            import json
            with open(stats_file, 'a') as handle:
                handle.write(json.dumps({'k': 'topup', 'pid': os.getpid(), 'hit': hit, 'wall': round(wall, 6)}) + '\n')

    def check(ok, what, extra=None):
        if not ok:
            log = os.environ.get('HEXUDON_P3C_VERIFY_LOG')
            if log:
                with open(log, 'a') as handle:
                    handle.write(f'{os.getpid()} {what} {extra}\n')
            raise AssertionError(what)

    def delta_since(before):
        after = workclock.COUNTS
        return [(k, v - before.get(k, 0)) for k, v in after.items() if v != before.get(k, 0)]

    def topup(plan):
        key = tuple(tuple(row) for row in plan.actions)
        hit = memo.get(key)
        if hit is not None:
            same, topped, deltas = hit
            if verify:
                before = dict(workclock.COUNTS)
                again, info = compute(plan)
                check(delta_since(before) == deltas, 'topup memo: work-count delta mismatch', (delta_since(before), deltas))
                check((again is plan) == same, 'topup memo: identity mismatch')
                if not same:
                    check((again.actions == topped.actions and again.result.brands == topped.result.brands
                            and again.result.servings == topped.result.servings
                            and [a.fuel for a in again.result.agents] == [a.fuel for a in topped.result.agents]
                            and [a.pos for a in again.result.agents] == [a.pos for a in topped.result.agents]
                            and again.rendezvous == topped.rendezvous
                            and again.diagnostics == topped.diagnostics and again.continuation == topped.continuation), 'topup memo: plan mismatch')
                return plan if same else topped
            for k, n in deltas:
                workclock.add(k, n)
            stat(True, memo_wall.get(key, 0.0))
            return plan if same else topped
        before = dict(workclock.COUNTS)
        t0 = time.perf_counter()
        topped, info = compute(plan)
        memo_wall[key] = time.perf_counter() - t0
        stat(False, memo_wall[key])
        deltas = delta_since(before)
        if (info.get('status') != 'native timeout'
                and info.get('error') not in ('OSError', 'SubprocessError', 'CalledProcessError', 'TimeoutExpired')):
            memo[key] = (topped is plan, topped, deltas)
        return topped

    return topup


def truncate_meet(board, agents, roads, steps, incumbent, decoder, *, day, history, seed,
                  patrol_cuts=6, tanker_cuts=16, keep=2, max_loss=6, max_brand_loss=0,
                  route_work=300_000):
    """Goal7 research: stop a low-fuel patrol early and send the tanker to meet it there.

    Candidates drop the patrol's last few commands (it waits at a command boundary) and reroute the tanker
    from one of its boundaries to that cell. Today's brands must be kept; up to `max_loss` servings may be
    given up. The best `keep` candidates by (fuel floor, servings) and the incumbent are each scored over a
    two-day window (today plus a solved next day on forecast roads); the incumbent wins ties.
    """
    from .coordinated import plan_day as coordinated_day
    from .hybrid import CachedRouter
    from .patrol_dp import command_boundaries
    from .short_routes import refine as refine_short
    from .simulator import next_roads
    from .terminal_access import AccessDecoder
    info = {'status': 'skipped'}
    patrols = [i for i, agent in enumerate(agents) if agent.kind == Kind.PATROL]
    tankers = [i for i, agent in enumerate(agents) if agent.kind == Kind.REFUEL]
    if (board.players <= 1 or day is None or day + 1 >= len(board.day_steps) or steps <= 0
            or len(tankers) != 1 or not patrols):
        return incumbent, info, None
    next_steps = board.day_steps[day + 1]
    cap = min(board.fuel_limit, next_steps * 6 // 5)
    floor = cap // 2

    def key(result):
        fuels = [result.agents[i].fuel for i in patrols]
        return sum(min(floor, f) for f in fuels), sum(min(cap, f) for f in fuels)

    low = sorted((i for i in patrols if incumbent.result.agents[i].fuel < floor),
                 key=lambda i: (incumbent.result.agents[i].fuel, i))[:2]
    if not low:
        info['status'] = 'no low patrol'
        return incumbent, info, None
    tanker = tankers[0]
    router = CachedRouter(board, roads)
    tcuts = command_boundaries(board, agents[tanker], roads, incumbent.actions[tanker], steps)
    tcuts = tcuts[::max(1, len(tcuts) // tanker_cuts)] + tcuts[-1:]
    base_key, base_brands = key(incumbent.result), incumbent.result.brands
    pool, tried = [], 0
    from collections import Counter
    reasons = Counter()

    import re

    def repaired(actions, rounds=4):
        """Simulate; a patrol that runs dry stops (waits) before the failing move. Mutates actions."""
        for _ in range(rounds + 1):
            try:
                return simulate_day(board, agents, roads, actions, steps, capture=True)
            except InvalidPlan as error:
                match = re.match(r'Agent (\d+), step (\d+): insufficient fuel', str(error))
                if not match:
                    return None
                i, step = int(match.group(1)), int(match.group(2))
                if agents[i].kind != Kind.PATROL:
                    return None
                rows = command_boundaries(board, agents[i], roads, actions[i], steps)
                index = next(idx for idx, time, _ in reversed(rows) if time <= step and idx < len(actions[i]))
                actions[i] = actions[i][:index] + ([-(steps - step)] if steps > step else [])
                reasons['repairs'] += 1
        return None
    for p in low:
        pcuts = [row for row in command_boundaries(board, agents[p], roads, incumbent.actions[p], steps)
                 if row[0] < len(incumbent.actions[p])]
        for pindex, ptime, cell in pcuts[-patrol_cuts:]:
            patrol_cmds = list(incumbent.actions[p][:pindex]) + ([-(steps - ptime)] if steps > ptime else [])
            for tindex, ttime, tcell in tcuts:
                route = router.route(tcell, cell) if tcell != cell else None
                if tcell != cell and route is None:
                    continue
                arrive = ttime + (route.time if route else 0)
                if arrive >= steps:
                    continue
                cmds = list(incumbent.actions[tanker][:tindex]) + (list(route.directions) if route else [])
                if steps > arrive:
                    cmds.append(-(steps - arrive))
                actions = [list(row) for row in incumbent.actions]
                actions[p], actions[tanker] = patrol_cmds, cmds
                tried += 1
                result = repaired(actions)
                if result is None:
                    reasons['invalid'] += 1
                    continue
                if len(base_brands - result.brands) > max_brand_loss:
                    reasons['brands'] += 1
                    continue
                if result.servings < incumbent.result.servings - max_loss:
                    reasons['servings'] += 1
                    continue
                k = key(result)
                if k[0] <= base_key[0]:
                    reasons['fuel'] += 1
                if k[0] > base_key[0]:
                    pool.append((k, (len(result.brands), result.servings), actions, result))
    info.update(status='checked', low=low, tried=tried, feasible=len(pool), before=list(base_key), reasons=dict(reasons))
    if not pool:
        return incumbent, info, None
    pool.sort(key=lambda row: (row[0][0], row[1], row[0][1]), reverse=True)
    plans = [incumbent]
    for k, _, actions, result in pool[:keep]:
        meetings = observed_rendezvous(result, agents)
        result.frames.clear()
        plans.append(HybridPlan(actions, result, meetings))

    search = dict(coverage_seeds=5, alns_iterations=48, coverage_beam_width=48, coverage_beam_branches=12,
                  local_candidates=12, rescue_candidates=24, exchange_candidates=12, exchange_rounds=1)
    next_seed = seed ^ 0xD1B54A32D192ED03
    chosen, best, continuation, evaluations = incumbent, None, None, []
    for plan in plans:
        brands = decoder.brands | plan.result.brands
        predicted = next_roads(board, [*history, plan.result.traffic]) if history is not None else roads
        cars = plan.result.agents
        future = coordinated_day(board, cars, predicted, next_steps, collected_brands=brands, seed=next_seed,
                                 refuel_threshold=decoder.threshold, search=search, native_search=True)
        if route_work:
            future, _ = refine_short(board, cars, predicted, next_steps, future,
                                     AccessDecoder(board, cars, predicted, next_steps, brands, decoder.threshold),
                                     work_limit=route_work)
        window = (len(brands | future.result.brands), len(plan.result.brands) + len(future.result.brands),
                  plan.result.servings + future.result.servings)
        evaluations.append({'parts': plan.result.servings, 'next_parts': future.result.servings,
                            'window': list(window), 'fuel_key': list(key(plan.result))})
        if best is None or window > best:
            chosen, best = plan, window
            continuation = {'day': day + 1, 'actions': future.actions}
    info.update(evaluations=evaluations, selected=chosen is not incumbent)
    return chosen, info, (continuation if chosen is not incumbent else None)


def last_leg(board, agents, roads, steps, incumbent, *, next_steps, max_cuts=24):
    """Goal7 research: send the tanker, after one of its command boundaries, straight to the end cell of
    the patrol with least fuel, so no patrol starts tomorrow nearly empty.

    Patrol commands are unchanged. A candidate counts only if the full fleet replays with today's brands
    and servings unchanged. Candidates are ranked by (fuel below half the next-day cap, then capped fuel
    sum), both clipped per patrol, and replace the incumbent only when strictly better.
    """
    from .hybrid import CachedRouter
    from .patrol_dp import command_boundaries
    info = {'status': 'skipped'}
    patrols = [i for i, agent in enumerate(agents) if agent.kind == Kind.PATROL]
    tankers = [i for i, agent in enumerate(agents) if agent.kind == Kind.REFUEL]
    if board.players <= 1 or next_steps <= 0 or steps <= 0 or len(tankers) != 1 or not patrols:
        return incumbent, info
    tanker = tankers[0]
    cap = min(board.fuel_limit, next_steps * 6 // 5)
    floor = cap // 2

    def key(result):
        fuels = [result.agents[i].fuel for i in patrols]
        return sum(min(floor, f) for f in fuels), sum(min(cap, f) for f in fuels)

    best_key, best = key(incumbent.result), None
    info.update(status='checked', before=list(best_key), tried=0)
    router = CachedRouter(board, roads)
    ends = sorted(patrols, key=lambda i: (incumbent.result.agents[i].fuel, i))
    targets = [incumbent.result.agents[i].pos for i in ends[:2]]
    cuts = command_boundaries(board, agents[tanker], roads, incumbent.actions[tanker], steps)
    cuts = cuts[::max(1, len(cuts) // max_cuts)] + cuts[-1:]
    for target in targets:
        for index, elapsed, cell in cuts:
            route = router.route(cell, target) if cell != target else None
            travel = route.time if route else 0
            if (cell != target and route is None) or elapsed + travel + 1 > steps:
                continue
            commands = list(incumbent.actions[tanker][:index]) + (list(route.directions) if route else [])
            if steps - elapsed - travel > 0:
                commands.append(-(steps - elapsed - travel))
            actions = [list(row) for row in incumbent.actions]
            actions[tanker] = commands
            info['tried'] += 1
            try:
                result = simulate_day(board, agents, roads, actions, steps, capture=True)
            except InvalidPlan:
                continue
            if (result.brands, result.servings) != (incumbent.result.brands, incumbent.result.servings):
                continue
            k = key(result)
            if k > best_key:
                best_key, best = k, (actions, result)
    info['after'] = list(best_key)
    info['selected'] = best is not None
    if best is None:
        return incumbent, info
    actions, result = best
    meetings = observed_rendezvous(result, agents)
    result.frames.clear()
    return HybridPlan(actions, result, meetings), info


def fuel_repair_candidates(board, agents, roads, steps, plan, decoder, *, floor_share=0.5, cuts=12, per_patrol=2):
    """Goal7: plans whose low-fuel patrols end the day on the tanker's final cell (refilled there).

    For each patrol ending below `floor_share` of the fuel limit, cut its commands at one of its later
    command boundaries and route it to the tanker's end cell, arriving before the last step. The tanker is
    unchanged, so it sits on that cell at the end of the day and refuels the patrol. Candidates keep today's
    brands (fleet replay) and are ranked by servings; up to `per_patrol` per low patrol plus one combining
    the best repair of each low patrol. Returns (plans, info).
    """
    from .hybrid import CachedRouter
    from .patrol_dp import command_boundaries
    info = {'low': [], 'tried': 0, 'kept': 0}
    patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
    tankers = [i for i, a in enumerate(agents) if a.kind == Kind.REFUEL]
    if board.players <= 1 or len(tankers) != 1 or steps <= 0:
        return [], info
    floor = int(board.fuel_limit * floor_share)
    ends = plan.result.agents
    low = [i for i in patrols if ends[i].fuel < floor and ends[i].pos != ends[tankers[0]].pos]
    info['low'] = low
    if not low:
        return [], info
    target = ends[tankers[0]].pos
    trace = simulate_day(board, agents, roads, plan.actions, steps, capture=True)
    router = CachedRouter(board, roads)
    best = {}
    for p in low:
        rows = [row for row in command_boundaries(board, agents[p], roads, plan.actions[p], steps)
                if row[0] < len(plan.actions[p]) or row[1] < steps]
        rows = rows[len(rows) // 3:]
        rows = rows[::max(1, len(rows) // cuts)] + rows[-1:]
        found = []
        for index, elapsed, cell in rows:
            if elapsed >= steps:
                continue
            fuel = trace.frames[elapsed]['agents'][p]['fuel']
            route = router.feasible(cell, target, steps - elapsed - 1, fuel) if cell != target else None
            if cell != target and route is None:
                continue
            arrive = elapsed + (route.time if route else 0)
            commands = list(plan.actions[p][:index]) + (list(route.directions) if route else [])
            if steps > arrive:
                commands.append(-(steps - arrive))
            actions = [list(row) for row in plan.actions]
            actions[p] = commands
            info['tried'] += 1
            try:
                result = simulate_day(board, agents, roads, actions, steps)
            except InvalidPlan:
                continue
            if not plan.result.brands <= result.brands or result.agents[p].fuel < floor:
                continue
            found.append((result.servings, index, commands))
        found.sort(reverse=True)
        best[p] = found[:per_patrol]
    out, combos = [], []
    for p, rows in best.items():
        for _, _, commands in rows:
            actions = [list(row) for row in plan.actions]
            actions[p] = commands
            combos.append(actions)
    if len([p for p in best if best[p]]) > 1:
        actions = [list(row) for row in plan.actions]
        for p, rows in best.items():
            if rows:
                actions[p] = rows[0][2]
        combos.append(actions)
    for actions in combos:
        try:
            result = simulate_day(board, agents, roads, actions, steps, capture=True)
        except InvalidPlan:
            continue
        if not plan.result.brands <= result.brands:
            continue
        meetings = observed_rendezvous(result, agents)
        result.frames.clear()
        out.append(HybridPlan(actions, result, meetings))
    info['kept'] = len(out)
    info['repairs'] = [{'fuel': [r.result.agents[i].fuel for i in patrols], 'parts': r.result.servings}
                       for r in out]
    return out, info
