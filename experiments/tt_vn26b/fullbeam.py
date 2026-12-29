"""Replay-valid today tails ranked by a resource-aware full next-day rollout."""

from functools import lru_cache
from heapq import heappop, heappush
from itertools import zip_longest
from time import monotonic


ROW_EVEN = ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (0, -1))
ROW_ODD = ((-1, -1), (-1, 0), (0, 1), (1, 0), (1, -1), (0, -1))
ROAD_TICKS = (1, 2, 4)
MAX_SECONDS = 0.70
MAX_TAIL = 28
WIDTH = 4


def _graph(game):
    edges = [[] for _ in game.cells]
    reverse = [[] for _ in game.cells]
    for cell, terrain in enumerate(game.cells):
        if terrain == 3:
            continue
        row, col = divmod(cell, game.width)
        offsets = ROW_ODD if row % 2 else ROW_EVEN
        for direction, (dr, dc) in enumerate(offsets):
            if 0 <= row + dr < game.height and 0 <= col + dc < game.width:
                target = game.neighbor(cell, direction)
                if game.cells[target] != 3:
                    edges[cell].append((direction, target))
                    reverse[target].append(cell)
    return edges, reverse


def _ticks(cells, traffic):
    return [ROAD_TICKS[traffic.get(cell, 0)] if terrain == 1 else 3 if terrain == 2 else 2
            for cell, terrain in enumerate(cells)]


def _paths(target, reverse, ticks, fuel_cost, road_bits, horizon):
    """Paths to a destination, with the duration and fuel charged on departure."""
    distance = [horizon + 1] * len(ticks)
    fuel_used = [0] * len(ticks)
    next_cell = [-1] * len(ticks)
    path_roads = [0] * len(ticks)
    distance[target] = 0
    queue = [(0, 0, target)]
    while queue:
        at, fuel, cell = heappop(queue)
        if at != distance[cell] or fuel != fuel_used[cell]:
            continue
        for prev in reverse[cell]:
            arrival = at + ticks[prev]
            spent = fuel + fuel_cost[prev]
            if arrival > horizon or (arrival, spent) >= (distance[prev], fuel_used[prev]):
                continue
            distance[prev], fuel_used[prev] = arrival, spent
            next_cell[prev] = cell
            path_roads[prev] = path_roads[cell] | road_bits[prev]
            heappush(queue, (arrival, spent, prev))
    return distance, fuel_used, next_cell, path_roads


