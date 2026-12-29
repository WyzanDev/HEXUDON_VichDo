"""Heuristic patrol-column generation; this is not exact LP pricing."""
from __future__ import annotations

from dataclasses import dataclass
import random

from hexudon.solvers.hybrid import Decoder
from hexudon.core.models import Kind


@dataclass
class RouteProposal:
    # Only actions are proposed. Feasibility against the fixed tanker backbone
    # and all rewards are checked later; no fictitious fleet result is attached.
    actions: list[list[int]]


class RewardDecoder(Decoder):
    def fill_rank(self, i, pos, route, car, today, stock):
        pickups = {p for p in route.cells[1:]
                   if p in self.board.spots and stock[p] > 0 and p not in car.visited}
        gain = sum(self.prices[p] for p in pickups)
        denominator = (max(1, route.time) + 1) ** self.exponent
        return gain / denominator, len(pickups), -(car.time + route.time), -pos


def generate_columns(board, agents, roads, steps, incumbent, router, seed, modes):
    tankers = [i for i, a in enumerate(agents) if a.kind == Kind.REFUEL]
    patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
    points = sorted(p for p, spot in board.spots.items() if spot.stocks > 0)
    if not points or modes == 0:
        return []
    result = []
    for i in patrols:
        for mode in range(modes):
            rng = random.Random(seed ^ (i + 1) * 0x9E3779B1 ^ (mode + 1) * 0x85EBCA77)
            solo = RewardDecoder(board, [agents[j] for j in tankers] + [agents[i]], roads,
                                 steps, set(), 0.0)
            solo.router = router
            solo.exponent = (.5, 1., 1.5)[mode % 3]
            solo.prices = {p: (1 + incumbent.result.stock[p] / max(1, board.spots[p].stocks)) *
                          (1 if mode < 3 else rng.uniform(.5, 1.5)) for p in points}
            goals = [() for _ in solo.agents]
            if mode >= 3:
                target = points[(mode * max(1, len(points) // modes) + i) % len(points)]
                goals[-1] = (target,)
            proposal = solo.decode(tuple(goals), fill=True)
            actions = [list(row) for row in incumbent.actions]
            actions[i] = proposal.plan.actions[-1]
            result.append(RouteProposal(actions))
    return result
