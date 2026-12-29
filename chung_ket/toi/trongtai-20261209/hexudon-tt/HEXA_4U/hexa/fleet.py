"""Agent types ("fleet") for every engine; HEXA4 replays the leading fleets through the whole game.

Engines without `whole_game_types` keep their core's own choice: a type search on a 3-day window over every
configuration with at most n/2 refuelers.

A 3-day window cannot see what a fleet does to the rest of the game. When every fleet takes all brands in the
window, the core's ranking falls to its "sustainable fuel" bonus, which favours refuelers: it can pick one refueler
too many and lose about a quarter of the servings over the game. So for engines with `whole_game_types` (HEXA4):

1. Shortlist. The core's type search runs for a share of the budget and lists every configuration of its first
   round (`r1 #i score S types ...`) and its pick. The shortlist takes fleets in turn from each refueler count
   (the pick's count first), so that one refueler count is never judged by a single replay.
2. Whole game. Every shortlisted fleet plays the game (or as many days as the budget allows) with the same
   engine: offline.play with fixed types and a short budget per day, the threads split between the fleets, the
   same traffic scenario seed for every fleet. Fleets are ranked by the match rule (TC1, TC2, TC3).
3. The two leading fleets and the best fleet of the runner-up refueler count play again with another traffic
   seed and the time left.

A short replay can only do worse than the full-time game: it misses a far brand or serves less, never the
other way. So a fleet is rated by the best of its replays (a replay over more days ranks first), and the pick is
the best-rated fleet.

Step 1 gets 25% of the budget, step 2 55% of the rest and step 3 what is left. A round whose days do not fit at
`DAY_MIN` seconds per day plays fewer days (at least 3; every fleet of a round plays the same days).
Whatever fails or runs out of time falls back to the best result so far, and finally to the core's pick.
`HEXA4_FLEET_SHORT` (share of the budget for step 1, 0.25), `HEXA4_FLEET_MAX` (fleets in step 2, 6) and
`HEXA4_FLEET=0` (core's pick only) are for experiments.

FLEET2 (`HEXA4_FLEET=2`, on trial). The method above misjudged fleets in three ways:
- its replay world holds only our own stays divided by `players` (2 while choosing types), so roads are half as
  busy as in a match;
- its shortlist comes from the 3-day window: one refueler position out of seven, and slots spent on refueler counts
  that cannot win;
- short replays favour fleets with fewer patrols, which a weak search cannot route well.

FLEET2:
1. Replays see our own traffic divided by 1. That is exact for practice. Against teams of the same size, the total
   traffic divided by the number of teams is about our own.
2. Candidates: every fleet with at most n/2 refuelers (exactly k with types mode 10 + k).
3. Sieve, when there are more than `K2` fleets:
   - each candidate plays the whole game once, on one thread, at most `SIEVE_DAY` seconds per day;
   - it stays within `SIEVE_SHARE` of the budget, playing fewer days, then dropping refueler counts, if it does
     not fit;
   - `round2_pick` keeps `K2` fleets around the leading refueler count.
4. Round 2: those fleets with 2 or more traffic seeds each (the same seeds for every fleet), at most `R2_DAY`
   seconds per day, `R2_SHARE` of the time left. `finalists` keeps `K3` fleets: the leaders and the best fleet with
   fewer refuelers than the leader.
5. Round 3: the finalists with as many seeds as the threads allow, until the budget ends.
6. Pick:
   - the best mean of the last round by the match rule;
   - then `decide` prefers a fleet with fewer refuelers while its mean TC1 is not lower and its mean TC2 and TC3
     are both within a share `DELTA` of the leader's.

Each round is skipped when the candidates already fit the next one. Below `V2_MIN` seconds, or when no round could
play, the first method decides. `HEXA4_FLEET_DELTA` sets DELTA for experiments; `rounds` in the result holds every
replay score.

FLEET3 (`HEXA4_FLEET=3`, HEXA5's default with arm h3; `HEXA4_FLEET3` picks the arm). Every arm replays in the
FLEET2 world (our own traffic divided by 1), gives every replay of a round the same seeds and splits the CPU
(threads x seconds) so that a replay gets at least `Q_FINAL` CPU seconds per day before a round adds seeds. Refueler counts run from 0 to n/2.
A filter ranks the fleets of each refueler count:
- `tl` (fast whole game): every fleet of a count plays the whole game once at low effort. Fleets of one count have
  the same number of patrols, so the low effort's bias against patrols cancels inside a count.
- `3n` (3 days, quality): every fleet of a count plays the first 3 days (the core still sees the days after) at
  `Q3` CPU seconds per day or more.
A count that does not fit at the filter's least effort is grown from the best two fleets of the count below (one more
refueler); when even that does not fit, its fleets are the best fleet below plus the best single refueler not in it.
- `h1tl`, `h13n`: the 0-refueler fleet and the best two of every other count play the whole game; `decide` picks.
- `h2tl`, `h23n`: phase 1, the best fleet of every count plays the whole game and `decide` picks the count; phase 2,
  the best `H2_K` fleets of that count play the whole game and the best mean wins.
- `h3`: stage A, the 0-refueler fleet and every single-refueler fleet play the whole game; stage B, 2 refuelers grown
  from the best single (and 3 grown from the best pair while 2 beat 1); stage C, the best two of the leading count
  and the best of the counts next to it play again with new seeds; `decide` picks.
`decide` uses `HEXA4_FLEET_DELTA` (default `DELTA3`). Whatever fails falls back to the first method.

Each engine has a default method (`Engine.fleet`): the first method for HEXA4 and HEXA4U, FLEET3 (h3 unless
`HEXA4_FLEET3` names another arm) for HEXA5. `HEXA4_FLEET` overrides it for every engine.
"""
from __future__ import annotations

