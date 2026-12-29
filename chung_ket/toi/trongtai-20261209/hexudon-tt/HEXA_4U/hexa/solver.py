"""Bridge to the C++ core: build its text input, run it, parse its result.

Several engines share this bridge and the drivers (offline / play / host_solver):

* ``hexa``  - core `hexa/core/hexa.cpp`; day search on a 3-day window weighted
  4:1:1, agent types on a 3-day window weighted 2:1:1.
* ``hexa2`` - core `hexa2/core/hexa2.cpp`; day search on a 2-day window weighted
  5:1, agent types on a 3-day window weighted 1:1:1.
* ``hexa3`` - core `hexa3/core/hexa3.cpp` (HEXA2 + two-phase day search, park on
  a spot at day end, refueler rules, value of the fuel state the window leaves);
  same windows and weights as ``hexa2``, plus a ``final`` input line.
* ``hexa4`` - core `hexa4/core/hexa4.cpp` (the HEXA3 core, `HEXA4_*` switches); agent types are chosen by
  replaying the leading fleets through the whole game (`hexa/fleet.py`).
* ``hexa4u`` - HEXA4U, a copy of the stable HEXA4 (`hexa4u/core/hexa4u.cpp`, `HEXA4U_*` switches) with three of
  HEXA4's off-by-default options on (OPOLX, OPOLF, POSV); same windows, weights and type choice as ``hexa4``.
* ``hexa5`` - HEXA5, a copy of HEXA4U (`hexa5/core/hexa5.cpp`, `HEXA5_*` switches) whose agent types are chosen by
  FLEET3 h3 by default (`Engine.fleet`, `hexa/fleet.py`); days are played as by ``hexa4u`` plus FIBO3's FBUD (fuel
  for the whole match when the team has no refueler, `HEXA5_FBUD`).

`HEXA_ENGINE` picks the default engine; `HEXA_BIN` / `HEXA2_BIN` / `HEXA3_BIN` / `HEXA4_BIN` / `HEXA4U_BIN` /
`HEXA5_BIN` override the binary; `HEXA_DUMP_DIR` saves every core input there (for offline A/B tests).

The drivers give a core `GRACE` seconds (`HEXA_GRACE`, default 1.5) past its time limit; `run` then kills it.
The answer is always the last complete RESULT block of its output: HEXA4 prints its plan so far whenever the
search improves it and ends itself a little past the time limit (`HEXA4_ANYTIME`, `HEXA4_WATCHDOG`), so a core
cut short by its watchdog, a crash or the kill still answers with the best plan it had (`res["cut"]` says why).
"""
from __future__ import annotations

import itertools
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .game import Game

GRACE = float(os.environ.get("HEXA_GRACE") or 1.5)   # seconds past a core's time limit before `run` kills it
WATCHDOG_EXIT = 3                                    # exit code of HEXA4's own watchdog (HEXA4_WATCHDOG)

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
EXE = ".exe" if os.name == "nt" else ""

DAY_W0 = 4     # hexa day search: weight of the submitted day i against 1 for days i+1, i+2
TYPES_W0 = 2   # hexa agent-type selection on the first window


def _hexa_weights(n: int, types_mode: bool, final: bool = False) -> list[int]:
    """HEXA_DAY_W0 / HEXA_TYPES_W0 override the day-i weight for experiments."""
    if types_mode:
        w0 = int(os.environ.get("HEXA_TYPES_W0") or TYPES_W0)
    else:
        w0 = int(os.environ.get("HEXA_DAY_W0") or DAY_W0)
    return [w0, 1, 1][:n] if n > 1 else [1]


def _hexa2_weights(n: int, types_mode: bool, final: bool = False) -> list[int]:
    """HEXA2_DAY_W0 overrides the day-i weight of the day search (experiments)."""
    w = [1, 1, 1] if types_mode else [int(os.environ.get("HEXA2_DAY_W0") or 5), 1]
    return w[:n] if n > 1 else [1]


def _hexa3_weights(n: int, types_mode: bool, final: bool = False, env: str = "HEXA3_FINAL_W0") -> list[int]:
    """`final`: the window reaches the last day of the game. HEXA3_FINAL_W0 sets day i's weight there."""
    if types_mode:
        w = [1, 1, 1]
    else:
        w = [int(os.environ.get(env) or 5) if final else 5, 1]
    return w[:n] if n > 1 else [1]


def _hexa4_weights(n: int, types_mode: bool, final: bool = False) -> list[int]:
    """HEXA3's windows and weights; HEXA4_FINAL_W0 sets day i's weight in the window that ends the game."""
    return _hexa3_weights(n, types_mode, final, "HEXA4_FINAL_W0")


def _hexa4u_weights(n: int, types_mode: bool, final: bool = False) -> list[int]:
    """HEXA4's windows and weights; HEXA4U_FINAL_W0 sets day i's weight in the window that ends the game."""
    return _hexa3_weights(n, types_mode, final, "HEXA4U_FINAL_W0")


