"""Portable, plan-only builder/runner for the V5.5 native solver lanes."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
from typing import Any
from hexudon_cli.runner.process import ProcessFailure, run_process

from . import _beam_core as core

_ROOT = Path(__file__).resolve().parent
_CPP = _ROOT / "cpp"
_LOCK = threading.Lock()


def _cache_root() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) / "HEXUDON" / "lean-solver" if base else Path.home() / "AppData" / "Local" / "HEXUDON" / "lean-solver"
    else:
        base = os.environ.get("XDG_CACHE_HOME")
        root = Path(base) / "hexudon" / "lean-solver" if base else Path.home() / ".cache" / "hexudon" / "lean-solver"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _compiler() -> str:
    for name in ("g++", "clang++"):
        path = shutil.which(name)
        if path:
            return path
    raise RuntimeError("A C++20 compiler (g++ or clang++) is required for the V5.5 native portfolio")


def _mobile_include(compiler: str) -> Path:
    candidates = [Path(value) for value in os.environ.get("HEXUDON_CPP_INCLUDE", "").split(os.pathsep) if value]
    for prefix in (os.environ.get("CONDA_PREFIX"), sys.base_prefix, sys.prefix):
        if prefix:
            candidates.extend((Path(prefix) / "Library" / "include", Path(prefix) / "include"))
    try:
        candidates.append(Path(compiler).resolve().parent.parent / "include")
    except OSError:
        pass
    for candidate in candidates:
        if (candidate / "nlohmann" / "json.hpp").is_file():
            return candidate.resolve()
    raise RuntimeError("Windows Mobile solver builds need nlohmann/json.hpp; set HEXUDON_CPP_INCLUDE to its include root")


def _sources(lane: str) -> list[Path]:
    if lane == "route_service":
        return [_CPP / "route" / "strategy_main.cpp", _CPP / "route" / "strategies" / "route_service.cpp",
                *sorted((_CPP / "route" / "common").glob("*.hpp"))]
    if lane in {"mobile_progress", "mobile_service"}:
        shared = _CPP / "external" / "_shared"
        return [_CPP / "external" / lane / "main.cpp", *sorted(shared.glob("*.hpp")),
                shared / "portable_json_c.hpp", _CPP / "external" / "_vendor" / "json-c" / "json.h"]
    if lane == "beam_refuel":
        return [_CPP / "route" / "strategy_main.cpp", _CPP / "route" / "strategies" / "beam_refuel.cpp",
                *sorted((_CPP / "route" / "common").glob("*.hpp"))]
    raise ValueError(f"Unknown native solver lane: {lane}")


def _digest(lane: str, compiler: str, sources: list[Path]) -> str:
    h = hashlib.sha256((lane + "\0" + sys.platform + "\0" + compiler).encode())
    for source in sources:
        if "*" in str(source):
            for item in sorted(source.parent.glob(source.name)):
                h.update(item.name.encode())
                h.update(item.read_bytes())
        else:
            h.update(source.relative_to(_ROOT).as_posix().encode())
            h.update(source.read_bytes())
    return h.hexdigest()[:24]


def ensure_binary(lane: str, timeout: float) -> Path:
    compiler = _compiler()
    sources = _sources(lane)
    key = _digest(lane, compiler, sources)
    suffix = ".exe" if os.name == "nt" else ""
    target = _cache_root() / f"{lane}-{key}{suffix}"
    if target.is_file():
        return target
    if timeout <= 0:
        raise TimeoutError("Solver budget exhausted before native build")
    if not _LOCK.acquire(timeout=max(0.0, timeout)):
        raise TimeoutError("Timed out waiting for another native solver build")
    try:
        if target.is_file():
            return target
        build_dir = Path(tempfile.mkdtemp(prefix=f"{lane}-", dir=target.parent))
        temporary = build_dir / target.name
        try:
            if lane == "route_service":
                command = [compiler, "-std=c++20", "-O2", "-pipe", "-I", str(_CPP / "route"),
                           str(_CPP / "route" / "strategy_main.cpp"), str(_CPP / "route" / "strategies" / "route_service.cpp"),
                           "-o", str(temporary)]
            elif lane == "beam_refuel":
                command = [compiler, "-std=c++20", "-O2", "-pipe", "-I", str(_CPP / "route"),
                           str(_CPP / "route" / "strategy_main.cpp"), str(_CPP / "route" / "strategies" / "beam_refuel.cpp"),
                           "-o", str(temporary)]
            else:
                src = _CPP / "external" / lane / "main.cpp"
                common = _CPP / "external" / "_shared"
                command = [compiler, "-std=c++20", "-O3", "-pipe", "-DHX_PORTABLE_OFFLINE",
                           "-I" + str(_CPP / "external" / "_vendor"), "-I" + str(common)]
                if os.name == "nt":
                    command.extend(("-I" + str(_mobile_include(compiler)), "-static-libgcc", "-static-libstdc++"))
                else:
                    # Native Linux sources use the system libcurl/json-c parser unless Windows/offline is set.
                    command.remove("-DHX_PORTABLE_OFFLINE")
                    command.extend((str(src), "-lcurl", "-ljson-c", "-o", str(temporary)))
                if os.name == "nt":
                    command.extend((str(src), "-o", str(temporary)))
            try:
                code, stdout, stderr = run_process(command, cwd=_ROOT, env=None, input_bytes=b"",
                                                   timeout=max(0.1, timeout), stdout_limit=3000,
                                                   stderr_limit=3000)
            except ProcessFailure as exc:
                raise TimeoutError(f"Native solver build {exc.kind}") from exc
            if code != 0 or not temporary.is_file():
                diagnostic = (stderr or stdout).decode("utf-8", "replace")
                raise RuntimeError("Native solver build failed: " + diagnostic[-3000:])
            try:
                os.replace(temporary, target)
            except OSError:
                if not target.is_file():
                    raise
            if os.name != "nt":
                target.chmod(0o700)
            return target
        finally:
            shutil.rmtree(build_dir, ignore_errors=True)
    finally:
        _LOCK.release()


def route_input(board: Any, day: Any, existing: set[int], *, candidate_k: int, rounds: int,
                budget_ms: int, stock_reservation: int = 0) -> str:
    status_code = {"smooth": 0, "congested": 1, "jammed": 2}
    road = [-1] * len(board.cells)
    for position, status in day.road_state.items():
        road[int(position)] = status_code[status]
    lines = ["HEXUDON_SOLVER_INPUT_V1",
             " ".join(map(str, [board.height, board.width, board.fuel_limit, day.step_limit, day.day,
                                len(day.positions), len(board.spots), len(existing), 250, candidate_k, rounds])),
             " ".join(map(str, board.cells)), " ".join(map(str, road)),
             " ".join(map(str, day.positions)), " ".join(map(str, day.fuels)),
             " ".join(map(str, day.types)), " ".join(map(str, sorted(existing))) if existing else ""]
    lines.extend(f"{spot.brand} {spot.pos} {spot.stocks}" for spot in board.spots)
    lines.append("META_V3 " + " ".join(map(str, [budget_ms, getattr(board, "players", 1),
                                                  getattr(board, "busy_threshold", 1) or 1,
                                                  getattr(board, "jammed_threshold", 2) or 2,
                                                  len(board.day_steps), *board.day_steps, stock_reservation])))
    return "\n".join(lines) + "\n"


def run_route(lane: str, input_text: str, timeout: float, *, budget_ms: int,
              setup_timeout: float) -> dict[str, Any]:
    binary = ensure_binary(lane, setup_timeout)
    with tempfile.TemporaryDirectory(prefix="hexudon-solver-") as work_name:
        work = Path(work_name)
        inp = work / "input.txt"
        inp.write_text(input_text, encoding="utf-8")
        try:
            code, stdout, stderr = run_process([str(binary), "--input", str(inp)], cwd=work, env=None,
                                               input_bytes=b"", timeout=max(0.1, timeout),
                                               stdout_limit=4 * 1024 * 1024, stderr_limit=3000)
        except ProcessFailure as exc:
            raise TimeoutError(f"Native route solver {exc.kind}") from exc
        if code:
            raise RuntimeError("Native route solver failed: " + stderr.decode("utf-8", "replace")[-1500:])
        try:
            import json
            result = json.loads(stdout.decode("utf-8").strip().splitlines()[-1])
        except (ValueError, IndexError) as exc:
            raise RuntimeError("Native route solver returned invalid JSON") from exc
        if not isinstance(result, dict) or not isinstance(result.get("actions"), list):
            raise RuntimeError("Native route solver output has no actions")
        return result


def run_mobile(lane: str, config: dict[str, Any], day_doc: dict[str, Any], history: dict[str, Any],
               timeout: float, incumbent: list[list[int]] | None, *, budget_ms: int,
               setup_timeout: float) -> dict[str, Any]:
    import json
    binary = ensure_binary(lane, setup_timeout)
    with tempfile.TemporaryDirectory(prefix="hexudon-solver-") as work_name:
        work = Path(work_name)
        paths = {name: work / f"{name}.json" for name in ("config", "day", "history", "out")}
        for name, value in (("config", config), ("day", day_doc), ("history", history)):
            paths[name].write_text(json.dumps(value, separators=(",", ":")), encoding="utf-8")
        command = [str(binary), "plan", "--config", str(paths["config"]), "--day", str(paths["day"]),
                   "--history", str(paths["history"]), "--seconds",
                   f"{(0.95 if lane == 'mobile_service' else 0.85) * min(4.0, budget_ms / 1400.0):.3f}",
                   "--tanker-plans", "1" if lane == "mobile_progress" else "2",
                   "--route-beam", "10" if lane == "mobile_progress" else "12",
                   "--repair-seconds", "0", "--grasp-seconds", "0", "--dense-seconds", "0",
                   "--out", str(paths["out"])]
        if incumbent is not None:
            incumbent_path = work / "incumbent.json"
            incumbent_path.write_text(json.dumps({"actions": incumbent}, separators=(",", ":")), encoding="utf-8")
            command.extend(("--incumbent", str(incumbent_path)))
        try:
            code, stdout, stderr = run_process(command, cwd=work, env=None, input_bytes=b"",
                                               timeout=max(0.1, timeout), stdout_limit=4 * 1024 * 1024,
                                               stderr_limit=3000)
        except ProcessFailure as exc:
            raise TimeoutError(f"Native mobile solver {exc.kind}") from exc
        if code or not paths["out"].is_file():
            diagnostic = (stderr or stdout).decode("utf-8", "replace")
            raise RuntimeError("Native mobile solver failed: " + diagnostic[-1500:])
        result = json.loads(paths["out"].read_text(encoding="utf-8"))
        if not isinstance(result, dict) or not isinstance(result.get("actions"), list):
            raise RuntimeError("Native mobile solver output has no actions")
        return result
