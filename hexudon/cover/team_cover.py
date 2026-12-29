"""Fleet-wide brand cover: in-day repair and a coverage-aware handoff.

When every brand has few spots, the day's distinct types depend on the whole fleet visiting almost every
spot. A native search (experiments/native/team_cover.cpp) enumerates the spot sets each patrol can visit in
time and splits the brands among the patrols so that the fewest are missed.

`refine` repairs a day whose incumbent misses brands. Fleets are searched under three fuel assumptions:
every patrol runs on the fuel it holds, one patrol may need a tanker meeting, or any may. Each fleet is
replayed with a re-planned tanker and kept only when the full simulator confirms a higher planning key.

`choose_handoff` picks today's plan by what it leaves for tomorrow. Brands lost on a short day are mostly
decided the evening before, by where the patrols stop and how much fuel they keep. Every plan the search
produced today is scored by the brands tomorrow's fleet can still cover from its end state, on the fuel it
holds and with one refuel, and the best state wins among plans that keep today's types.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import os
from pathlib import Path
import subprocess
import time

from hexudon.solvers.hybrid import CachedRouter, HybridPlan
from hexudon.cover.route_master import observed_rendezvous
from hexudon.core.simulator import InvalidPlan, next_roads, simulate_day

_BINARY = None


def ensure_native():
    global _BINARY
    if _BINARY is None:
        root = Path(__file__).resolve().parents[2]
        source = root / 'hexudon/native/src/team_cover.cpp'
        digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
        binary = root / 'build/native' / ('team-cover-' + digest)
        binary.parent.mkdir(parents=True, exist_ok=True)
        if not binary.exists():
            temporary = binary.with_name(binary.name + f'.building-{os.getpid()}')
            subprocess.run(['g++', '-std=c++17', '-O3', '-DNDEBUG', str(source), '-o', str(temporary)],
                           check=True, capture_output=True)
            temporary.replace(binary)
        _BINARY = binary
    return _BINARY


class Network:
    """Shortest-time closure of the stocked spots, shared by every search on one day's roads."""

    def __init__(self, board, router, steps):
        self.board, self.router, self.steps = board, router, steps
        self.points = sorted(p for p, spot in board.spots.items() if spot.stocks > 0)
        labels = sorted({board.spots[p].brand for p in self.points})
        self.supported = bool(self.points) and len(self.points) <= 57 and len(labels) <= 64
        self.brands = len(labels)
        index = {brand: k for k, brand in enumerate(labels)}
        self.routes = {}
        self.lines = [' '.join(str(index[board.spots[p].brand]) for p in self.points)]
        if self.supported:
            rows = [self.row(p) for p in self.points]
            self.lines.extend(times for times, _ in rows)
            self.lines.extend(fuels for _, fuels in rows)

    def row(self, source):
        """Time and fuel from a cell to every spot, as two input lines."""
        times, fuels = [], []
        for target in self.points:
            if source == target:
                times.append(0)
                fuels.append(0)
                continue
            route = self.routes[source, target] = self.router.route(source, target)
            times.append(route.time if route is not None else self.steps + 1)
            fuels.append(route.fuel if route is not None else self.board.fuel_limit + 1)
        return ' '.join(map(str, times)), ' '.join(map(str, fuels))

    def commands(self, source, path):
        commands = []
        for point in path:
            target = self.points[point]
            if target != source:
                commands.extend(self.routes[source, target].directions)
            source = target
        return commands


def fuel_on_hand(board, agents, patrols, tankers):
    """A patrol sharing a tanker's cell at the start of the day is refuelled at once."""
    cells = {agents[j].pos for j in tankers}
    return {i: board.fuel_limit if agents[i].pos in cells else agents[i].fuel for i in patrols}