def _hexa5_weights(n: int, types_mode: bool, final: bool = False) -> list[int]:
    """HEXA4U's windows and weights; HEXA5_FINAL_W0 sets day i's weight in the window that ends the game."""
    return _hexa3_weights(n, types_mode, final, "HEXA5_FINAL_W0")


@dataclass(frozen=True)
class Engine:
    name: str
    src: Path
    bin_env: str
    day_window: int
    types_window: int
    weights_fn: Callable[..., list[int]]   # (n, types_mode, final) -> weights
    whole_game_types: bool = False         # agent types: replay the leading fleets through the game (hexa/fleet.py)
    final_line: bool = False               # input ends with `final <window ends the game> <steps of the day after>`
    final_remain: bool = False             # ... and `<steps of all days after the window>` (HEXA4_FRONT)
    fleet: str = "1"                       # type choice method of hexa/fleet.py when HEXA4_FLEET is not set

    @property
    def bin(self) -> Path:
        env = os.environ.get(self.bin_env)
        return Path(env) if env else self.src.parent.parent / "bin" / f"{self.name}{EXE}"

    def window(self, types_mode: bool = False) -> int:
        return self.types_window if types_mode else self.day_window

    def weights(self, n: int, types_mode: bool = False, final: bool = False) -> list[int]:
        """Per-day weights of the window for criterion 2 (brands) and 3 (servings).

        `final`: the window ends on the last day of the game (HEXA and HEXA2 ignore it)."""
        return self.weights_fn(n, types_mode, final)

    @property
    def local(self) -> Path:
        """Per-engine folder for journals, host state and logs (never committed)."""
        return REPO / ".local" / self.name


ENGINES = {
    "hexa": Engine("hexa", ROOT / "core" / "hexa.cpp", "HEXA_BIN", 3, 3, _hexa_weights),
    # HEXA2_DAY_WINDOW overrides the day-search window (experiments)
    "hexa2": Engine("hexa2", REPO / "hexa2" / "core" / "hexa2.cpp", "HEXA2_BIN",
                    int(os.environ.get("HEXA2_DAY_WINDOW") or 2), 3, _hexa2_weights),
    "hexa3": Engine("hexa3", REPO / "hexa3" / "core" / "hexa3.cpp", "HEXA3_BIN", 2, 3, _hexa3_weights,
                    final_line=True),
    "hexa4": Engine("hexa4", REPO / "hexa4" / "core" / "hexa4.cpp", "HEXA4_BIN", 2, 3, _hexa4_weights,
                    whole_game_types=True, final_line=True, final_remain=True),
    "hexa4u": Engine("hexa4u", REPO / "hexa4u" / "core" / "hexa4u.cpp", "HEXA4U_BIN", 2, 3, _hexa4u_weights,
                     whole_game_types=True, final_line=True, final_remain=True),
    "hexa5": Engine("hexa5", REPO / "hexa5" / "core" / "hexa5.cpp", "HEXA5_BIN", 2, 3, _hexa5_weights,
                    whole_game_types=True, final_line=True, final_remain=True, fleet="3"),
}


def get_engine(name: str | Engine | None = None) -> Engine:
    if isinstance(name, Engine):
        return name
    return ENGINES[name or os.environ.get("HEXA_ENGINE") or "hexa"]


# Backwards-compatible names for the hexa engine.
SRC = ENGINES["hexa"].src
BIN = ENGINES["hexa"].bin
WINDOW = ENGINES["hexa"].day_window


def day_weights(n: int, *, types_mode: bool = False) -> list[int]:
    return ENGINES["hexa"].weights(n, types_mode)


def ensure_built(engine: str | Engine | None = None) -> Path:
    eng = get_engine(engine)
    exe = eng.bin
    if not exe.exists() or exe.stat().st_mtime < eng.src.stat().st_mtime:
        exe.parent.mkdir(parents=True, exist_ok=True)
        cmd = ["g++", "-O2", "-std=c++17", "-pthread", "-o", str(exe), str(eng.src)]
        if os.name == "nt":
            cmd.insert(4, "-static")
        subprocess.run(cmd, check=True)
    return exe