def _rollout(starts, fuels, patrols, tankers, shops, shop_at, paths, changes, changed, capacity,
             horizon, horizon_limit, seen, prefer_rare):
    """Build paths against shared brand and stock budgets with waiting tankers."""
    stock = [shop[2] for shop in shops]
    visits = [0] * len(starts)
    brands = servings = time_saved = 0
    depot_cells = frozenset(starts[i] for i in tankers)
    depots = tuple((cell, paths(cell)) for cell in sorted(depot_cells))
    shop_rows = [(cell, brand, paths(cell)) for cell, brand, _ in shops]

    def leg(row, start):
        duration = row[0][start]
        if duration > horizon_limit:
            return duration, 0
        affected = row[3][start] & changed
        while affected:
            first = affected & -affected
            duration += changes[first]
            affected ^= first
        return duration, row[1][start]

    def collect(agent, cell):
        nonlocal brands, servings
        index = shop_at.get(cell)
        if index is None or visits[agent] & (1 << index):
            return
        visits[agent] |= 1 << index
        if stock[index]:
            stock[index] -= 1
            brands |= shops[index][1]
            servings += 1

    queue = []
    for agent in patrols:
        cell = starts[agent]
        collect(agent, cell)
        order = -agent if prefer_rare else agent
        fuel = capacity if cell in depot_cells else fuels[agent]
        heappush(queue, (0, order, agent, cell, fuel))

    # Every transition targets an unvisited stocked shop. Intermediate shops
    # are also collected and use the same budget as explicit targets.
    while queue:
        elapsed, order, agent, cell, fuel = heappop(queue)
        remaining = horizon - elapsed
        best = None
        connections = []
        if fuel < capacity and remaining:
            for depot, row in depots:
                duration, cost = leg(row, cell)
                if 0 < duration < remaining and cost <= fuel:
                    connections.append((depot, row, duration))
        for index, (target, brand, row) in enumerate(shop_rows):
            if not stock[index] or visits[agent] & (1 << index):
                continue
            duration, cost = leg(row, cell)
            via = None
            left = fuel - cost if duration <= remaining else -1
            if target in depot_cells and left >= 0:
                left = capacity
            for depot, depot_row, duration_to in connections:
                duration_from, cost_from = leg(row, depot)
                combined = duration_to + duration_from
                refilled = capacity - cost_from
                if combined <= remaining and refilled >= 0 and (
                        left < 0 or (left < min(8, capacity // 4)
                                     and combined <= duration + 8 and refilled >= left + 10)):
                    duration, left, via = combined, refilled, depot_row
            if left < 0 or duration > remaining:
                continue
            new_match = not (brands | seen) & brand
            new_day = not brands & brand
            # Scarcer brands get time to be reached before local duplicates.
            rarity = stock[index] if prefer_rare and new_day else 0
            value = (new_match, new_day, -(duration + rarity), left, -index)
            if best is None or value > best[0]:
                best = (value, target, row, duration, left, via)
        if best is None:
            time_saved += remaining
            continue
        _, target, row, duration, left, via = best
        if via is not None:
            while via[2][cell] >= 0:
                cell = via[2][cell]
                collect(agent, cell)
        while cell != target:
            cell = row[2][cell]
            collect(agent, cell)
        heappush(queue, (elapsed + duration, order, agent, cell, left))
    return brands, servings, time_saved


def _tails(game, start, route, steps, ticks, fuel_cost, edges, score, shop_bits, deadline):
    """Diverse endpoint changes within eight moves and the last 28 ticks."""
    cell, elapsed = start, 0
    window = max(0, steps - MAX_TAIL)
    cuts = {}
    covered = shop_bits.get(start, 0)
    for index, command in enumerate(route):
        duration = -command if command < 0 else ticks[cell]
        if elapsed >= window:
            cuts[elapsed] = (cell, tuple(route[:index]), covered)
        if command < 0:
            for time_left in (MAX_TAIL, 20, 12, 6):
                cut = steps - time_left
                if elapsed < cut < elapsed + duration:
                    cuts[cut] = (cell, (*route[:index], elapsed - cut), covered)
        else:
            cell = game.neighbor(cell, command)
            covered |= shop_bits.get(cell, 0)
        elapsed += duration

    # Retain distinct depths even when the end of the original route is busy.
    cut_times = sorted(cuts)
    if len(cut_times) > 8:
        cut_times = [cut_times[i * (len(cut_times) - 1) // 7] for i in range(8)]
    variants = {}
    original = tuple(route)
    for at in reversed(cut_times):
        if monotonic() >= deadline:
            break
        start, prefix, covered = cuts[at]
        room = steps - at
        queue = [(0, 0, start, (), covered)]
        found = {start: (0, 0)}
        visited = 0
        while queue and visited < 72:
            used, spent, target, moves, collected = heappop(queue)
            if found[target] != (used, spent):
                continue
            visited += 1
            wait = room - used
            if wait and not moves and prefix and prefix[-1] < 0:
                edited = (*prefix[:-1], prefix[-1] - wait)
            else:
                edited = (*prefix, *moves, *((-wait,) if wait else ()))
            if edited != original:
                preference = score(target, spent, collected)
                rank = (*preference, at, -used)
                previous = variants.get(target)
                if previous is None or rank > previous[0]:
                    variants[target] = (rank, edited, room)
            departure = used + ticks[target]
            if departure > room or len(moves) == 8:
                continue
            cost = spent + fuel_cost[target]
            for degree, nxt in edges[target]:
                if (departure, cost) < found.get(nxt, (room + 1, 0)):
                    found[nxt] = (departure, cost)
                    heappush(queue, (departure, cost, nxt, (*moves, degree),
                                     collected | shop_bits.get(nxt, 0)))

    ranked = sorted(variants.values(), reverse=True)
    deep = next((variant for variant in ranked if variant[2] > 13), None)
    front = ranked[:9]
    if deep is not None and deep not in front:
        front[-1] = deep
    return [(list(actions), room) for _, actions, room in front]


def search(game, day, positions, fuels, kinds, statuses, history, prev1, oprev, onow, cands,
           replay, deadline):
    """Return the supplied originals, plus at most one replay-valid alternative."""
    started = monotonic()
    stop = min(deadline, started + MAX_SECONDS)
    finalists = dict(cands)
    horizon = game.day_steps[day + 1] if day + 1 < game.days else 0
    diagnostics = dict(beam_horizon=horizon, beam_variants=0, beam_replays=0, beam_valid=0,
                       beam_rollouts=0, beam_depth=0, beam_edits=0, beam_kept=0,
                       beam_cut_max=0, beam_winner_cut=0, beam_traffic_variants=0,
                       beam_originals={}, beam_coverage_rejected=0)

    def finish():
        diagnostics["beam_ms"] = round((monotonic() - started) * 1000, 1)
        return finalists, diagnostics

    patrols = tuple(i for i, kind in enumerate(kinds) if kind == 0)
    tankers = tuple(i for i, kind in enumerate(kinds) if kind == 1)
    if not cands or not horizon or not patrols or monotonic() >= stop:
        return finish()

    steps = game.day_steps[day]
    brands = {brand: 1 << index for index, brand in enumerate(sorted(
        history | {shop["brand"] for shop in game.spots}))}
    shops = [(shop["pos"], brands[shop["brand"]], shop["stocks"])
             for shop in game.spots if shop["stocks"] > 0]
    if not shops:
        return finish()
    shop_at = {cell: index for index, (cell, _, _) in enumerate(shops)}
    shop_bits = {cell: brand for cell, brand, _ in shops}
    all_brands = 0
    for brand in shop_bits.values():
        all_brands |= brand
    history_mask = sum(brands[brand] for brand in history)

    def today(candidate):
        return len(history | candidate["b0"]), len(candidate["b0"]), candidate["s0"]

    guard = tuple(max(today(candidate)[index] for candidate in cands.values()) for index in (0, 1))
    diagnostics["beam_today_guard"] = guard
    lead = max(cands.values(), key=today)
    prior = {cell: prev1.get(cell, 0) + oprev.get(cell, 0) for cell in prev1.keys() | oprev.keys()}

    @lru_cache(maxsize=1024)
    def stays(agent, actions):
        return game.server_stays([positions[agent]], [actions], statuses, steps)

    def traffic(actions):
        current = dict(onow)
        for agent, route in enumerate(actions):
            for cell, amount in stays(agent, tuple(route)).items():
                current[cell] = current.get(cell, 0) + amount
        return game.statuses_from_stays(current, prior)

    reference = traffic(lead["acts"])
    edges, reverse = _graph(game)
    ticks = _ticks(game.cells, statuses)
    ref_ticks = _ticks(game.cells, reference)
    fuel_cost = [1 if terrain == 0 else 2 for terrain in game.cells]
    road_bits = [0] * len(game.cells)
    for cell in game.roads:
        road_bits[cell] = 1 << cell
    horizon_limit = horizon + 12

    @lru_cache(maxsize=128)
    def paths(target):
        return _paths(target, reverse, ref_ticks, fuel_cost, road_bits, horizon_limit)

    for cell, _, _ in shops:
        if monotonic() >= stop:
            return finish()
        paths(cell)

    seen_roads = set()
    ranked_states = {}

    def rank(candidate):
        state = candidate["out"]
        road = traffic(candidate["acts"])
        delta = {road_bits[cell]: ROAD_TICKS[road[cell]] - ref_ticks[cell]
                 for cell in game.roads if road[cell] != reference[cell]}
        key = tuple(delta.items())
        seen_roads.add(key)
        diagnostics["beam_traffic_variants"] = len(seen_roads)
        seen = history_mask | sum(brands[brand] for brand in candidate["b0"])
        cache_key = (tuple(state["positions"]), tuple(state["fuels"]), key, seen)
        if cache_key not in ranked_states:
            projections = []
            for prefer_rare in (False, True):
                reached, served, spare = _rollout(
                    state["positions"], state["fuels"], patrols, tankers, shops, shop_at, paths,
                    delta, sum(delta), game.fuel_limit, horizon, horizon_limit, seen, prefer_rare)
                projections.append(((seen | reached).bit_count(), reached.bit_count(), served, spare, reached))
                diagnostics["beam_rollouts"] += 1
            ranked_states[cache_key] = max(projections)
        tc1, coverage, servings, spare, reached = ranked_states[cache_key]
        return (tc1, len(candidate["b0"]) + coverage, candidate["s0"] + servings, spare), reached

    frontier = []
    missed = {}
    for name, candidate in cands.items():
        if monotonic() >= stop:
            return finish()
        value, reached = rank(candidate)
        missed[name] = all_brands & ~reached
        diagnostics["beam_originals"][name] = value
        frontier.append((value, name, frozenset(), candidate, 0))
    variants_by_agent = {}

    @lru_cache(maxsize=None)
    def route_brands(start, route):
        covered = shop_bits.get(start, 0)
        for command in route:
            if command >= 0:
                start = game.neighbor(start, command)
                covered |= shop_bits.get(start, 0)
        return covered

    def variants(name, agent, deadline):
        key = name, agent
        if key in variants_by_agent:
            return variants_by_agent[key]
        original = cands[name]
        starts = original["out"]["positions"]
        dawn_fuel = original["out"]["fuels"]
        is_patrol = kinds[agent] == 0
        if is_patrol:
            depots = {starts[i] for i in tankers}
            other_brands = 0
            for i in patrols:
                if i != agent:
                    other_brands |= route_brands(positions[i], tuple(original["acts"][i]))
            other_arrival = {cell: min((paths(cell)[0][starts[i]] for i in patrols if i != agent),
                                       default=horizon + 1) for cell, _, _ in shops}

            @lru_cache(maxsize=None)
            def target_score(target):
                advantage = {}
                local = horizon + 1
                for cell, brand, _ in shops:
                    arrival = paths(cell)[0][target]
                    local = min(local, arrival)
                    gain = min(20, max(0, other_arrival[cell] - arrival))
                    if arrival <= horizon:
                        if missed[name] & brand:
                            gain *= 2
                        advantage[brand] = max(advantage.get(brand, 0), gain)
                return sum(sorted(advantage.values(), reverse=True)[:6]), local

            def score(target, spent, collected):
                reach, local = target_score(target)
                team = collected | other_brands
                deficit = max(0, guard[0] - (history_mask | team).bit_count())
                deficit += max(0, guard[1] - team.bit_count())
                return (-deficit, reach - local - 2 * spent + 9 * (target in depots),
                        target in shop_at, game.cells[target] != 1)
        else:
            needs_fuel = [(starts[i], dawn_fuel[i], paths(starts[i]))
                          for i in patrols if dawn_fuel[i] < game.fuel_limit]

            def score(target, spent, collected):
                # The graph is undirected. Reversing a path changes the
                # departure costs by the difference between its endpoints.
                access = sum(max(0, 14 - row[0][target] - ref_ticks[start] + ref_ticks[target])
                             for start, fuel, row in needs_fuel
                             if row[0][target] <= horizon_limit
                             and row[1][target] + fuel_cost[start] - fuel_cost[target] <= fuel)
                return (access, game.cells[target] != 1, -spent)

        results = _tails(game, positions[agent], original["acts"][agent], steps, ticks,
                         fuel_cost if is_patrol else [0] * len(ticks), edges, score,
                         shop_bits if is_patrol else {}, deadline)
        variants_by_agent[key] = results
        diagnostics["beam_variants"] += len(results)
        return results

    visited = {tuple(map(tuple, candidate["acts"])) for candidate in cands.values()}
    winner = None
    duration = stop - started
    for depth, share, replay_limit in ((1, 0.48, 84), (2, 0.75, 54), (3, 0.90, 36), (4, 1.0, 24)):
        layer_stop = started + share * duration
        if monotonic() >= layer_stop:
            break
        jobs = []
        for _, name, edited_agents, parent, max_cut in frontier:
            for agent in (*patrols, *tankers):
                if monotonic() >= layer_stop:
                    break
                if agent not in edited_agents:
                    jobs.append((name, edited_agents | {agent}, parent, agent, max_cut,
                                 variants(name, agent, layer_stop)))
        layer = []
        tried = 0
        for batch in zip_longest(*(job[-1] for job in jobs)):
            for (name, agents, parent, agent, old_cut, _), variant in zip(jobs, batch):
                if tried >= replay_limit or monotonic() >= layer_stop:
                    break
                if variant is None:
                    continue
                route, cut = variant
                edited = list(parent["acts"])
                edited[agent] = route
                key = tuple(map(tuple, edited))
                if key in visited:
                    continue
                visited.add(key)
                tried += 1
                diagnostics["beam_replays"] += 1
                diagnostics["beam_cut_max"] = max(diagnostics["beam_cut_max"], cut)
                out = replay(edited)
                if out is None:
                    continue
                candidate = dict(acts=edited, out=out, b0=set(out["brands"]), s0=out["servings"])
                current = today(candidate)
                if current[0] < guard[0] or current[1] < guard[1]:
                    diagnostics["beam_coverage_rejected"] += 1
                    continue
                diagnostics["beam_valid"] += 1
                value, _ = rank(candidate)
                node = (value, name, agents, candidate, max(old_cut, cut))
                layer.append(node)
                if value > diagnostics["beam_originals"][name] and (winner is None or value > winner[0]):
                    winner = node
            if tried >= replay_limit or monotonic() >= layer_stop:
                break
        if not layer:
            break
        diagnostics["beam_depth"] = depth
        layer.sort(key=lambda node: node[0], reverse=True)
        # Do not spend all beam slots on different cuts for the same fleet edit.
        distinct = {}
        for node in layer:
            distinct.setdefault((node[1], node[2]), node)
        frontier = list(distinct.values())[:WIDTH]
        if len(frontier) < WIDTH:
            frontier.extend(node for node in layer if node not in frontier)
            frontier = frontier[:WIDTH]

    if winner is not None:
        value, source, agents, candidate, cut = winner
        finalists[f"beam_{source}"] = candidate
        diagnostics.update(beam_kept=1, beam_edits=len(agents), beam_winner_cut=cut,
                           beam_score=value, beam_changed_agents=sorted(agents))
        diagnostics["beam_source"] = source
        diagnostics["beam_baseline"] = max(diagnostics["beam_originals"].values())
        diagnostics["beam_next_brands"] = value[1] - len(candidate["b0"])
    return finish()