import dataclasses
import io
import itertools
import math
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

from . import solver
from .game import Game

_R1 = re.compile(r"^r1 #(\d+) score (-?[0-9.eE+]+) types ([01 ]+)$", re.M)
SHORT = 0.25        # share of the budget for step 1
FAST_SHARE = 0.55   # share of the time left after step 1 for step 2; step 3 gets the rest
DAY_MIN = 0.30      # least seconds per replayed day; below this the horizon is shortened
DAY_MAX = 1.00      # most seconds per replayed day in step 2
DAY_MAX2 = 2.00     # most seconds per replayed day in step 3
OVERHEAD = 0.08     # seconds per replayed day outside the core's search (driver, core start and output)
CORE_MARGIN = 0.25  # the core stops searching this long before its time limit (tEnd in hexa3.cpp)
RESERVE = 0.40      # seconds kept free before the deadline
MIN_DAYS = 3        # a shortened horizon still covers at least this many days

# FLEET2 (HEXA4_FLEET=2)
V2_MIN = 6.0        # least budget for FLEET2; below it the first method decides
K2 = 12             # fleets in round 2
K3 = 4              # fleets in round 3
SIEVE_SHARE = 0.30  # most share of the budget for the sieve
SIEVE_DAY = 0.40    # most seconds per replayed day in the sieve
R2_SHARE = 0.40     # share of the time left after the sieve for round 2; round 3 gets the rest
R2_DAY = 1.50       # most seconds per replayed day in round 2
DELTA = 0.01        # a fleet with fewer refuelers wins while its TC2 is within this share of the leader's

# FLEET3 (HEXA4_FLEET=3)
V3_MIN = 6.0        # least budget for FLEET3
Q_FINAL = 4.0       # least CPU seconds per replayed day before a whole-game round adds seeds
Q3 = 4.0            # least CPU seconds per replayed day in the 3-day filter
TL_DAY = 0.30       # least seconds per replayed day (one thread) in the fast whole-game filter
K_MAX = 6           # most seeds per fleet in a round
H2_K = 5            # fleets of the chosen count in phase 2 of h2
DELTA3 = 0.02       # FLEET3's delta for `decide`
FLEET3_ARMS = ("h1tl", "h13n", "h2tl", "h23n", "h3")


def shortlist(pick: list[int], ranked: list[list[int]], k: int, exact: int | None = None) -> list[tuple[int, ...]]:
    """At most k fleets, taken in turn from each refueler count: the pick's count first, the other counts in the
    order of their best first-round rank, each count's fleets in first-round order (the core's pick first)."""
    by_count: dict[int, list[tuple[int, ...]]] = {}
    for t in [tuple(pick)] + [tuple(t) for t in ranked if exact is None or sum(t) == exact]:
        fleets = by_count.setdefault(sum(t), [])
        if t not in fleets:
            fleets.append(t)
    out: list[tuple[int, ...]] = []
    for i in range(max(map(len, by_count.values()))):
        out += [fleets[i] for fleets in by_count.values() if i < len(fleets)]
    return out[:max(1, k)]


