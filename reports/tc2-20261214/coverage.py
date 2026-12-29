"""Read-only upper bounds for two local replay days. Run at the project root with python -B."""
from collections import Counter
from functools import lru_cache
import hashlib
from heapq import heappush, heappop
from itertools import combinations
import json
from pathlib import Path
import sys

package = Path("deliverables/hexudon-trongtai-20261209")
src = package / "host/hexudon_host_20261207/src"
sys.path.insert(0, str(src))
sys.path.insert(0, str(package / "hexudon-tt/HEXA_4U"))
from core.simulator import GameConfig, DayState, simulate_day, _move_costs
from core.hex_grid import neighbors
from hexa.game import Game
from hexa.traffic import others_scenario


def prepare(name, d):
    root = Path("external/host_20261207/hexudon_host_20261207/storage/replays")
    p, = root.glob(name + "-*.json")
    x = json.loads(p.read_text())
    days = x["replay"]["days"]
    cfg = GameConfig.from_snapshot({"responses": {"config": {"data": x["map_config"]}}})
    game = Game.from_config(x["map_config"])
    plans = {(a["day"], a["team_id"]): a["plan"] for a in x["gactions"]["actions"]}
    assert len(set(b for _, b, s in cfg.spots if s > 0)) == len(cfg.spots) == 32
    assert all(s >= 4 for _, _, s in cfg.spots)
    print(name, "index", d, "steps", days[d]["steps"], "previous", days[d-1]["steps"],
          "fuel limit", cfg.fuel_limit, "daySeconds", game.day_seconds[d])

    def road(i):
        return {int(k): v for k, v in days[i]["road_condition"].items()}

    def initial(i, t):
        agents = t["frames"][0]["agents"]
        return DayState(i, days[i]["steps"], tuple(a["cell"] for a in agents),
                        tuple(a["fuel"] for a in agents), tuple(t["kinds"]), road(i))

    # Replay all recorded teams on the same roads as a positive control.
    states = {}
    for t in days[d]["teams"]:
        key = t["team_id"]
        st = initial(d, t)
        result = simulate_day(cfg, st, plans[d, key], mode="server",
                              record_frames=True, record_collection_events=True)
        assert t["submitted"] and result["frames"] == t["frames"]
        assert len(result["brands"]) == t["types"] and result["servings"] == t["servings"]
        score = x["result"]["detail"][key]
        print(key, st.types, st.positions, st.fuels, "day", t["types"], t["servings"],
              "match", score["distinct_types"], score["cumulative_daily_types"], score["total_servings"])
        states[key] = st, result
    state, res = states["huy"]
    assert state.types == (1, 0, 0, 0, 0) and len(res["brands"]) == 31
    assert len(states["vu"][1]["brands"]) == 32
    missing, = [c for c, b, _ in cfg.spots if b not in res["brands"]]
    print("missing cell", missing)
    stops = [[] for _ in state.positions]
    for frame in res["frames"]:
        for event in frame["collection_events"]:
            stops[event["agent"]].append(event["pos"])

    def ours(i):
        if i < 0:
            return Counter()
        team = next(t for t in days[i]["teams"] if t["team_id"] == "huy")
        st = initial(i, team)
        return Counter(game.server_stays(st.positions, plans[i, "huy"], road(i), st.step_limit))

    prev, cur = others_scenario(game, d-1, road(d-1), ours(d-2), ours(d-3), 2, 1000+d-1)
    predicted = game.statuses_from_stays(ours(d-1) + Counter(cur), ours(d-2) + Counter(prev))
    return cfg, state, stops, missing, predicted


def shortest(cfg, state, traffic, nodes):
    """Directed distances, charging the source of each move exactly as on this host."""
    edges = {}
    for c, terrain in enumerate(cfg.cells):
        if terrain != 3:
            cost = _move_costs(cfg, traffic, c, state.day)[0]
            edges[c] = [(v, cost) for _, v in neighbors(c, cfg.width, cfg.height) if cfg.cells[v] != 3]
    dist = {}
    for start in set(nodes):
        heap = [(0, start)]
        best = {start: 0}
        while heap:
            time, c = heappop(heap)
            if best[c] != time:
                continue
            for v, dt in edges[c]:
                if time + dt < best.get(v, 10**9):
                    best[v] = time + dt
                    heappush(heap, (time + dt, v))
        for target in set(nodes):
            dist[start, target] = best[target]
    return dist