def build_input(game: Game, *, mode: int, day: int, types: list[int], positions: list[int], fuels: list[int],
                statuses: dict[int, int], our_prev: dict[int, float], others: list[dict[int, float]],
                history_brands: set[int], seconds: float, threads: int, seed: int,
                warm: list[list[int]] | None = None, engine: str | Engine | None = None) -> str:
    eng = get_engine(engine)
    types_mode = mode != 0
    n_window = min(eng.window(types_mode), game.days - day)
    steps = game.day_steps[day:day + n_window]
    out: list[str] = ["HEXA1", f"{mode} {threads} {seconds:.3f} {seed}", f"{game.height} {game.width}",
                      " ".join(map(str, game.cells)), str(len(game.spots))]
    out += [f"{s['brand']} {s['pos']} {s['stocks']}" for s in game.spots]
    out.append(f"{game.fuel_limit} {game.players} {game.busy} {game.jammed}")
    out.append(str(len(positions)))
    out += [" ".join(map(str, types)), " ".join(map(str, positions)), " ".join(map(str, fuels))]
    out.append(str(n_window)); out.append(" ".join(map(str, steps)))
    out.append(" ".join(map(str, eng.weights(n_window, types_mode, final=day + n_window >= game.days))))
    n = game.n_cells
    out.append(" ".join(str(statuses.get(c, 0)) for c in range(n)))
    out.append(" ".join(f"{our_prev.get(c, 0.0):g}" for c in range(n)))
    for k in range(n_window):
        o = others[k] if k < len(others) else {}
        out.append(" ".join(f"{o.get(c, 0.0):g}" for c in range(n)))
    out.append(" ".join([str(len(history_brands))] + [str(b) for b in sorted(history_brands)]))
    if warm:
        out.append(str(len(warm)))
        for w in warm:
            out.append(" ".join([str(len(w))] + [str(x) for x in w]))
    else:
        out.append("0")
    if eng.final_line:
        # leftover fuel at the window end (HEXA3_TFUEL): no value when the window ends the game, otherwise it is
        # judged against the length of the day after the window
        after = day + n_window
        line = f"final {int(after >= game.days)} {game.day_steps[after] if after < game.days else 0}"
        if eng.final_remain:
            line += f" {sum(game.day_steps[after:])}"
        out.append(line)
    return "\n".join(out) + "\n"


def parse_output(text: str, n_agents: int) -> dict:
    """The last complete RESULT ... END block of a core's output (a core cut short can leave part of a block after
    it)."""
    lines = [l.strip() for l in text.splitlines()]
    ends = [k for k, l in enumerate(lines) if l == "END"]
    start = max((k for k, l in enumerate(lines[:ends[-1]]) if l == "RESULT"), default=None) if ends else None
    if start is None:
        raise RuntimeError("solver produced no RESULT block")
    lines = lines[start:ends[-1] + 1]
    i = 1
    res: dict = {"days": []}
    while lines[i] != "actions":
        parts = lines[i].split()
        if parts[0] == "score":
            res.update(score=float(parts[1]), c1=int(parts[3]), c2=int(parts[5]), c3=float(parts[7]), minfuel=int(parts[9]))
        elif parts[0] == "types":
            res["types"] = [int(x) for x in parts[1:]]
        elif parts[0] == "day":
            res["days"].append({"brands": int(parts[3]), "servings": int(parts[5])})
        i += 1
    i += 1
    actions = []
    for _ in range(n_agents):
        actions.append([int(x) for x in lines[i].split()] if lines[i] else [])
        i += 1
    assert lines[i] == "routes"
    i += 1
    routes = []
    for _ in range(n_agents):
        parts = lines[i].split()
        routes.append([tuple(int(v) for v in x.split(":")) for x in parts[1:]])
        i += 1
    res["actions"] = actions
    res["routes"] = routes
    return res


_dump_seq = itertools.count()


def run(input_text: str, n_agents: int, timeout: float, log=None, engine: str | Engine | None = None) -> dict:
    """Runs the core on `input_text` and returns its last complete plan. A core still running after `timeout`
    seconds is killed; then, as after an error exit or HEXA4's watchdog, the last complete block it printed is the
    answer and `res["cut"]` says why (None after a normal exit). Raises RuntimeError when there is no block."""
    eng = get_engine(engine)
    exe = eng.bin if eng.bin.exists() else ensure_built(eng)
    dump = os.environ.get("HEXA_DUMP_DIR")
    if dump:
        Path(dump).mkdir(parents=True, exist_ok=True)
        (Path(dump) / f"{int(time.time() * 1000)}-{next(_dump_seq):03d}.txt").write_text(input_text, encoding="utf-8")
    t0 = time.time()
    proc = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True)
    try:
        out, err = proc.communicate(input_text, timeout=timeout)
        cut = None if proc.returncode == 0 else "watchdog" if proc.returncode == WATCHDOG_EXIT \
            else f"exit {proc.returncode}"
    except subprocess.TimeoutExpired:
        proc.kill()
        out, err = proc.communicate()   # whatever it printed before the kill
        cut = f"killed after {timeout:.1f}s"
    if log is not None:
        log.write(err)
        if cut:
            log.write(f"solver cut short ({cut})\n")
        log.flush()
    try:
        res = parse_output(out, n_agents)
    except Exception as exc:
        raise RuntimeError(f"solver {cut or 'finished'} without a complete plan: {err[-400:]}") from exc
    res["wall"] = time.time() - t0
    res["cut"] = cut
    return res


def warm_from_routes(routes: list[list[tuple[int, int]]]) -> list[list[int]]:
    """Yesterday's window tail (visits planned for its day >= 1) as today's warm start."""
    return [[pos for pos, d in r if d != 0] for r in routes]


if __name__ == "__main__":
    e = get_engine(sys.argv[1] if len(sys.argv) > 1 else None)
    ensure_built(e)
    print(e.bin, file=sys.stderr)
