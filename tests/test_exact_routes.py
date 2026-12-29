"""Exact orienteering routes: native solver correctness and the competition polish step."""
from __future__ import annotations

from itertools import permutations
import json
from pathlib import Path
import random
import subprocess

import pytest

from hexudon.cover.exact_routes import ensure_native, refine
from hexudon.solvers.greedy import plan_day
from hexudon.solvers.hybrid import Decoder
from hexudon.core.models import Board
from hexudon.core.simulator import simulate_day

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'benchmarks/comparison-v1/inputs/c57bfe4b-55ef-416f-893f-1ccaf86a8b87.json'


def brute_force(time, fuel, T, budget):
    n = len(time)
    best = 0
    targets = list(range(1, n))
    for k in range(1, n):
        for order in permutations(targets, k):
            t = f = 0
            cur = 0
            ok = True
            for nxt in order:
                t += time[cur][nxt]
                f += fuel[cur][nxt] if fuel else 0
                if t > T or (budget is not None and f > budget):
                    ok = False
                    break
                cur = nxt
            if ok:
                best = max(best, k)
    return best


def native(time, fuel, T, budget):
    header = f"{len(time)} {T} 0 0 10000000" + (f" {budget}" if budget is not None else "")
    payload = header + "\n" + "\n".join(" ".join(map(str, r)) for r in time) + "\n"
    if budget is not None:
        payload += "\n".join(" ".join(map(str, r)) for r in fuel) + "\n"
    out = subprocess.run([str(ensure_native())], input=payload, text=True, capture_output=True, check=True)
    assert out.stderr.strip().endswith('exact 1')
    return max((int(line.split()[1]) for line in out.stdout.splitlines()), default=0)


@pytest.mark.parametrize('seed', range(6))
def test_native_solver_matches_brute_force(seed):
    rng = random.Random(seed)
    points = [(rng.randrange(8), rng.randrange(8)) for _ in range(7)]
    # Shortest-path-like metric: Manhattan distance on a grid, two steps per cell (triangle inequality holds).
    time = [[2 * (abs(a[0] - b[0]) + abs(a[1] - b[1])) for b in points] for a in points]
    fuel = [[abs(a[0] - b[0]) + abs(a[1] - b[1]) for b in points] for a in points]
    T = rng.randrange(10, 40)
    budget = rng.randrange(4, 20)
    assert native(time, None, T, None) == brute_force(time, None, T, None)
    assert native(time, fuel, T, budget) == brute_force(time, fuel, T, budget)


def test_refine_never_lowers_the_planning_key():
    if not FIXTURE.exists():
        pytest.skip('benchmark fixture not available')
    board = Board.from_json(json.loads(FIXTURE.read_text()))
    agents = board.initial_agents([1, 0, 0, 0])
    steps = board.day_steps[5]  # a short day (69 steps)
    incumbent = plan_day(board, agents, {}, steps)
    decoder = Decoder(board, agents, {}, steps, (), 0.25)
    best, diagnostic = refine(board, agents, {}, steps, incumbent, decoder, nodes=300_000, slack=1, top=2,
                              next_steps=board.day_steps[6], history=[])
    assert decoder.key(best)[:3] >= decoder.key(incumbent)[:3]
    replay = simulate_day(board, agents, {}, best.actions, steps)
    assert (replay.servings, replay.brands) == (best.result.servings, best.result.brands)
    assert diagnostic['status'] in ('checked', 'incumbent attains the route bound')


def brute_force_brands(time, T, brands, required):
    n, best = len(time), 0
    for k in range(1, n):
        for order in permutations(range(1, n), k):
            t, cur, covered = 0, 0, 0
            for nxt in order:
                t += time[cur][nxt]
                covered |= brands[nxt]
                cur = nxt
            if t <= T and covered & required == required:
                best = max(best, k)
    return best


@pytest.mark.parametrize('seed', range(6))
def test_native_solver_respects_required_brands(seed):
    rng = random.Random(100 + seed)
    points = [(rng.randrange(8), rng.randrange(8)) for _ in range(7)]
    time = [[2 * (abs(a[0] - b[0]) + abs(a[1] - b[1])) for b in points] for a in points]
    brands = [0] + [1 << rng.randrange(3) for _ in range(6)]
    required = rng.choice((1, 2, 4, 3, 5, 7))
    T = rng.randrange(10, 40)
    payload = f"7 {T} 0 0 10000000 -1 {required}\n" + "\n".join(" ".join(map(str, r)) for r in time) + "\n"
    payload += " ".join(map(str, brands)) + "\n"
    out = subprocess.run([str(ensure_native())], input=payload, text=True, capture_output=True, check=True)
    got = max((int(line.split()[1]) for line in out.stdout.splitlines()), default=0)
    assert got == brute_force_brands(time, T, brands, required)