def insertion(state, stops, missing, dist):
    """Keep every recorded pickup in order, including duplicates across vehicles."""
    stats = []
    for a in range(1, 5):
        before = [state.positions[a]] + stops[a]

        def duration(route):
            return sum(dist[leg] for leg in zip(route, route[1:]))

        base = duration(before)
        times = [duration(before[:j] + [missing] + before[j:]) for j in range(1, len(before) + 1)]
        stats.append((dist[state.positions[a], missing], base, min(times)))
    print("direct, original order, best insertion (time only)", stats)
    return stats


def subsets(source, shops, dist, limit):
    """Earliest arrival by (subset, last shop), no fuel constraints, free endpoints."""
    layer = {(0, source): 0}
    masks = set()
    successors = {c: sorted((dist[c, v], v, 1 << i) for i, v in enumerate(shops))
                  for c in set(shops + [source])}
    while layer:
        nxt = {}
        for (mask, last), time in layer.items():
            masks.add(mask)
            for cost, v, bit in successors[last]:
                eta = time + cost
                if eta > limit:
                    break
                if mask & bit:
                    continue
                k = mask | bit, v
                if eta < nxt.get(k, limit + 1):
                    nxt[k] = eta
        if len(nxt) > 400000 or len(masks) > 400000:
            raise RuntimeError("probe cap reached, no certificate")
        layer = nxt
    return masks


def pairs(state, stops, shops, dist):
    for i, j in combinations(range(1, 5), 2):
        fixed = {c for k in range(1, 5) if k not in (i, j) for c in stops[k]}
        need = [c for c in shops if c not in fixed]
        target = (1 << len(need)) - 1
        left = subsets(state.positions[i], need, dist, state.step_limit)
        right = left if state.positions[i] == state.positions[j] else subsets(
            state.positions[j], need, dist, state.step_limit)
        count = sum((target ^ m) in right for m in left)
        print("pair", i, j, "required", len(need), "time-feasible partitions", count)
        assert count == 0


