"""Single-patrol orienteering values used as relaxations in the goal7 diagnosis.

bb   branch-and-bound of the competition solver (experiments/native/orienteer_paths.cpp). With slack 0 and
     no node-limit hit the value is the exact optimum of the relaxation; otherwise it is only a found route.
ils  experiments/goal7/native/orienteer_ils.cpp, a heuristic: always a found route, never a bound.
Both use the day's shortest-TIME paths between spots; the fuel of an edge is the fuel of that fastest path.
What is relaxed: tanker meetings (fuel is ignored, or limited to what the patrol holds with no refuel),
other patrols (stock never binds on these maps: every spot stocks >= number of patrols), brand coverage
(unless required brands are passed), and next-day effects.
"""
from __future__ import annotations

import subprocess

from common import ROOT
from hexudon.cover.exact_routes import ensure_native
from hexudon.core.routing import Router

ILS = ROOT / 'artifacts/goal7/bin/orienteer_ils'


class DayRoutes:
    def __init__(self, board, roads, steps):
        self.board, self.roads, self.steps = board, roads, steps
        self.router = Router(board, roads)
        self.spots = [p for p, s in board.spots.items() if s.stocks > 0]

    def matrices(self, start):
        nodes = [start] + [p for p in self.spots if p != start]
        times, fuels = [], []
        for a in nodes:
            row, fuel = [], []
            for b in nodes:
                route = self.router.route(a, b) if a != b else None
                row.append(0 if a == b else route.time if route else self.steps + 1)
                fuel.append(0 if a == b else route.fuel if route else self.board.fuel_limit + 1)
            times.append(row)
            fuels.append(fuel)
        return nodes, times, fuels

    def commands(self, nodes, path):
        out, here = [], nodes[0]
        for index in path:
            out.extend(self.router.route(here, nodes[index]).directions)
            here = nodes[index]
        return out

    def bb(self, start, *, nodes_limit, slack=0, fuel=None, required=frozenset(), all_ends=False):
        nodes, times, fuels = self.matrices(start)
        brands = sorted({s.brand for s in self.board.spots.values()})
        bit = {b: 1 << k for k, b in enumerate(brands)}
        need = sum(bit[b] for b in required)
        free = 1 if start in self.board.spots else 0
        header = f"{len(nodes)} {self.steps} {free} {slack} {nodes_limit}"
        if fuel is not None or need:
            header += f" {max(0, fuel) if fuel is not None else -1}"
        if need:
            header += f" {need}"
        payload = header + "\n" + "\n".join(" ".join(map(str, r)) for r in times) + "\n"
        if fuel is not None:
            payload += "\n".join(" ".join(map(str, r)) for r in fuels) + "\n"
        if need:
            payload += " ".join(str(bit[self.board.spots[p].brand]) if p in self.board.spots else '0'
                                for p in nodes) + "\n"
        run = subprocess.run([str(ensure_native())], input=payload, text=True, capture_output=True, check=True)
        found = []
        for line in run.stdout.splitlines():
            end, count, size, *path = map(int, line.split())
            found.append((count, path))
        found.sort(key=lambda x: -x[0])
        exact = run.stderr.strip().endswith('exact 1')
        if not found:
            return {'value': None if need else free, 'exact': exact, 'routes': []}
        routes = [(c, self.commands(nodes, p)) for c, p in (found if all_ends else found[:1])]
        return {'value': found[0][0], 'exact': exact, 'routes': routes}

    def ils(self, start, *, fuel=None, iterations=1500, seed=7):
        nodes, times, fuels = self.matrices(start)
        free = 1 if start in self.board.spots else 0
        payload = f"{len(nodes)} {self.steps} {free} {fuel if fuel is not None else -1} {iterations} {seed}\n"
        payload += "\n".join(" ".join(map(str, r)) for r in times) + "\n"
        if fuel is not None:
            payload += "\n".join(" ".join(map(str, r)) for r in fuels) + "\n"
        run = subprocess.run([str(ILS)], input=payload, text=True, capture_output=True, check=True)
        count, size, *path = map(int, run.stdout.split())
        return {'value': count, 'routes': [(count, self.commands(nodes, path))],
                'all_spots': count == len(self.spots)}

    def knapsack_upper(self, start):
        """Certified (loose) upper bound: each unvisited spot costs at least its cheapest entering edge."""
        nodes, times, _ = self.matrices(start)
        free = 1 if start in self.board.spots else 0
        cheapest = sorted(min(times[a][b] for a in range(len(nodes)) if a != b) for b in range(1, len(nodes)))
        used = count = 0
        for c in cheapest:
            if used + c > self.steps:
                break
            used, count = used + c, count + 1
        return count + free
