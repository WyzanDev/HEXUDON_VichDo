"""Static terminal accessibility; no future state/traffic/day rollout.

This is an analytic tie-break heuristic, not a value model trained on matches.
Actual game score always precedes terminal accessibility.
"""
from __future__ import annotations

from hexudon.solvers.hybrid import Decoder
from hexudon.core.models import Kind


class AccessDecoder(Decoder):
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
        access = [self.access(a) for a in patrols]
        brands = {spot.brand for spot in self.board.spots.values() if spot.stocks > 0}
        # Local access to portions plus team-wide access to brand groups. All
        # distances use CURRENT road conditions; future traffic is not predicted.
        cost = sum(local for local, _ in access)
        cost += 2*sum(min((b.get(brand, 10_000) for _, b in access), default=10_000)
                      for brand in brands)
        return (len(self.brands | result.brands), len(result.brands), result.servings,
                -cost, sum(a.fuel for a in patrols))
