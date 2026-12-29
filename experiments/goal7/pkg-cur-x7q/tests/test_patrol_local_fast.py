"""Randomised equivalence test for patrol_local's exact incremental 2-opt / insertion lengths (step 3, pkg-cpp2).
usage: python test_patrol_local_fast.py RUNTIME [TRIALS]"""
import random, sys
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
from hexudon import patrol_local as pl

TRIALS = int(sys.argv[2]) if len(sys.argv) > 2 else 3000
rng = random.Random(7)
stats = {'optimize': 0, 'optimize_none': 0, 'insert': 0, 'insert_none': 0, 'legs_none': 0}
for trial in range(TRIALS):
    n = rng.randint(2, 14)
    holes = rng.random() < 0.3
    table = {}
    for a in range(n):
        for b in range(n):
            if a != b:
                table[a, b] = None if holes and rng.random() < 0.05 else SimpleNamespace(time=rng.randint(1, 30), fuel=rng.randint(0, 30))
    leg = lambda a, b: table[a, b]
    def length(route, source):
        nodes = [source, *route]
        edges = [leg(a, b) for a, b in zip(nodes, nodes[1:])]
        return sum(r.time for r in edges), sum(r.fuel for r in edges)
    def optimize_reference(route, source):
        current = list(route)
        for _ in range(8):
            old = length(current, source)
            choice, score = current, old
            for a in range(len(current)):
                for b in range(a+2, len(current)+1):
                    changed = current[:a]+list(reversed(current[a:b]))+current[b:]
                    value = length(changed, source)
                    if value < score:
                        choice, score = changed, value
            if choice is current:
                break
            current = choice
        return current
    source = 0
    route = rng.sample(range(1, n), rng.randint(0, n - 1))
    fast = pl._fast_optimize(source, route, leg)
    try:
        ref = optimize_reference(route, source)
    except AttributeError:
        ref = 'raise'
    if fast is None:
        stats['optimize_none'] += 1
        # None must only happen when a needed leg is missing; the reference path then runs instead
        assert any(v is None for v in table.values())
    else:
        assert fast == ref, (route, fast, ref)
        stats['optimize'] += 1
    legs = pl._fast_legs(source, route, leg)
    if legs is None:
        stats['legs_none'] += 1
        continue
    for target in range(1, n):
        if target in route:
            continue
        for index in range(len(route) + 1):
            changed = route[:index] + [target] + route[index:]
            got = pl._fast_insert(legs, source, route, target, index, leg)
            try:
                want = length(changed, source)
            except AttributeError:
                want = 'raise'
            if got is None:
                assert want == 'raise'
                stats['insert_none'] += 1
            else:
                assert got == want, (route, target, index, got, want)
                stats['insert'] += 1
print('PASS', stats)