def solve(board, router, agents, patrols, tankers, steps, *, states, nodes, solutions, max_drop,
          levels=1, timeout=10):
    """Fleets of routes missing the fewest brands, least fuel first.

    Returns (fleets, diagnostic). A fleet holds the missed-brand count, the fuel assumption it was found
    under (`refuels` is 0, 1 or None for any number of meetings) and, per patrol, (time, fuel, commands,
    spots); fuel is the route's total need. Fleets are reported per assumption for `levels` consecutive
    numbers of missed brands.
    """
    network = Network(board, router, steps)
    if not network.supported or not patrols:
        return [], {'status': 'unsupported map size'}
    have = fuel_on_hand(board, agents, patrols, tankers)
    modes = [(0, [(0, have[i], 1) for i in patrols])]
    modes.extend((1, [(0, have[i], int(i != free)) for i in patrols]) for free in patrols
                 if have[free] < board.fuel_limit and tankers)
    if tankers:
        modes.append((None, [(0, have[i], 0) for i in patrols]))
    lines = [f'solve {len(patrols)} {len(network.points)} {steps} {states} {nodes} {solutions} {max_drop} {levels}',
             *network.lines]
    for i in patrols:
        lines.extend(network.row(agents[i].pos))
    lines.append(str(len(modes)))
    lines.extend(' '.join(f'{delay} {budget} {hard}' for delay, budget, hard in mode) for _, mode in modes)
    try:
        output = subprocess.run([str(ensure_native())], input='\n'.join(lines) + '\n', text=True,
                                capture_output=True, check=True, timeout=timeout).stdout.splitlines()
    except subprocess.TimeoutExpired:
        return [], {'status': 'native timeout'}
    enumeration = [dict(zip(('states', 'complete', 'sets', 'reachable', 'resource_exact'),
                            map(int, line.split())))
                   for line in output[:len(patrols)]]
    count, work, complete = map(int, output[len(patrols)].split())
    fleets, cursor, seen = [], len(patrols) + 1, set()
    for _ in range(count):
        mode, cost, lost = map(int, output[cursor].split())
        fleet = {'cost': cost, 'missing': lost, 'refuels': modes[mode][0], 'routes': {}}
        for k, i in enumerate(patrols):
            time, fuel, size, *path = map(int, output[cursor + 1 + k].split())
            if size != len(path):
                raise RuntimeError('Invalid native cover route')
            fleet['routes'][i] = (time, fuel, network.commands(agents[i].pos, path),
                                  [network.points[p] for p in path])
        cursor += 1 + len(patrols)
        signature = tuple(tuple(route[2]) for route in fleet['routes'].values())
        if signature not in seen:
            seen.add(signature)
            fleets.append(fleet)
    # Most brands first; among equals the fleet needing the fewest tanker meetings, then the least fuel.
    fleets.sort(key=lambda fleet: (fleet['missing'], 9 if fleet['refuels'] is None else fleet['refuels'],
                                   fleet['cost']))
    diagnostic = {'status': 'checked', 'patrols': enumeration, 'fleets': len(fleets),
                  'missing': fleets[0]['missing'] if fleets else None,
                  'missing_without_refuel': min((f['missing'] for f in fleets if f['refuels'] == 0), default=None),
                  'nodes': work, 'exact': bool(complete) and all(
                      row['complete'] and row['resource_exact'] for row in enumeration)}
    return fleets, diagnostic


def evaluate(board, router, steps, fleets, *, states, nodes, max_drop, timeout=10):
    """Brands a fleet would miss from each day-start state: [(without refuel, with one refuel, exact)].

    `fleets` lists states as [(cell, fuel)] per patrol. Returns None when the map is unsupported or the
    native search runs out of time. `exact` certifies the shortest-route closure only when its fuel/time
    resources are proportional; a completed search on other resources remains a heuristic estimate.
    """
    network = Network(board, router, steps)
    if not network.supported or not fleets:
        return None
    cells = sorted({cell for fleet in fleets for cell, _ in fleet})
    index = {cell: k for k, cell in enumerate(cells)}
    lines = [f'evaluate {len(fleets[0])} {len(network.points)} {steps} {states} {nodes} {max_drop} '
             f'{board.fuel_limit}', *network.lines, str(len(cells))]
    for cell in cells:
        lines.extend(network.row(cell))
    lines.append(str(len(fleets)))
    lines.extend(' '.join(f'{index[cell]} {fuel}' for cell, fuel in fleet) for fleet in fleets)
    try:
        output = subprocess.run([str(ensure_native())], input='\n'.join(lines) + '\n', text=True,
                                capture_output=True, check=True, timeout=timeout).stdout.splitlines()
    except subprocess.TimeoutExpired:
        return None
    return [tuple(map(int, line.split())) for line in output]


