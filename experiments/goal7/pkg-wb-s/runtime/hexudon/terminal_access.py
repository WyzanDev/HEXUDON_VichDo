"""Static terminal accessibility; no future state/traffic/day rollout.

This is an analytic tie-break heuristic, not a value model trained on matches.
Actual game score always precedes terminal accessibility.
"""
from __future__ import annotations

import os

from .hybrid import Decoder
from .models import Kind


_FAST_KEY = os.environ.get('HEXUDON_FAST_ACCESS_KEY', '1') != '0'


class AccessDecoder(Decoder):
    def _access_cost(self, patrols):
        access = [self.access(a) for a in patrols]
        brands = {spot.brand for spot in self.board.spots.values() if spot.stocks > 0}
        cost = sum(local for local, _ in access)
        cost += 2*sum(min((b.get(brand, 10_000) for _, b in access), default=10_000)
                      for brand in brands)
        return cost

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.access_cache = {}

    def access(self, agent):
        key = agent.pos, agent.fuel
        if key not in self.access_cache:
            costs, brands = [], {}
            for p, spot in sorted(self.board.spots.items()):
                if spot.stocks <= 0:
                    continue
                options = []
                for economy in (False, True):
                    route = self.router.route(agent.pos, p, economy=economy)
                    if route is not None:
                        options.append(route.time + 3*max(0, route.fuel-agent.fuel))
                cost = min(options, default=10_000)
                costs.append(cost)
                brands[spot.brand] = min(brands.get(spot.brand, 10_000), cost)
            self.access_cache[key] = sum(sorted(costs)[:6]), brands
        return self.access_cache[key]

    def key(self, plan):
        result = plan.result
        patrols = [a for a in result.agents if a.kind == Kind.PATROL]
        if _FAST_KEY:
            # Step 3 (goal7 pkg-cpp2, 25/11/2026): the access cost depends only on the patrols' (pos, fuel) tuple
            # (the same assumption as access_cache: one board and router per decoder); memoised, same integers.
            state = tuple((a.pos, a.fuel) for a in patrols)
            memo = self.__dict__.setdefault('cost_cache', {})
            cost = memo.get(state)
            if cost is None:
                cost = memo[state] = self._access_cost(patrols)
            return (len(self.brands | result.brands), len(result.brands), result.servings,
                    -cost, sum(a.fuel for a in patrols))
        access = [self.access(a) for a in patrols]
        brands = {spot.brand for spot in self.board.spots.values() if spot.stocks > 0}
        # Local access to portions plus team-wide access to brand groups. All
        # distances use CURRENT road conditions; future traffic is not predicted.
        cost = sum(local for local, _ in access)
        cost += 2*sum(min((b.get(brand, 10_000) for _, b in access), default=10_000)
                      for brand in brands)
        return (len(self.brands | result.brands), len(result.brands), result.servings,
                -cost, sum(a.fuel for a in patrols))
