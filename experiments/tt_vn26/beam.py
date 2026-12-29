"""Bounded search over replay-valid patrol tails for the offline TT experiment."""

from __future__ import annotations

from functools import lru_cache
from heapq import heappop, heappush
from itertools import zip_longest
from time import monotonic


ROW_EVEN = ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (0, -1))
ROW_ODD = ((-1, -1), (-1, 0), (0, 1), (1, 0), (1, -1), (0, -1))
ROAD_TICKS = (1, 2, 4)
WIDTH = 4
MAX_SECONDS = 0.27
MAX_SERVINGS_LOSS = 2


def search(game, day, positions, fuels, kinds, statuses, history, prev1, oprev, onow, cands,
           replay, deadline):
    """Return today's best original plus at most one candidate for the TT judge.

    Expansions replace one patrol's final commands. The authoritative replay
    handles fuel, tanker meetings, stocks, and command timing. A second and
    third beam layer can combine changes to different patrols.
    """
    started = monotonic()
    stop = min(deadline, started + MAX_SECONDS)
    diagnostics = {"beam_replays": 0, "beam_valid": 0, "beam_kept": 0, "beam_depth": 0}

    def finish(finalists):
        diagnostics["beam_ms"] = round(1000 * (monotonic() - started), 1)
        return finalists, diagnostics

    def today(candidate):
        return len(history | candidate["b0"]), len(candidate["b0"]), candidate["s0"]

    ordered = sorted(cands, key=lambda name: (today(cands[name]), name == "alns"), reverse=True)
    originals = {name: cands[name] for name in ordered[:2]}
    patrols = [i for i, kind in enumerate(kinds) if kind == 0]
    if not originals or not patrols or day + 1 >= game.days or monotonic() >= stop:
        return finish(originals)

    best_name = ordered[0]
    best_today = today(cands[best_name])
    steps = game.day_steps[day]
    horizon = min(game.day_steps[day + 1], 16)
    shops = {spot["pos"]: spot["brand"] for spot in game.spots if spot["stocks"] > 0}
    prior = dict(oprev)
    for cell, load in prev1.items():
        prior[cell] = prior.get(cell, 0) + load

    @lru_cache(maxsize=None)
    def edges(cell):
        row, col = divmod(cell, game.width)
        offsets = ROW_ODD if row % 2 else ROW_EVEN
        result = []
        for direction, (dr, dc) in enumerate(offsets):
            r, c = row + dr, col + dc
            if 0 <= r < game.height and 0 <= c < game.width:
                target = game.neighbor(cell, direction)
                if game.cells[target] != 3:
                    result.append((direction, target))
        return tuple(result)

    def move_ticks(cell, traffic):
        terrain = game.cells[cell]
        if terrain == 1:
            return ROAD_TICKS[traffic.get(cell, 0)]
        return 3 if terrain == 2 else 2

    @lru_cache(maxsize=2048)
    def opportunities(start, fuel, traffic_key):
        """Shortest early visits feasible on starting fuel, with a small node cap."""
        traffic = dict(traffic_key)
        queue = [(0, -fuel, start)]
        best_fuel = {}
        brands = {}
        while queue and len(best_fuel) < 52:
            ticks, neg_fuel, cell = heappop(queue)
            if -neg_fuel <= best_fuel.get(cell, -1):
                continue
            best_fuel[cell] = -neg_fuel
            if cell in shops:
                brands.setdefault(shops[cell], ticks)
            cost = 1 if game.cells[cell] == 0 else 2
            arrival = ticks + move_ticks(cell, traffic)
            if -neg_fuel >= cost and arrival <= horizon:
                for _, target in edges(cell):
                    if -neg_fuel - cost > best_fuel.get(target, -1):
                        heappush(queue, (arrival, neg_fuel + cost, target))
        return brands

    def rank(candidate):
        load = dict(onow)
        for cell, amount in game.server_stays(positions, candidate["acts"], statuses, steps).items():
            load[cell] = load.get(cell, 0) + amount
        tomorrow = game.statuses_from_stays(load, prior)
        traffic_key = tuple((cell, status) for cell, status in tomorrow.items() if status)
        arrivals = {}
        speed = 0
        out = candidate["out"]
        for i in patrols:
            local = opportunities(out["positions"][i], out["fuels"][i], traffic_key)
            if local:
                speed += horizon + 1 - min(local.values())
            for brand, ticks in local.items():
                arrivals[brand] = min(arrivals.get(brand, horizon), ticks)
        seen = history | candidate["b0"]
        new_access = sum(horizon + 1 - ticks for brand, ticks in arrivals.items() if brand not in seen)
        all_access = sum(horizon + 1 - ticks for ticks in arrivals.values())
        primary = today(candidate)
        return (
            *primary[:2], primary > best_today, new_access, all_access, primary[2], speed,
            sum(out["fuels"][i] for i in patrols),
        )

    def tails(actions, i, tanker_cells):
        route = actions[i]
        cell, elapsed = positions[i], 0
        cuts = []
        for index, action in enumerate(route):
            duration = -action if action < 0 else move_ticks(cell, statuses)
            if steps - elapsed <= 13:
                cuts.append((elapsed, cell, route[:index]))
            if action < 0 and elapsed < steps - 13 < elapsed + duration:
                old_wait = steps - 13 - elapsed
                cuts.append((elapsed + old_wait, cell, [*route[:index], -old_wait]))
            if action >= 0:
                cell = game.neighbor(cell, action)
            elapsed += duration
        if not cuts:
            return []
        cuts = cuts[-6:]
        variants = {}
        for elapsed, cell, prefix in reversed(cuts):
            room = steps - elapsed
            frontier = [(cell, (), room)]
            for _ in range(3):
                next_frontier = []
                for target, moves, left in frontier:
                    edited = tuple(prefix) + moves + ((-left,) if left else ())
                    if list(edited) != route:
                        value = (target in tanker_cells, target in shops, game.cells[target] != 1,
                                 -len(moves), elapsed)
                        old = variants.get(target)
                        if old is None or value > old[0]:
                            variants[target] = value, edited
                    if len(moves) < 2 and left >= move_ticks(target, statuses):
                        after = left - move_ticks(target, statuses)
                        next_frontier.extend((nxt, (*moves, direction), after)
                                             for direction, nxt in edges(target) if nxt != cell)
                frontier = next_frontier
        return [list(edited) for _, edited in sorted(variants.values(), reverse=True)[:5]]

    original_ranks = {name: rank(candidate) for name, candidate in originals.items()}
    frontier = [(original_ranks[name], name, frozenset(), candidate)
                for name, candidate in originals.items()]
    visited = {tuple(map(tuple, candidate["acts"])) for candidate in originals.values()}
    winner = None
    alternative_rank = original_ranks.get(ordered[1]) if len(ordered) > 1 else None
    duration = stop - started
    for time_share, replay_limit in ((0.55, 36), (0.83, 28), (1.0, 18)):
        layer_stop = started + time_share * duration
        if monotonic() >= layer_stop:
            continue
        layer = []
        jobs = []
        for _, source, changed, parent in frontier:
            tanker_cells = {p for p, kind in zip(parent["out"]["positions"], kinds) if kind == 1}
            jobs.extend((source, changed | {i}, parent["acts"], i, tails(parent["acts"], i, tanker_cells))
                        for i in patrols if i not in changed)
            if monotonic() >= layer_stop:
                break
        tried = 0
        for variants in zip_longest(*(job[4] for job in jobs)):
            for (source, changed, acts, i, _), variant in zip(jobs, variants):
                if monotonic() >= layer_stop or tried >= replay_limit:
                    break
                if variant is None:
                    continue
                edited = list(acts)
                edited[i] = variant
                key = tuple(map(tuple, edited))
                if key in visited:
                    continue
                visited.add(key)
                tried += 1
                diagnostics["beam_replays"] += 1
                out = replay(edited)
                if out is None:
                    continue
                candidate = {"acts": edited, "out": out, "b0": set(out["brands"]), "s0": out["servings"]}
                primary = today(candidate)
                if primary[0] < best_today[0] or primary[1] < best_today[1]:
                    continue
                if primary[:2] == best_today[:2] and primary[2] < best_today[2] - MAX_SERVINGS_LOSS:
                    continue
                diagnostics["beam_valid"] += 1
                value = rank(candidate)
                layer.append((value, source, changed, candidate))
                better_today = primary > best_today
                if ((better_today or (value > original_ranks[source]
                                      and (alternative_rank is None or value >= alternative_rank)))
                        and (winner is None or value > winner[0])):
                    winner = value, source, candidate
            if monotonic() >= layer_stop or tried >= replay_limit:
                break
        if not layer:
            break
        layer.sort(key=lambda node: node[0], reverse=True)
        frontier = layer[:WIDTH]
        diagnostics["beam_depth"] = max(len(node[2]) for node in frontier)

    if winner is not None:
        _, source, candidate = winner
        diagnostics["beam_kept"] = 1
        return finish({best_name: cands[best_name], f"beam_{source}": candidate})
    return finish(originals)
