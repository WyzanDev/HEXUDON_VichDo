"""Certify missed brand coverage using only recorded time, starts, roles and roads.

Static terrain and shops come from the same map JSON used by bench.py. The
relaxation removes fuel, refueling, competition for stock and end-position
requirements. A shop under a patrol at dawn is credited for free. A failed
cover therefore lowers this dawn's map ceiling, under its recorded roles.
"""
from __future__ import annotations

import argparse
from functools import lru_cache
from heapq import heappop, heappush
import json
from pathlib import Path
import time

from bench import GameConfig, HOST, MAPS, require
from core.hex_grid import neighbors
from core.simulator import _move_costs


class LimitReached(Exception):
    pass


def distances(cfg, dawn, stops, steps):
    """Bounded Dijkstra, with the official departure-cell movement duration."""
    roads = {cell: 0 for cell, terrain in enumerate(cfg.cells) if terrain == 1}
    for traffic in dawn['traffics']:
        cell, status = traffic['pos'], traffic['status']
        require(cell in roads and status in (0, 1, 2), ('invalid traffic', traffic))
        roads[cell] = status
    edges = {
        cell: (_move_costs(cfg, roads, cell, dawn['day'])[0],
               [next_cell for _, next_cell in neighbors(cell, cfg.width, cfg.height)
                if cfg.cells[next_cell] != 3])
        for cell, terrain in enumerate(cfg.cells) if terrain != 3
    }
    distances_by_start = {}
    for start in sorted(set(stops)):
        require(start in edges, ('invalid start or shop', start))
        best = {start: 0}
        queue = [(0, start)]
        while queue:
            at, cell = heappop(queue)
            if at != best[cell]:
                continue
            cost, adjacent = edges[cell]
            arrival = at + cost
            if arrival > steps:
                continue
            for next_cell in adjacent:
                if arrival < best.get(next_cell, steps + 1):
                    best[next_cell] = arrival
                    heappush(queue, (arrival, next_cell))
        distances_by_start[start] = {end: best.get(end, steps + 1) for end in stops}
    return distances_by_start