def _core_types(game: Game, seconds: float, threads: int, seed: int, eng, types_mode: int, log) -> tuple[dict, str]:
    n = len(game.agents)
    inp = solver.build_input(game, mode=types_mode, day=0, types=[0] * n, positions=list(game.agents),
                             fuels=[game.fuel_limit] * n, statuses={}, our_prev={}, others=[],
                             history_brands=set(), seconds=seconds, threads=threads, seed=seed, engine=eng)
    buf = io.StringIO()
    res = solver.run(inp, n, timeout=seconds + solver.GRACE, log=buf, engine=eng)
    text = buf.getvalue()
    if log is not None:
        log.write(text)
        log.flush()
    return res, text


def _method(eng: solver.Engine) -> str:
    """The type choice method: `HEXA4_FLEET` if set, else the engine's default (`Engine.fleet`)."""
    return os.environ.get("HEXA4_FLEET") or eng.fleet


def choose_types(game: Game, seconds: float, threads: int, seed: int, *, engine=None, types_mode: int = 1,
                 log=None) -> dict:
    """Agent types within `seconds`. Returns {"types", "score" (core window score), "fleets", "stage"}."""
    eng = solver.get_engine(engine)
    if (eng.whole_game_types and _method(eng) == "3" and seconds >= V3_MIN
            and types_mode == 1 and len(game.agents) >= 2):
        t0 = time.perf_counter()
        arm = os.environ.get("HEXA4_FLEET3") or "h3"
        out = _choose_v3(game, seconds, threads, seed, eng, arm, log)
        if out is not None:
            return out
        seconds = max(1.0, seconds - (time.perf_counter() - t0))
    if eng.whole_game_types and _method(eng) == "2" and seconds >= V2_MIN:
        t0 = time.perf_counter()
        out = _choose_v2(game, seconds, threads, seed, eng, types_mode, log)
        if out is not None:
            return out
        seconds = max(1.0, seconds - (time.perf_counter() - t0))   # no round could play: the first method
    start = time.perf_counter()
    end = start + seconds - RESERVE
    whole = eng.whole_game_types and _method(eng) != "0"
    # HEXA4_FLEET_WORLD1=1: the whole-game replays see our own traffic divided by 1, as in FLEET2 (step 1 there)
    world = dataclasses.replace(game, players=1) if os.environ.get("HEXA4_FLEET_WORLD1") == "1" else game
    t1 = seconds if not whole else max(1.0, float(os.environ.get("HEXA4_FLEET_SHORT") or SHORT) * seconds)
    res, text = _core_types(game, t1, threads, seed, eng, types_mode, log)
    out = {"types": res["types"], "score": res.get("score"), "fleets": [], "stage": "core"}
    if not whole:
        return out
    exact = types_mode - 10 if types_mode >= 10 else None
    ranked = [[int(x) for x in m[3].split()] for m in sorted(_R1.finditer(text), key=lambda m: int(m[1]))]
    k = min(int(os.environ.get("HEXA4_FLEET_MAX") or 6), max(2, threads))
    pool = shortlist(res["types"], ranked, k, exact)
    if len(pool) < 2:
        return out

    def note(msg: str) -> None:
        if log is not None:
            log.write(msg + "\n")
            log.flush()

    def round_of(fleets: list[tuple[int, ...]], until: float, per_day_max: float, rseed: int, stage: str):
        """(days, (TC1, TC2, TC3)) of every fleet, None for a fleet that failed; None if no days fit.
        The round is planned to end at `until`; a fleet is dropped only if it would run past the whole budget."""
        workers = min(len(fleets), max(1, threads))
        waves = math.ceil(len(fleets) / workers)
        left = until - time.perf_counter()
        days = game.days
        per_day = min(per_day_max, left / (days * waves))
        if per_day < DAY_MIN:
            days = min(game.days, int(left / (DAY_MIN * waves)))
            per_day = DAY_MIN
        if days < min(MIN_DAYS, game.days):
            note(f"fleet {stage}: no time ({left:.2f}s left)")
            return None
        tpf = max(1, threads // workers)

        def play(types):
            from . import offline   # offline imports this module
            try:
                rep = offline.play(world, per_day - OVERHEAD + CORE_MARGIN, 0, tpf, rseed, fixed_types=list(types),
                                   engine=eng, quiet=True, deadline=end - 0.5 * per_day, days=days)
                return rep["c1"], rep["c2"], rep["c3"]
            except Exception as exc:   # a failed or late replay only drops this fleet
                note(f"fleet {stage} {''.join(map(str, types))} failed {type(exc).__name__}: {exc}")
                return None

        t0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=workers) as ex:
            scores = list(ex.map(play, fleets))
        for t, sc in zip(fleets, scores):
            if sc is not None:
                note(f"fleet {stage} {''.join(map(str, t))} tc {sc[0]} {sc[1]} {sc[2]} "
                     f"({days} days, {per_day:.2f}s/day, {tpf} threads)")
        note(f"fleet {stage}: {len(fleets)} fleets in {time.perf_counter() - t0:.1f}s")
        return [None if sc is None else (days, sc) for sc in scores]

    # rating = the best (days, (TC1, TC2, TC3)) of a fleet's replays; see the module docstring
    best: dict[tuple[int, ...], tuple[int, tuple[int, int, int]]] = {}

    def keep(fleets, scores):
        for t, sc in zip(fleets, scores or []):
            if sc is not None and (t not in best or sc > best[t]):
                best[t] = sc

    def leaders():
        return sorted(best, key=lambda t: best[t], reverse=True)

    now = time.perf_counter()
    keep(pool, round_of(pool, now + FAST_SHARE * (end - now), DAY_MAX, seed, "fast"))
    if not best:
        return out
    out.update(types=list(leaders()[0]), stage="fast")
    # final round: the two leading fleets and the best fleet of the runner-up refueler count
    lead = leaders()
    final = lead[:2] + [next((t for t in lead if sum(t) != sum(lead[0])), lead[0])]
    final = list(dict.fromkeys(final))
    if len(final) >= 2:
        s2 = round_of(final, end, DAY_MAX2, seed + 7919, "final")
        if s2 is not None:
            keep(final, s2)
            out.update(types=list(leaders()[0]), stage="final")
    out["fleets"] = [(list(t), list(best[t][1])) for t in leaders()]
    note(f"fleet pick {''.join(map(str, out['types']))} by {out['stage']} "
         f"(core pick {''.join(map(str, res['types']))}, {len(pool)} fleets, {time.perf_counter() - start:.1f}s)")
    return out