def refine(board, agents, roads, steps, incumbent, decoder, *, states, nodes, solutions, tries, levels,
           next_steps, history):
    """Replace the fleet's routes when a cover with more brands survives tanker planning and replay."""
    from hexudon.tanker.tanker_timeline import TankerScheduler

    patrols, tankers = list(decoder.patrols), list(decoder.tankers)
    available = {spot.brand for spot in board.spots.values() if spot.stocks > 0}
    missing = len(available - incumbent.result.brands)
    if not missing:
        return incumbent, {'status': 'incumbent covers every brand'}
    if len(tankers) != 1:
        return incumbent, {'status': 'unsupported fleet'}
    fleets, diagnostic = solve(board, decoder.router, agents, patrols, tankers, steps, states=states,
                               nodes=nodes, solutions=solutions, max_drop=missing - 1, levels=levels)
    diagnostic['incumbent_missing'] = missing
    if not fleets:
        return incumbent, diagnostic
    recent = history[-1] if history else Counter()
    penalties = {p: 1 + int(recent.get(p, 0) >= board.busy_threshold - 2)
                 + int(recent.get(p, 0) >= board.jammed_threshold - 2) for p in roads}
    target = min(board.fuel_limit, next_steps * 6 // 5) if next_steps else 0
    scheduler = TankerScheduler(board, roads, steps, penalties)
    best, best_key = incumbent, decoder.key(incumbent)
    diagnostic.update(tries=0, replayed=0, accepted=0)
    level, tried = None, 0
    for fleet in fleets:
        # Fleets arrive grouped by missed brands, fewest first: stop at the first group with a better plan.
        if fleet['missing'] != level:
            if best is not incumbent:
                break
            level, tried = fleet['missing'], 0
        if tried == tries:
            continue
        tried += 1
        diagnostic['tries'] += 1
        actions = [list(row) for row in incumbent.actions]
        for i, (_, _, commands, _) in fleet['routes'].items():
            actions[i] = list(commands)
        try:
            planned = scheduler.plan(agents, actions, target_fuel=target, validate=False)
        except subprocess.TimeoutExpired:
            planned = None
        for candidate in ([planned] if planned else []) + [actions]:
            try:
                result = simulate_day(board, agents, roads, candidate, steps, capture=True)
            except InvalidPlan:
                continue
            diagnostic['replayed'] += 1
            plan = HybridPlan(candidate, result, observed_rendezvous(result, agents))
            result.frames.clear()
            key = decoder.key(plan)
            if key > best_key:
                best, best_key = plan, key
                diagnostic['accepted'] += 1
                diagnostic['refuels'] = fleet['refuels']
            break
    if best is not incumbent:
        diagnostic['types_gain'] = len(best.result.brands) - len(incumbent.result.brands)
        diagnostic['parts_gain'] = best.result.servings - incumbent.result.servings
    return best, diagnostic


def choose_handoff(board, agents, roads, steps, incumbent, proposals, decoder, *, day, history, next_limit,
                   keep, top_up, states, nodes, verify=0, rollout=0, repair=0, seed=0):
    """Pick today's plan by tomorrow's coverable brands. Returns (plan, diagnostic, applied).

    `applied` is False when tomorrow is outside the window or already safe from the incumbent's end state;
    the caller may then use its ordinary handoff. With `verify`, re-evaluate a bounded shortlist on each
    candidate's own forecast roads. The first shared-road pass is only a screening heuristic. `rollout`
    enables a small, replayed next-day search; a full-cover incumbent needs no replacement. With `repair`,
    a rollout that misses brands is given the same fleet cover step the real planner runs on that day
    (`repair` fleets tried), so a plan is not abandoned over brands tomorrow's planner would still reach.
    """
    from hexudon.tanker.tanker_timeline import TankerScheduler

    next_day = None if day is None else day + 1
    if next_day is None or next_day >= len(board.day_steps):
        return incumbent, {'status': 'no following day'}, False
    next_steps = board.day_steps[next_day]
    if next_steps > next_limit:
        return incumbent, {'status': 'following day outside cover window'}, False
    started = time.perf_counter()
    patrols, tankers = list(decoder.patrols), list(decoder.tankers)
    forecast = next_roads(board, [*history, incumbent.result.traffic]) if history is not None else roads
    router = CachedRouter(board, forecast)

    def state(plan):
        cars = plan.result.agents
        have = fuel_on_hand(board, cars, patrols, tankers)
        return tuple((cars[i].pos, have[i]) for i in patrols)

    def today(plan):
        return (len(decoder.brands | plan.result.brands), len(plan.result.brands))

    forecasts = {id(incumbent): (incumbent, forecast)}

    def candidate_roads(plan):
        if id(plan) not in forecasts:
            forecast_roads = (next_roads(board, [*history, plan.result.traffic])
                              if history is not None else roads)
            # Keep the object alive too: an unselected top-up can otherwise release its id for reuse.
            forecasts[id(plan)] = (plan, forecast_roads)
        return forecasts[id(plan)][1]

    def signature(plan):
        # Equal end positions and fuel can still leave different congestion for tomorrow.
        return (state(plan), tuple(sorted(candidate_roads(plan).items()))) if verify else state(plan)

    available = {spot.brand for spot in board.spots.values() if spot.stocks > 0} if rollout else set()
    futures = {}

    def check_future(plan):
        if id(plan) in futures:
            return futures[id(plan)][1]
        from hexudon.solvers.coordinated import plan_day as coordinated_day

        search = dict(coverage_seeds=5, alns_iterations=rollout, coverage_beam_width=48,
                      coverage_beam_branches=12, local_candidates=12, rescue_candidates=24,
                      exchange_candidates=12, exchange_rounds=1)
        future_roads = candidate_roads(plan)
        brands = decoder.brands | plan.result.brands
        try:
            future = coordinated_day(
                board, plan.result.agents, future_roads, next_steps, collected_brands=brands,
                seed=seed ^ 0xD1B54A32D192ED03, refuel_threshold=decoder.threshold,
                search=search, native_search=True)
            result = simulate_day(board, plan.result.agents, future_roads, future.actions, next_steps)
            actions = future.actions
            if repair and available - result.brands:
                cars = plan.result.agents
                future_decoder = type(decoder)(board, cars, future_roads, next_steps, brands, decoder.threshold)
                repaired, _ = refine(board, cars, future_roads, next_steps, HybridPlan(actions, result, []),
                                     future_decoder, states=states, nodes=nodes, solutions=repair, tries=repair,
                                     levels=2, next_steps=0, history=None)
                actions, result = repaired.actions, repaired.result
            future = HybridPlan(actions, result, [])
        except (subprocess.TimeoutExpired, InvalidPlan):
            checked = None
        else:
            window = (len(brands | result.brands), len(plan.result.brands) + len(result.brands),
                      plan.result.servings + result.servings)
            checked = (result, window, {'day': next_day, 'actions': future.actions})
        futures[id(plan)] = (plan, checked)
        return checked

    if rollout:
        checked = check_future(incumbent)
        if checked is not None and available <= incumbent.result.brands and available <= checked[0].brands:
            result, window, continuation = checked
            # No set enumeration or tanker top-ups are needed once both days are already covered.
            return incumbent, {
                'status': 'replayed full-cover incumbent', 'rollout_calls': 1, 'changed': False,
                'evaluations': [{'current_parts': incumbent.result.servings,
                                 'next_parts': result.servings, 'next_types': len(result.brands),
                                 'window': list(window)}], 'continuation': continuation,
                'seconds': round(time.perf_counter() - started, 2)}, True

    marks = {'first_rollout': round(time.perf_counter() - started, 2)}
    floor = today(incumbent)
    pool = [plan for plan in proposals if hasattr(plan, 'result') and plan is not incumbent
            and today(plan) >= floor]
    pool.sort(key=lambda plan: (today(plan), plan.result.servings), reverse=True)
    candidates, seen = [incumbent], {signature(incumbent)}
    # The same routes with the tanker re-planned to leave the patrols as much fuel as it can.
    if top_up and len(tankers) == 1:
        recent = history[-1] if history else Counter()
        penalties = {p: 1 + int(recent.get(p, 0) >= board.busy_threshold - 2)
                     + int(recent.get(p, 0) >= board.jammed_threshold - 2) for p in roads}
        scheduler = TankerScheduler(board, roads, steps, penalties)
        for plan in [incumbent, *pool[:top_up - 1]]:
            try:
                actions = scheduler.plan(agents, plan.actions, target_fuel=board.fuel_limit, validate=False)
                if actions is None or actions == plan.actions:
                    continue
                result = simulate_day(board, agents, roads, actions, steps, capture=True)
            except (subprocess.TimeoutExpired, InvalidPlan):
                continue
            fuller = HybridPlan(actions, result, observed_rendezvous(result, agents))
            result.frames.clear()
            if today(fuller) >= floor and signature(fuller) not in seen:
                seen.add(signature(fuller))
                candidates.append(fuller)
    for plan in pool:
        if len(candidates) >= keep:
            break
        if signature(plan) not in seen:
            seen.add(signature(plan))
            candidates.append(plan)
    # A generous cap lets the first greedy dive finish, so even poor states get a graded value; the node
    # limit then bounds how far branch and bound improves it.
    limit = 12
    marks['candidates'] = round(time.perf_counter() - started, 2)
    values = evaluate(board, router, next_steps, [list(state(plan)) for plan in candidates], states=states,
                      nodes=min(nodes, 1500), max_drop=limit)
    marks['screen'] = round(time.perf_counter() - started, 2)
    diagnostic = {'candidates': len(candidates), 'pool': len(pool), 'marks': marks,
                  'cells': len({cell for plan in candidates for cell, _ in state(plan)}),
                  'rollout_calls': len(futures),
                  'seconds': round(time.perf_counter() - started, 2)}
    if values is None or len(values) != len(candidates):
        return incumbent, {**diagnostic, 'status': 'cover evaluation unavailable'}, False
    def rank(item):
        plan, (plain, helped, _) = item
        return (today(plan), -helped, -plain, plan.result.servings,
                sum(fuel for _, fuel in state(plan)))

    if verify:
        order = sorted(range(1, len(candidates)),
                       key=lambda i: rank((candidates[i], values[i])), reverse=True)
        selected = [0, *order[:max(0, verify - 1)]]
        groups, checked = {}, {}
        base_roads = tuple(sorted(forecast.items()))
        for i in selected:
            key = tuple(sorted(candidate_roads(candidates[i]).items()))
            # The rollout replays each shortlisted plan on its own forecast, which decides the handoff:
            # re-scoring the shortlist here would only repeat that at a higher cost.
            if key == base_roads or rollout:
                checked[i] = values[i]
            else:
                groups.setdefault(key, []).append(i)
        for road_key, indices in groups.items():
            own_values = evaluate(
                board, CachedRouter(board, dict(road_key)), next_steps,
                [list(state(candidates[i])) for i in indices], states=states,
                nodes=min(nodes, 1500), max_drop=limit)
            if own_values is not None and len(own_values) == len(indices):
                checked.update(zip(indices, own_values))
        # Only compared states use their own traffic. An unavailable forecast never becomes a win.
        candidates, values = ([candidates[i] for i in selected if i in checked],
                              [checked[i] for i in selected if i in checked])
        diagnostic.update(verified=len(candidates), road_models=1 + len(groups))
        marks['verify'] = round(time.perf_counter() - started, 2)
    diagnostic.update(status='checked', incumbent=list(values[0]),
                      seconds=round(time.perf_counter() - started, 2))
    if rollout:
        evaluations, chosen, best_window, continuation = [], incumbent, None, None
        for plan in candidates:
            checked = check_future(plan)
            if checked is None:
                continue
            result, window, future_continuation = checked
            evaluations.append({'current_parts': plan.result.servings, 'next_parts': result.servings,
                                'next_types': len(result.brands), 'window': list(window)})
            if best_window is None or window > best_window:
                chosen, best_window = plan, window
                continuation = future_continuation
        if best_window is not None:
            diagnostic.update(status='replayed next-day shortlist', rollout_calls=len(futures),
                              evaluations=evaluations, changed=chosen is not incumbent,
                              parts=[incumbent.result.servings, chosen.result.servings],
                              continuation=continuation, seconds=round(time.perf_counter() - started, 2))
            return chosen, diagnostic, True
    if values[0][0] == 0:
        return incumbent, {**diagnostic, 'status': 'tomorrow coverable without refuel'}, False

    chosen, value = max(zip(candidates, values), key=rank)
    diagnostic.update(chosen=list(value), parts=[incumbent.result.servings, chosen.result.servings],
                      changed=chosen is not incumbent,
                      spread=sorted(Counter((plain, helped) for plain, helped, _ in values).items())[:6])
    return chosen, diagnostic, not verify or chosen is not incumbent
