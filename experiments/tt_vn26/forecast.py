"""Offline opponent traffic forecast from the current dawn observations."""

from __future__ import annotations

from collections import Counter
from contextlib import suppress
from dataclasses import replace
from hashlib import sha256
import json
import math
from pathlib import Path
import random
from tempfile import NamedTemporaryFile
import time

from hexa import solver
from hexa.game import Game
from hexa.traffic import others_scenario


ENGINE = replace(solver.get_engine("hexa4u"), day_window=1)
MAX_WALL = 1.00
SEARCH_SECONDS = 0.20
JOB_WALL = 0.24
MAX_TEAMS = 4
TODAY_WEIGHT = 0.95


def _opponents(game, day_data):
    flat = day_data.get("others")
    n = len(day_data.get("agents") or game.agents)
    if n <= 0 or not isinstance(flat, list) or len(flat) != n * (game.players - 1):
        return None
    if any(
        not isinstance(a, dict)
        or type(a.get("pos")) is not int
        or not 0 <= a["pos"] < game.n_cells
        or game.cells[a["pos"]] == 3
        or type(a.get("kind")) is not int
        or a["kind"] not in (0, 1)
        for a in flat
    ):
        return None
    return [flat[i:i + n] for i in range(0, len(flat), n)]


def _project(game, day, statuses, index, agents, deadline):
    positions = [a["pos"] for a in agents]
    kinds = [a["kind"] for a in agents]
    fuels = [0 if kind else game.fuel_limit for kind in kinds]
    query = solver.build_input(
        game, mode=0, day=day, types=kinds, positions=positions, fuels=fuels,
        statuses=statuses, our_prev={}, others=[{}], history_brands=set(),
        threads=1, seconds=SEARCH_SECONDS, seed=100 * (day + 1) + 10 * index, engine=ENGINE,
    )
    timeout = min(JOB_WALL, deadline - time.monotonic() - 0.015)
    if timeout <= 0:
        return None, False
    try:
        plan = solver.run(query, len(agents), timeout=timeout, engine=ENGINE)
        return game.server_stays(positions, plan["actions"], statuses, game.day_steps[day]), bool(plan["cut"])
    except (RuntimeError, OSError, IndexError):
        return None, False


def _read_prediction(folder, day):
    if day < 0:
        return None
    try:
        result = json.loads((folder / f"day-{day}.json").read_text(encoding="utf-8"))
        counts = {int(c): float(v) for c, v in result.items()}
        if all(math.isfinite(v) and v >= 0 for v in counts.values()):
            return counts
    except (AttributeError, OSError, TypeError, ValueError, OverflowError):
        pass
    return None


def _write_prediction(folder, day, counts):
    tmp = None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=folder, delete=False) as f:
            tmp = Path(f.name)
            json.dump(counts, f, separators=(",", ":"))
        tmp.replace(folder / f"day-{day}.json")
        return True
    except OSError:
        if tmp is not None:
            with suppress(OSError):
                tmp.unlink(missing_ok=True)
        return False


def _fit_previous(game, day, statuses, prev1, prev2, yesterday, older):
    if day == 0:
        return {}
    # Fit the two-day total to the status interval, then keep yesterday's share.
    limits = (0.0, game.players * game.busy, game.players * game.jammed, math.inf)
    fitted = {}
    for cell in game.roads:
        level = statuses.get(cell, 0)
        ours = prev1.get(cell, 0.0) + prev2.get(cell, 0.0)
        recent = yesterday.get(cell, 0.0)
        old = older.get(cell, 0.0)
        total = recent + old
        share = recent / total if total else 1.0 / min(day, 2)
        both = max(0.0, min(limits[level + 1] - 1e-6 - ours, max(total, limits[level] - ours)))
        if both and share:
            fitted[cell] = both * share
    return fitted


def forecast(game: Game, day: int, day_data: dict, statuses: dict[int, int],
             prev1: dict[int, float], prev2: dict[int, float], state_dir: Path,
             game_id: str, deadline: float) -> tuple[dict[int, float], dict[int, float], dict]:
    """Return the opponents' estimated road stays for yesterday and today."""
    started = time.monotonic()
    cutoff = min(deadline, started + MAX_WALL)
    diagnostics = {"source": "original", "opponents": game.players - 1, "sampled": 0,
                   "projected": 0, "failed": 0, "cut": 0}

    def fallback(reason):
        o0, o1 = others_scenario(game, day, statuses, prev1, prev2, 2, 1000 + day)
        diagnostics.update(reason=reason, seconds=round(time.monotonic() - started, 4))
        return o0, o1, diagnostics

    if game.players <= 1 or not game.roads:
        diagnostics.update(source="none", seconds=round(time.monotonic() - started, 4))
        return {}, {}, diagnostics
    opponents = _opponents(game, day_data)
    if not opponents:
        return fallback("opponent_observations")
    if not ENGINE.bin.is_file():
        return fallback("missing_binary")
    if cutoff - time.monotonic() < SEARCH_SECONDS + 0.02:
        return fallback("deadline")

    # Keep the same sample across days because the flat host order is stable.
    sample = random.Random(20261214).sample(range(len(opponents)), min(MAX_TEAMS, len(opponents)))
    diagnostics["sampled"] = len(sample)
    counts = Counter()
    for i in sample:
        if cutoff - time.monotonic() < SEARCH_SECONDS + 0.02:
            break
        stays, cut = _project(game, day, statuses, i, opponents[i], cutoff)
        diagnostics["cut"] += int(cut)
        if stays is None:
            diagnostics["failed"] += 1
        else:
            counts.update(stays)
            diagnostics["projected"] += 1
    diagnostics["skipped"] = len(sample) - diagnostics["projected"] - diagnostics["failed"]
    if not diagnostics["projected"]:
        return fallback("projection")

    scale = len(opponents) / diagnostics["projected"]
    raw = {cell: ticks * scale for cell, ticks in counts.items()}
    namespace = sha256(str(game_id).encode("utf-8")).hexdigest()
    folder = Path(state_dir) / "forecast-v1" / namespace
    yesterday = _read_prediction(folder, day - 1)
    older = _read_prediction(folder, day - 2)
    diagnostics["prior_days"] = int(yesterday is not None) + int(older is not None)
    if day >= 1 and (yesterday is None or (day >= 2 and older is None)):
        baseline_prev = others_scenario(game, day, statuses, prev1, prev2, 1, 1000 + day)[0]
        if yesterday is None:
            yesterday = baseline_prev
        if day >= 2 and older is None:
            older = baseline_prev
    o0 = _fit_previous(game, day, statuses, prev1, prev2, yesterday or {}, older or {})
    o1 = {cell: ticks * TODAY_WEIGHT for cell, ticks in raw.items()}
    diagnostics.update(source="hexa", saved=_write_prediction(folder, day, raw),
                       seconds=round(time.monotonic() - started, 4))
    return o0, o1, diagnostics
