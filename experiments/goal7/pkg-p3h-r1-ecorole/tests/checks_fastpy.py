"""day_harness hook for the step-3 Python-exact speedups: AccessDecoder.key (memo vs reference formula) and the
patrol_beam edge cache (each cache hit is recomputed fresh and compared). Outputs of the reference are compared only."""


def install(stats, rng, k):
    from hexudon import terminal_access, patrol_beam
    from hexudon.models import Kind

    def bump(key, n=1):
        stats.setdefault('fastpy', {}).setdefault(key, 0)
        stats['fastpy'][key] += n

    fast_key = terminal_access.AccessDecoder.key

    def checked_key(self, plan):
        got = fast_key(self, plan)
        result = plan.result
        patrols = [a for a in result.agents if a.kind == Kind.PATROL]
        access = [self.access(a) for a in patrols]
        brands = {spot.brand for spot in self.board.spots.values() if spot.stocks > 0}
        cost = sum(local for local, _ in access)
        cost += 2*sum(min((b.get(brand, 10_000) for _, b in access), default=10_000) for brand in brands)
        want = (len(self.brands | result.brands), len(result.brands), result.servings, -cost, sum(a.fuel for a in patrols))
        bump('access_key:calls'); bump('access_key:same' if got == want else 'access_key:DIFF')
        return got
    terminal_access.AccessDecoder.key = checked_key

    original = patrol_beam._edge_cache

    class Checked(dict):
        router = points = None

        def get(self, key, default=None):
            found = dict.get(self, key, default)
            if found is not None:
                source, target = key
                index = {p: j for j, p in enumerate(self.points)}
                pair = [self.router.route(source, target, economy=e) for e in (False, True)]
                edge = [(r.time, r.fuel, sum(1 << index[p] for p in set(r.cells) if p in index)) if r else (-1, -1, 0)
                        for r in pair]
                same = all(a is b for a, b in zip(pair, found[0])) and len(pair) == len(found[0]) and edge == found[1]
                bump('edge_cache:hits'); bump('edge_cache:same' if same else 'edge_cache:DIFF')
            return found

    wrapped = {}

    def checked_cache(router, points):
        cache = original(router, points)
        if cache is None:
            bump('edge_cache:off')
            return None
        view = wrapped.get(id(cache))
        if view is None or view[0] is not cache:
            c = Checked()
            c.router, c.points = router, list(points)
            view = wrapped[id(cache)] = (cache, c)
        view[1].router = router
        return view[1]
    patrol_beam._edge_cache = checked_cache