# ---- FLEET2 -------------------------------------------------------------------------------------------------------

def candidates(n: int, exact: int | None = None) -> list[tuple[int, ...]]:
    """Every fleet with at most n/2 refuelers (exactly `exact` if given), by refueler count, then positions."""
    out = []
    for k in ([exact] if exact is not None else range(n // 2 + 1)):
        for pos in itertools.combinations(range(n), k):
            out.append(tuple(1 if i in pos else 0 for i in range(n)))
    return out


def round2_pick(ranked: list[tuple[int, ...]], k: int = K2) -> list[tuple[int, ...]]:
    """At most k fleets from the sieve's ranking (best first): the best 3 of the leader's refueler count, the best 3
    with one refueler fewer, the best 2 with one more, then the best of the rest."""
    lead = sum(ranked[0])
    out: list[tuple[int, ...]] = []
    for count, m in ((lead, 3), (lead - 1, 3), (lead + 1, 2)):
        out += [t for t in ranked if sum(t) == count][:m]
    out += [t for t in ranked if t not in out]
    return out[:k]


def finalists(ranked: list[tuple[int, ...]], k: int = K3) -> list[tuple[int, ...]]:
    """The best k - 1 fleets, the best fleet with fewer refuelers than the leader, then the next best up to k."""
    out = list(ranked[:k - 1])
    fewer = next((t for t in ranked if sum(t) < sum(ranked[0])), None)
    if fewer is not None and fewer not in out:
        out.append(fewer)
    out += [t for t in ranked if t not in out]
    return out[:k]


def decide(means: dict[tuple[int, ...], tuple[float, float, float]], delta: float) -> tuple[int, ...]:
    """The best mean by the match rule; then, while the best fleet with fewer refuelers has a mean TC1 no lower and
    a mean TC2 and TC3 both within the share `delta` of the current pick's, that fleet. TC3 counts too: when every
    fleet takes all brands, fewer refuelers can only win by servings, and a fleet that runs dry serves less."""
    order = sorted(means, key=lambda t: means[t], reverse=True)
    pick = order[0]
    while True:
        f = next((t for t in order if sum(t) < sum(pick)), None)
        if (f is None or means[f][0] < means[pick][0] or means[f][1] < (1.0 - delta) * means[pick][1]
                or means[f][2] < (1.0 - delta) * means[pick][2]):
            return pick
        pick = f


def _mean(scores: list) -> tuple[float, float, float] | None:
    ok = [s for s in scores if s is not None]
    if not ok:
        return None
    return tuple(sum(s[i] for s in ok) / len(ok) for i in range(3))


def _round_plan(jobs: int, until: float, day_max: float, threads: int, game_days: int):
    """(days, seconds per day) for `jobs` replays on `threads` workers ending by `until`; None if they do not fit."""
    workers = min(jobs, max(1, threads))
    waves = math.ceil(jobs / workers)
    left = 0.97 * (until - time.perf_counter()) - 0.1
    days = game_days
    per_day = min(day_max, left / (days * waves))
    if per_day < DAY_MIN:
        days = min(game_days, int(left / (DAY_MIN * waves)))
        per_day = DAY_MIN
    if days < min(MIN_DAYS, game_days):
        return None
    return days, per_day


def _choose_v2(game: Game, seconds: float, threads: int, seed: int, eng, types_mode: int, log) -> dict | None:
    """FLEET2 (module docstring). None when no round could play."""
    start = time.perf_counter()
    end = start + seconds - RESERVE
    n = len(game.agents)
    exact = types_mode - 10 if types_mode >= 10 else None
    delta = float(os.environ.get("HEXA4_FLEET_DELTA") or DELTA)
    world = dataclasses.replace(game, players=1)
    rounds: list[dict] = []

    def note(msg: str) -> None:
        if log is not None:
            log.write(msg + "\n")
            log.flush()

    def name(t) -> str:
        return "".join(map(str, t))

    pool = candidates(n, exact)
    if len(pool) == 1:
        return {"types": list(pool[0]), "score": None, "fleets": [], "stage": "only", "rounds": [], "delta": delta}

    def play_round(stage: str, fleets, seeds, until: float, day_max: float, plan=None):
        """{fleet: mean (TC1, TC2, TC3)} of `fleets` over `seeds` (same seeds for every fleet); None if none played."""
        jobs = [(t, s) for t in fleets for s in seeds]
        plan = plan or _round_plan(len(jobs), until, day_max, threads, game.days)
        if plan is None:
            note(f"fleet {stage}: no time ({until - time.perf_counter():.2f}s for {len(jobs)} replays)")
            return None
        days, per_day = plan
        workers = min(len(jobs), max(1, threads))
        tpf = max(1, threads // workers)

        def play(job):
            from . import offline   # offline imports this module
            types, s = job
            try:
                rep = offline.play(world, per_day - OVERHEAD + CORE_MARGIN, 0, tpf, s, fixed_types=list(types),
                                   engine=eng, quiet=True, deadline=end - 0.5 * per_day, days=days)
                return rep["c1"], rep["c2"], rep["c3"]
            except Exception as exc:   # a failed or late replay only drops this replay
                note(f"fleet {stage} {name(types)} seed {s} failed {type(exc).__name__}: {exc}")
                return None

        t0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=workers) as ex:
            res = list(ex.map(play, jobs))
        scores: dict[tuple[int, ...], list] = {}
        for (t, _), sc in zip(jobs, res):
            scores.setdefault(t, []).append(sc)
        means = {t: m for t, v in scores.items() if (m := _mean(v)) is not None}
        rounds.append({"stage": stage, "days": days, "per_day": round(per_day, 3), "seeds": list(seeds),
                       "scores": {name(t): [None if x is None else list(x) for x in v] for t, v in scores.items()}})
        for t in sorted(means, key=lambda t: means[t], reverse=True):
            m = means[t]
            note(f"fleet {stage} {name(t)} tc {m[0]:.2f} {m[1]:.2f} {m[2]:.2f} "
                 f"({days} days, {per_day:.2f}s/day, {len(seeds)} seeds, {tpf} threads)")
        note(f"fleet {stage}: {len(fleets)} fleets x {len(seeds)} seeds in {time.perf_counter() - t0:.1f}s")
        return means or None

    def ranked(means):
        return sorted(means, key=lambda t: means[t], reverse=True)

    means, stage = None, None
    if len(pool) > K2:
        until = time.perf_counter() + SIEVE_SHARE * (end - time.perf_counter())
        while True:   # too many candidates for the sieve: drop the largest refueler count (keep 0 and 1)
            plan = _round_plan(len(pool), until, SIEVE_DAY, threads, game.days)
            top = max(map(sum, pool))
            if plan is not None or exact is not None or top <= 1:
                break
            pool = [t for t in pool if sum(t) < top]
        if len(pool) > K2:
            m = play_round("sieve", pool, [seed], until, SIEVE_DAY, plan)
            if m is None:
                return None
            means, stage = m, "sieve"
            pool = round2_pick(ranked(m), K2)
    if len(pool) > K3:
        now = time.perf_counter()
        until = now + R2_SHARE * (end - now)
        k = max(2, threads // len(pool))
        if _round_plan(k * len(pool), until, R2_DAY, threads, game.days) is None:
            k = 1   # few threads or little time: one seed rather than no round 2
        seeds = [seed + 1000 * (j + 1) for j in range(k)]
        m = play_round("r2", pool, seeds, until, R2_DAY)
        if m is not None:
            means, stage = m, "r2"
            pool = finalists(ranked(m), K3)
    if len(pool) <= K3:
        seeds = [seed + 7919 + 1000 * j for j in range(max(2, threads // len(pool)))]
        m = play_round("r3", pool, seeds, end, math.inf)
        if m is not None:
            means, stage = m, "r3"
    if means is None:
        return None
    pick = decide(means, delta)
    order = ranked(means)
    note(f"fleet pick {name(pick)} by {stage} (FLEET2, delta {delta}, leader {name(order[0])}, "
         f"{len(candidates(n, exact))} candidates, {time.perf_counter() - start:.1f}s)")
    return {"types": list(pick), "score": None, "fleets": [(list(t), list(means[t])) for t in order],
            "stage": stage, "rounds": rounds, "delta": delta}


# ---- FLEET3 -------------------------------------------------------------------------------------------------------

def grow(base: tuple[int, ...]) -> list[tuple[int, ...]]:
    """`base` with one more refueler, in every way."""
    n = len(base)
    return [tuple(1 if (j == i or base[j]) else 0 for j in range(n)) for i in range(n) if not base[i]]


def _fit(fleets: int, until: float, days: int, threads: int, q_min: float, k_max: int, day_min: float):
    """(seeds, seconds per day, threads per replay) for `fleets` fleets ending by `until`: as many seeds (at most
    k_max) as keep q_min CPU seconds per replayed day; None when one seed does not fit day_min seconds per day."""
    avail = 0.95 * (until - time.perf_counter()) - 0.2
    if avail <= 0 or fleets <= 0:
        return None

    def plan(k):
        jobs = fleets * k
        tpf, waves = (max(1, round(threads / jobs)), 1) if jobs <= threads else (1, math.ceil(jobs / threads))
        return k, avail / (days * waves), tpf

    for k in range(max(1, k_max), 0, -1):   # the most seeds that keep day_min seconds and q_min CPU seconds per day
        _, per_day, tpf = plan(k)
        if per_day >= day_min and (q_min <= 0 or tpf * per_day >= q_min):
            return plan(k)
    k, per_day, tpf = plan(1)
    return (k, per_day, tpf) if per_day >= day_min else None


def _choose_v3(game: Game, seconds: float, threads: int, seed: int, eng, arm: str, log) -> dict | None:
    """FLEET3 (module docstring). None when no round could play."""
    if arm not in FLEET3_ARMS:
        raise ValueError(f"HEXA4_FLEET3 must be one of {FLEET3_ARMS}, not {arm!r}")
    start = time.perf_counter()
    end = start + seconds - RESERVE
    budget = end - start
    n = len(game.agents)
    rmax = n // 2
    delta = float(os.environ.get("HEXA4_FLEET_DELTA") or DELTA3)
    world = dataclasses.replace(game, players=1)
    zero = tuple([0] * n)
    rounds: list[dict] = []

    def note(msg: str) -> None:
        if log is not None:
            log.write(msg + "\n")
            log.flush()

    def name(t) -> str:
        return "".join(map(str, t))

    def ranked(means):
        return sorted(means, key=lambda t: means[t], reverse=True)

    def play_round(stage: str, fleets, seeds, days: int, per_day: float, tpf: int):
        """{fleet: mean (TC1, TC2, TC3)} over `seeds` (the same for every fleet); None if no replay played."""
        jobs = [(t, s) for t in fleets for s in seeds]
        workers = len(jobs) if len(jobs) <= threads else threads

        def play(job):
            from . import offline   # offline imports this module
            types, s = job
            try:
                rep = offline.play(world, per_day - OVERHEAD + CORE_MARGIN, 0, tpf, s, fixed_types=list(types),
                                   engine=eng, quiet=True, deadline=end - 0.5 * per_day, days=days)
                return rep["c1"], rep["c2"], rep["c3"]
            except Exception as exc:   # a failed or late replay only drops this replay
                note(f"fleet {stage} {name(types)} seed {s} failed {type(exc).__name__}: {exc}")
                return None

        t0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=workers) as ex:
            res = list(ex.map(play, jobs))
        scores: dict[tuple[int, ...], list] = {}
        for (t, _), sc in zip(jobs, res):
            scores.setdefault(t, []).append(sc)
        means = {t: m for t, v in scores.items() if (m := _mean(v)) is not None}
        rounds.append({"stage": stage, "days": days, "per_day": round(per_day, 3), "threads": tpf, "seeds": list(seeds),
                       "scores": {name(t): [None if x is None else list(x) for x in v] for t, v in scores.items()}})
        for t in ranked(means):
            m = means[t]
            note(f"fleet {stage} {name(t)} tc {m[0]:.2f} {m[1]:.2f} {m[2]:.2f} "
                 f"({days} days, {per_day:.2f}s/day, {len(seeds)} seeds, {tpf} threads)")
        note(f"fleet {stage}: {len(fleets)} fleets x {len(seeds)} seeds in {time.perf_counter() - t0:.1f}s")
        return means or None

    def whole_round(stage: str, fleets, until: float, seed_base: int):
        fleets = list(dict.fromkeys(fleets))
        fit = _fit(len(fleets), until, game.days, threads, Q_FINAL, K_MAX, DAY_MIN)
        if fit is None:
            note(f"fleet {stage}: no time ({until - time.perf_counter():.2f}s for {len(fleets)} fleets)")
            return None
        k, per_day, tpf = fit
        return play_round(stage, fleets, [seed_base + 1000 * j for j in range(k)], game.days, per_day, tpf)

    def filter_rank(kind: str, until: float) -> dict[int, list[tuple[int, ...]]] | None:
        """Each refueler count's fleets, best first (see the module docstring); None if nothing played."""
        days = min(3, game.days) if kind == "3n" else game.days
        q_min, day_min = (Q3, DAY_MIN) if kind == "3n" else (0.0, TL_DAY)
        now = time.perf_counter()
        cpu = threads * (0.95 * (until - now) - 0.2)
        cost = days * (q_min if kind == "3n" else TL_DAY)   # CPU seconds of one replay at the least effort
        m, tot = 0, 0.0
        for r in range(1, rmax + 1):
            tot += math.comb(n, r) * cost
            if tot <= (cpu if r == rmax else 0.5 * cpu):
                m = r
            else:
                break
        m = max(m, 1)

        def grown(r):   # most fleets a growth wave of r refuelers plays (two bases, one more refueler)
            return min(2 * (n - r + 1), math.comb(n, r))

        while True:   # the first wave does not fit at the least seconds per day: fewer counts in it
            wave = [t for t in candidates(n) if 1 <= sum(t) <= m]
            share = len(wave) / (len(wave) + sum(grown(r) for r in range(m + 1, rmax + 1)))
            fit = _fit(len(wave), now + (until - now) * share, days, threads, 0.0, 1, day_min)
            if fit is not None or m == 1:
                break
            m -= 1
        if fit is None:   # single refuelers only, with the whole filter time (larger counts are composed)
            fit = _fit(len(wave), until, days, threads, 0.0, 1, day_min)
        if fit is None:
            note(f"fleet filter-{kind}: no time")
            return None
        means = play_round(f"filter-{kind}", wave, [seed], days, fit[1], fit[2])
        if not means:
            return None
        rank = {0: [zero]}
        for r in range(1, m + 1):
            rank[r] = [t for t in ranked(means) if sum(t) == r]
        for r in range(m + 1, rmax + 1):
            base = rank.get(r - 1) or []
            if not base:
                break
            cand = list(dict.fromkeys(g for b in base[:2] for g in grow(b)))
            now = time.perf_counter()
            share = len(cand) / (len(cand) + sum(grown(q) for q in range(r + 1, rmax + 1)))
            fit = _fit(len(cand), now + (until - now) * share, days, threads, 0.0, 1, day_min)
            if fit is not None and (q_min <= 0 or fit[1] * fit[2] >= q_min / 2):
                mm = play_round(f"filter-{kind}-grow{r}", cand, [seed], days, fit[1], fit[2])
                if mm:
                    rank[r] = ranked(mm)
                    continue
            singles = [s.index(1) for s in rank.get(1, [])]
            extra = [i for i in singles if not base[0][i]][:2]
            rank[r] = [tuple(1 if (base[0][j] or j == i) else 0 for j in range(n)) for i in extra]
            note(f"fleet filter-{kind}: {r} refuelers composed from the best fleets below (no time to play them)")
        return rank

    stage, means, pick = None, None, None
    if arm in ("h1tl", "h13n"):
        rank = filter_rank(arm[2:], start + 0.35 * budget)
        if rank is None:
            return None
        finals = [zero] + [t for r in range(1, rmax + 1) for t in rank.get(r, [])[:2]]
        means = whole_round("final", finals, end, seed + 7919)
        if not means:
            return None
        pick, stage = decide(means, delta), "final"
    elif arm in ("h2tl", "h23n"):
        rank = filter_rank(arm[2:], start + 0.30 * budget)
        if rank is None:
            return None
        reps = [zero] + [rank[r][0] for r in range(1, rmax + 1) if rank.get(r)]
        m1 = whole_round("count", reps, start + 0.65 * budget, seed + 7919)
        if not m1:
            return None
        count = sum(decide(m1, delta))
        pool = rank.get(count, [zero])[:H2_K] if count > 0 else [zero]
        m2 = whole_round("place", pool, end, seed + 15837) if len(pool) > 1 else None
        if m2:
            means, stage = m2, "place"
            pick = ranked(m2)[0]
        else:
            means, stage = m1, "count"
            pick = decide(m1, delta)
    else:   # h3
        singles = [tuple(1 if j == i else 0 for j in range(n)) for i in range(n)]
        score: dict[tuple[int, ...], tuple[float, float, float]] = {}
        ma = whole_round("A", [zero] + singles, start + 0.40 * budget, seed + 7919)
        if not ma:
            return None
        score.update(ma)
        tops = {r: [t for t in ranked(ma) if sum(t) == r] for r in (0, 1)}
        if rmax >= 2 and tops[1]:
            mb = whole_round("B", grow(tops[1][0]), start + 0.60 * budget, seed + 9001)
            if mb:
                score.update(mb)
                tops[2] = ranked(mb)
                if rmax >= 3 and sum(decide({tops[1][0]: ma[tops[1][0]], tops[2][0]: mb[tops[2][0]]}, delta)) == 2:
                    mb2 = whole_round("B2", grow(tops[2][0]), start + 0.75 * budget, seed + 9101)
                    if mb2:
                        score.update(mb2)
                        tops[3] = ranked(mb2)
        tops = {r: v for r, v in tops.items() if v}
        lead = sum(decide({v[0]: score[v[0]] for v in tops.values()}, delta))
        finals = tops[lead][:2] + [tops[r][0] for r in (lead - 1, lead + 1) if r in tops]
        mc = whole_round("C", finals, end, seed + 15837)
        if mc:
            means, stage = mc, "C"
        else:
            means, stage = {v[0]: score[v[0]] for v in tops.values()}, "AB"
        pick = decide(means, delta)
    order = ranked(means)
    note(f"fleet pick {name(pick)} by {stage} (FLEET3 {arm}, delta {delta}, leader {name(order[0])}, "
         f"{time.perf_counter() - start:.1f}s)")
    return {"types": list(pick), "score": None, "fleets": [(list(t), list(means[t])) for t in order],
            "stage": stage, "rounds": rounds, "delta": delta, "arm": arm}