def fullcheck(state, stops, shops, missing, dist, drop, actual, recorded_dist):
    """A failed cover of even a subset of required shops rules out 32."""
    need = [c for c in shops if c not in state.positions[1:] and c not in drop]
    target = (1 << len(need)) - 1
    starts = tuple(sorted(state.positions[1:]))
    families = {}
    for start in sorted(set(starts)):
        masks = subsets(start, need, dist, state.step_limit)
        for a in range(1, 5):
            if actual and state.positions[a] == start:
                recorded = sum(1 << i for i, c in enumerate(need) if c in stops[a])
                assert recorded in masks
        # Every subset of a feasible route can be visited no later by shortcuts.
        # It suffices to keep inclusion-wise maximal subsets for coverage.
        maximal = [m for m in masks if all((m | 1 << i) not in masks
                                           for i in range(len(need)) if not (m >> i) & 1)]
        maximal.sort(key=lambda m: (-m.bit_count(), m))
        index = [0] * len(need)
        for j, m in enumerate(maximal):
            while m:
                bit = m & -m
                index[bit.bit_length() - 1] |= 1 << j
                m ^= bit
        families[start] = maximal, index
        print("start", start, "required", len(need), "excluded extras", drop,
              "subsets", len(masks), "maximal", len(maximal))

    @lru_cache(maxsize=160000)
    def covers(left, remaining):
        if not remaining:
            return tuple((s, 0) for s in left)
        if len(left) == 1:
            ms, idx = families[left[0]]
            matches = (1 << len(ms)) - 1
            while remaining and matches:
                bit = remaining & -remaining
                matches &= idx[bit.bit_length() - 1]
                remaining ^= bit
            if not matches:
                return None
            return ((left[0], ms[(matches & -matches).bit_length() - 1]),)
        # In any cover at least one route must contain the rarest remaining shop.
        kinds = sorted(set(left))
        bits = [i for i in range(len(need)) if (remaining >> i) & 1]
        anchor = min(bits, key=lambda i: sum(families[s][1][i].bit_count() for s in kinds))
        for s in kinds:
            ms, idx = families[s]
            candidates = idx[anchor]
            rest = list(left)
            rest.remove(s)
            rest = tuple(rest)
            maxrest = sum(families[k][0][0].bit_count() for k in rest)
            seen = set()
            while candidates:
                bit = candidates & -candidates
                candidates ^= bit
                mask = ms[bit.bit_length() - 1]
                after = remaining & ~mask
                if after.bit_count() > maxrest or after in seen:
                    continue
                seen.add(after)
                tail = covers(rest, after)
                if tail is not None:
                    return ((s, mask),) + tail
        return None

    possible = covers(starts, target)
    recovered = covers(starts, target ^ (1 << need.index(missing)))
    print("four patrols, relaxed cover", bool(possible), "without missing shop", bool(recovered), covers.cache_info())
    if actual:
        assert recovered and not possible
    if possible:
        # Test whether the first relaxed covering witness can also visit the omitted shops.
        @lru_cache(maxsize=None)
        def tour(source, mask):
            if not mask:
                return 0, (source,)
            def extend(i):
                time, route = tour(need[i], mask ^ (1 << i))
                return dist[source, need[i]] + time, (source,) + route
            return min(extend(i) for i in range(len(need)) if (mask >> i) & 1)
        routes = [tour(s, mask)[1] for s, mask in possible]
        def duration(route):
            return sum(dist[leg] for leg in zip(route, route[1:]))
        def insert(routes, extra):
            if not extra:
                return routes
            for k, r in enumerate(routes):
                for i in range(1, len(r)+1):
                    new = r[:i] + extra[:1] + r[i:]
                    if duration(new) <= state.step_limit:
                        found = insert(routes[:k] + [new] + routes[k+1:], extra[1:])
                        if found:
                            return found
        # A shop shared by multiple routes only needs a single visit.
        from itertools import permutations
        witness = None
        for order in permutations(range(len(routes))):
            used = 0
            partial = []
            for i in order:
                start, mask = possible[i]
                partial.append(tour(start, mask & ~used)[1])
                used |= mask
            witness = insert(partial, drop)
            if witness:
                break
        if witness:
            assert set(shops) <= set().union(*witness)
            assert max(map(duration, witness)) <= state.step_limit
            print("all shops, time only", [(duration(r), r) for r in witness])
            print("same orders with actual roads", [sum(recorded_dist[leg] for leg in zip(r, r[1:])) for r in witness])
        else:
            print("first relaxed cover not extended")
        tour.cache_clear()
    covers.cache_clear()


if __name__ == "__main__":
    for f in ("simulator.py", "hex_grid.py"):
        print(f, hashlib.sha256((src / "core" / f).read_bytes()).hexdigest())
    for name, d, drop in [("20f201dd", 6, ()), ("4f0b2eee", 2, (850, 718, 720, 757))]:
        cfg, state, stops, missing, predicted = prepare(name, d)
        shops = sorted(c for c, _, _ in cfg.spots)
        for tag, traffic in [("actual", state.road_state), ("TT", predicted), ("clear", {k: 0 for k in predicted})]:
            print(tag)
            dist = shortest(cfg, state, traffic, shops + list(state.positions))
            stats = insertion(state, stops, missing, dist)
            if tag == "actual":
                assert max(v[1] for v in stats) <= state.step_limit
                recorded_dist = dist
                pairs(state, stops, shops, dist)
            if tag in ("actual", "TT"):
                fullcheck(state, stops, shops, missing, dist, drop, tag == "actual", recorded_dist)
            if tag == "clear":
                assert max(v[1] for v in stats) <= state.step_limit and min(v[2] for v in stats) <= state.step_limit
