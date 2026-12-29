"""Static terminal accessibility; no future state/traffic/day rollout.

This is an analytic tie-break heuristic, not a value model trained on matches.
Actual game score always precedes terminal accessibility.
"""
from __future__ import annotations

import os

from .hybrid import Decoder
from .models import Kind


_FAST_KEY = os.environ.get('HEXUDON_FAST_ACCESS_KEY', '1') != '0'
# P2 (vu-analysis-20261125, 25/11/2026): end-of-day tie-break validated against the next-day outcome (0.83 agreement vs
# 0.50 for the access cost). After (types incl. collected, types today, servings) only, so today's score never changes:
#   'A': (-fuel shortfall, -tanker rendezvous latency, patrol fuel sum)
#   'B': (-fuel shortfall, -tanker rendezvous latency, -access cost, patrol fuel sum)
#   '0' (default): R9's (-access cost, patrol fuel sum), identical to pkg-wb.
# shortfall = sum over patrols of max(0, economy fuel to the 2nd-nearest stocked shop - fuel);
# latency = sum over patrols short of that fuel of the fastest tanker time to them (capped at 120). Current roads.
_P2 = os.environ.get('HEXUDON_P2_KEY', '0')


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

    def _p2_terms(self, result):
        patrols = [a for a in result.agents if a.kind == Kind.PATROL]
        tankers = [a for a in result.agents if a.kind == Kind.REFUEL]
        state = tuple((int(a.kind), a.pos, a.fuel) for a in result.agents)
        memo = self.__dict__.setdefault('p2_cache', {})
        hit = memo.get(state)
        if hit is not None:
            return hit
        need_memo = self.__dict__.setdefault('p2_need', {})
        short = rdv = 0
        for a in patrols:
            need = need_memo.get(a.pos)
            if need is None:
                fuels = []
                for p, spot in self.board.spots.items():
                    if spot.stocks <= 0:
                        continue
                    route = self.router.route(a.pos, p, economy=True)
                    if route is not None:
                        fuels.append(route.fuel)
                fuels.sort()
                need = need_memo[a.pos] = fuels[1] if len(fuels) > 1 else 0
            if a.fuel < need:
                short += need - a.fuel
                best = 120
                for t in tankers:
                    route = self.router.route(t.pos, a.pos)
                    if route is not None:
                        best = min(best, route.time)
                rdv += best
        memo[state] = hit = (-short, -rdv)
        return hit

    def key(self, plan):
        result = plan.result
        patrols = [a for a in result.agents if a.kind == Kind.PATROL]
        if _P2 in ('A', 'B'):
            head = (len(self.brands | result.brands), len(result.brands), result.servings, *self._p2_terms(result))
            if _P2 == 'A':
                return (*head, sum(a.fuel for a in patrols))
            state = tuple((a.pos, a.fuel) for a in patrols)
            memo = self.__dict__.setdefault('cost_cache', {})
            cost = memo.get(state)
            if cost is None:
                cost = memo[state] = self._access_cost(patrols)
            return (*head, -cost, sum(a.fuel for a in patrols))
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