def indices(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask ^= bit


def family(start, shops, dist, steps, deadline, state_limit):
    """Find all achievable masks via earliest arrival at (mask, final shop)."""
    options = [(1 << i, shop) for i, group in enumerate(shops) for shop in group]
    successors = {cell: sorted((dist[cell][shop], bit, shop) for bit, shop in options)
                  for cell in (*(shop for _, shop in options), start)}
    previous = {(0, start): 0}
    masks = set()
    states = 1
    while previous:
        next_layer = {}
        for processed, ((mask, last), at) in enumerate(previous.items()):
            if processed % 1_024 == 0 and time.process_time() >= deadline:
                raise LimitReached(f'CPU limit at start {start}')
            masks.add(mask)
            for duration, bit, shop in successors[last]:
                arrival = at + duration
                if arrival > steps:
                    break
                if mask & bit:
                    continue
                key = (mask | bit, shop)
                old = next_layer.get(key)
                if old is None:
                    states += 1
                    if states > state_limit:
                        raise LimitReached(f'route-state limit at start {start}')
                    next_layer[key] = arrival
                elif arrival < old:
                    next_layer[key] = arrival
        previous = next_layer
    all_shops = (1 << len(shops)) - 1
    # Feasible masks are downward closed by shortest-path shortcutting.
    maximal = sorted((mask for mask in masks
                      if all(mask | (1 << i) not in masks for i in indices(all_shops ^ mask))),
                     key=lambda mask: (-mask.bit_count(), mask))
    if time.process_time() >= deadline:
        raise LimitReached(f'CPU limit indexing start {start}')
    containing = [[] for _ in shops]
    packed = [bytearray((len(maximal) + 7) // 8) for _ in shops]
    for i, mask in enumerate(maximal):
        for shop in indices(mask):
            containing[shop].append(mask)
            packed[shop][i // 8] |= 1 << (i % 8)
    return maximal, containing, [int.from_bytes(col, 'little') for col in packed], states


def cover(starts, shops, dist, steps, cpu_seconds, state_limit, max_skips=0):
    """Find a maximum relaxed cover, or None if even max_skips is insufficient."""
    deadline = time.process_time() + cpu_seconds
    target = (1 << len(shops)) - 1
    if sum(all(dist[start][shop] > steps for start in starts for shop in group)
           for group in shops) > max_skips:
        return None, {}
    families = {start: family(start, shops, dist, steps, deadline, state_limit)
                for start in sorted(set(starts))}
    stats = {start: {'states': record[3], 'maximal_masks': len(record[0]),
                     'max_shops': record[0][0].bit_count()}
             for start, record in families.items()}
    max_shops = {start: info['max_shops'] for start, info in stats.items()}
    calls = 0

    @lru_cache(maxsize=50_000)
    def covers(remaining, left, skips):
        nonlocal calls
        if remaining.bit_count() <= skips:
            return ()
        if remaining.bit_count() > skips + sum(max_shops[s] for s in left):
            return None
        if len(left) == 1:
            start, = left
            maximal, _, columns, _ = families[start]
            if skips:
                for mask in maximal:
                    if (remaining & ~mask).bit_count() <= skips:
                        return ((start, mask),)
                return None
            match = (1 << len(maximal)) - 1
            for i in indices(remaining):
                match &= columns[i]
                if not match:
                    return None
            return ((start, maximal[(match & -match).bit_length() - 1]),)
        kinds = sorted(set(left))
        pivot = min(indices(remaining),
                    key=lambda i: sum(len(families[s][1][i]) for s in kinds))
        for start in kinds:
            index = left.index(start)
            rest = left[:index] + left[index + 1:]
            capacity = sum(max_shops[s] for s in rest)
            seen = set()
            for mask in families[start][1][pivot]:
                calls += 1
                if calls % 256 == 0 and time.process_time() >= deadline:
                    raise LimitReached('CPU limit matching route families')
                after = remaining & ~mask
                if after.bit_count() > capacity + skips or after in seen:
                    continue
                seen.add(after)
                tail = covers(after, rest, skips)
                if tail is not None:
                    return ((start, mask),) + tail
        # Any solution either covers the pivot with a patrol or omits it.
        if skips:
            return covers(remaining ^ (1 << pivot), left, skips - 1)
        return None

    try:
        for skips in range(max_skips + 1):
            result = covers(target, starts, skips)
            if result is not None:
                return result, stats
        return None, stats
    finally:
        covers.cache_clear()


def witness(shops, dist, routes, steps, missing=0):
    """Recover a time-feasible visit order for each selected family mask."""
    deadline = time.process_time() + 0.25
    visits = 0

    @lru_cache(maxsize=50_000)
    def tour(start, remaining, budget):
        nonlocal visits
        visits += 1
        if visits % 256 == 0 and time.process_time() >= deadline:
            raise LimitReached('CPU limit reconstructing visit orders')
        if not remaining:
            return ()
        options = sorted((dist[start][shop], i, shop)
                         for i in indices(remaining) for shop in shops[i])
        for cost, i, shop in options:
            if cost > budget:
                break
            tail = tour(shop, remaining ^ (1 << i), budget - cost)
            if tail is not None:
                return (shop,) + tail
        return None

    result = []
    # Give each shop to only one route. Shortest paths may pass other shops.
    claimed = 0
    try:
        for start, mask in routes:
            order = tour(start, mask & ~claimed, steps)
            require(order is not None, ('witness cannot be reconstructed', start, mask))
            duration = sum(dist[source][target] for source, target in zip((start,) + order, order))
            require(duration <= steps, ('witness exceeds step limit', duration, steps))
            result.append({'start': start, 'steps': duration, 'shops': order})
            claimed |= mask
    finally:
        tour.cache_clear()
    require(claimed.bit_count() == len(shops) - missing, 'wrong witness size')
    return result


def diagnose(cfg, row, stocked, cpu_seconds, state_limit):
    steps, day, dawn = row['steps'], row['day'], row['dawn']
    require(dawn['day'] == day and steps == cfg.day_steps[day], ('invalid day', day))
    require(all(a['kind'] in (0, 1) for a in dawn['agents']), ('invalid role', day))
    starts = tuple(sorted(a['pos'] for a in dawn['agents'] if a['kind'] == 0))
    free = sorted(set(starts) & set(stocked))
    brands = set(stocked.values())
    free_brands = {stocked[cell] for cell in free}
    remaining = sorted(brands - free_brands)
    shops_by_brand = {brand: [] for brand in remaining}
    for cell, brand in stocked.items():
        if brand in shops_by_brand:
            shops_by_brand[brand].append(cell)
    shops = tuple(shops_by_brand[brand] for brand in remaining)
    detail = {'day': day + 1, 'steps': steps, 'observed': len(row['brands']),
              'target': len(brands), 'missing': row['missing'], 'starts': starts,
              'credited_start_shops': free}
    dist = distances(cfg, dawn, (*(cell for group in shops for cell in group), *starts), steps)
    unreachable = [brand for brand in remaining
                   if all(dist[start][shop] > steps
                          for start in starts for shop in shops_by_brand[brand])]
    detail['unreachable_brands'] = unreachable
    try:
        routes, stats = cover(starts, shops, dist, steps, cpu_seconds, state_limit, len(row['missing']))
    except LimitReached as err:
        return dict(detail, result='inconclusive', reason=str(err))
    require(routes is not None, ('could not match known score under relaxation', detail))
    credited = 0
    for _, mask in routes:
        credited |= mask
    missed = len(shops) - credited.bit_count()
    result = dict(detail, result='impossible' if missed else 'time_cover_exists',
                  upper_bound=len(brands) - missed, families=stats)
    try:
        result['witness'] = witness(shops, dist, routes, steps, missed)
    except LimitReached:
        result['witness_route_brands'] = [
            {'start': start, 'brands': [remaining[i] for i in indices(mask)]}
            for start, mask in routes
        ]
    return result


def self_test():
    shops, starts = ((3,), (4,), (5,)), (1, 2)
    dist = {i: {j: abs(i - j) for j in range(1, 6)} for i in range(1, 6)}
    routes, _ = cover(starts, shops, dist, 3, 0.1, 1_000)
    require(witness(shops, dist, routes, 3)[0]['steps'] <= 3, 'positive control')
    routes, _ = cover(starts, shops, dist, 2, 0.1, 1_000)
    require(routes is None, 'unreachable shop control')
    duplicate_brand = ((3,), (4, 5))
    routes, _ = cover(starts, duplicate_brand, dist, 2, 0.1, 1_000)
    require(witness(duplicate_brand, dist, routes, 2)[0]['steps'] <= 2, 'alternate shop control')
    # Every shop is reachable, but none of the three can share a route.
    dist = {i: {j: 0 if i == j else 2 for j in range(1, 6)} for i in range(1, 6)}
    routes, _ = cover(starts, shops, dist, 3, 0.1, 1_000)
    require(routes is None, 'combination infeasibility control')
    routes, _ = cover(starts, shops, dist, 3, 0.1, 1_000, max_skips=2)
    require(len(witness(shops, dist, routes, 3, 1)) == 2, 'maximum partial cover')
    print('Passed positive, alternate-shop, unreachable-shop and joint-cover controls.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--maps', nargs='+', help='defaults to every map in the run manifest')
    parser.add_argument('--maps-dir', type=Path, default=MAPS)
    parser.add_argument('--cpu-seconds', type=float, default=4.0, help='DP CPU budget per dawn')
    parser.add_argument('--state-limit', type=int, default=300_000, help='DP states per distinct patrol start')
    parser.add_argument('--positive-control', action='store_true',
                        help='also check the first observed full-coverage day of the selected maps')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    if args.out is None or args.cpu_seconds <= 0 or args.state_limit < 1:
        parser.error('a replay directory and positive limits are required')
    control = args.positive_control
    print(json.dumps({'simulator': str(HOST), 'cpu_seconds': args.cpu_seconds,
                      'state_limit': args.state_limit}), flush=True)
    for name in args.maps or sorted(json.loads((args.out / 'manifest.json').read_bytes())['names']):
        static = json.loads((args.maps_dir / f'{name}.json').read_bytes())
        cfg = GameConfig.from_snapshot({'responses': {'config': {'data': static}}})
        require(len({cell for cell, _, _ in cfg.spots}) == len(cfg.spots), (name, 'duplicate shop cell'))
        stocked = {cell: brand for cell, brand, stock in cfg.spots if stock > 0}
        brands = set(stocked.values())
        target = len(brands)
        for arm in ('old', 'new'):
            path = args.out / name / arm / 'replay.jsonl'
            rows = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
            if [row['day'] for row in rows] != list(range(len(cfg.day_steps))):
                print(json.dumps({'match': name, 'arm': arm, 'result': 'incomplete_replay'}), flush=True)
                continue
            for row in rows:
                scored = set(row['brands'])
                require(len(scored) == len(row['brands']) and scored <= brands
                        and set(row['missing']) == brands - scored, (name, arm, row['day'], 'invalid score'))
            misses = [r for r in rows if len(r['brands']) < target]
            print(json.dumps({'match': name, 'arm': arm, 'target': target,
                              'missed_days': [r['day'] + 1 for r in misses]}),
                  flush=True)
            if control:
                row = next((r for r in rows if len(r['brands']) == target), None)
                if row is not None:
                    result = diagnose(cfg, row, stocked, args.cpu_seconds, args.state_limit)
                    require(result['result'] != 'impossible', ('positive control ruled out', result))
                    print(json.dumps(dict(result, match=name, arm=arm, positive_control=True)), flush=True)
                    control = False
            for row in misses:
                result = diagnose(cfg, row, stocked, args.cpu_seconds, args.state_limit)
                require(result.get('upper_bound', target) >= len(row['brands']),
                        ('upper bound below replay score', name, arm, result))
                print(json.dumps(dict(result, match=name, arm=arm)), flush=True)


if __name__ == '__main__':
    main()
