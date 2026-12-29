"""Strict runner and solver manifest parsing."""
from __future__ import annotations

import math
import os
import stat
from pathlib import Path

from ..contracts import strict_loads, validate_plan
from ..errors import CliError


def _fail(code, message, exit_code=2):
    raise CliError(code, message, exit_code)


def _regular_file(path: Path, limit: int):
    try:
        info = path.lstat()
    except OSError:
        _fail("RUNNER_INPUT_INVALID", "Runner input file cannot be read")
    attributes = getattr(info, "st_file_attributes", 0)
    reparse = bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
    if stat.S_ISLNK(info.st_mode) or reparse or not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        _fail("RUNNER_INPUT_INVALID", "Runner input must be a regular file within its size limit")
    try:
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
    except OSError:
        _fail("RUNNER_INPUT_INVALID", "Runner input file cannot be read")
    if len(raw) > limit:
        _fail("RUNNER_INPUT_INVALID", "Runner input exceeds its size limit")
    try:
        return strict_loads(raw.decode("utf-8"))
    except (UnicodeError, CliError):
        _fail("RUNNER_INPUT_INVALID", "Runner input must be strict UTF-8 JSON")


def load_solver(path_value):
    try:
        path = Path(path_value).expanduser().absolute()
    except (OSError, RuntimeError, ValueError):
        _fail("SOLVER_MANIFEST_INVALID", "Solver manifest path is invalid")
    try:
        obj = _regular_file(path, 64 * 1024)
    except CliError:
        _fail("SOLVER_MANIFEST_INVALID", "Solver manifest must be a regular strict UTF-8 JSON file within its size limit")
    if not isinstance(obj, dict) or set(obj) - {"schema_version", "command", "cwd", "timeout_seconds"}:
        _fail("SOLVER_MANIFEST_INVALID", "Solver manifest has unknown or invalid fields")
    if obj.get("schema_version") != "hexudon.solver/v1":
        _fail("SOLVER_MANIFEST_INVALID", "Solver manifest schema_version is unsupported")
    command = obj.get("command")
    if not isinstance(command, list) or not command or any(not isinstance(x, str) or not x or "\x00" in x for x in command):
        _fail("SOLVER_MANIFEST_INVALID", "Solver command must be a non-empty argv array of strings")
    exe = command[0].casefold()
    if exe.endswith((".bat", ".cmd")):
        _fail("SOLVER_MANIFEST_INVALID", "Batch files are not supported as solver commands")
    cwd_value = obj.get("cwd", ".")
    if not isinstance(cwd_value, str) or "\x00" in cwd_value:
        _fail("SOLVER_MANIFEST_INVALID", "Solver cwd must be a path string")
    try:
        cwd = (path.parent / cwd_value).resolve() if not Path(cwd_value).is_absolute() else Path(cwd_value).resolve()
    except (OSError, RuntimeError):
        _fail("SOLVER_MANIFEST_INVALID", "Solver working directory is invalid")
    if not cwd.is_dir():
        _fail("SOLVER_MANIFEST_INVALID", "Solver working directory must exist")
    seconds = obj.get("timeout_seconds", 10)
    try:
        valid_timeout = (not isinstance(seconds, bool) and isinstance(seconds, (int, float))
                         and math.isfinite(float(seconds)) and 0 < seconds <= 300)
    except (OverflowError, ValueError):
        valid_timeout = False
    if not valid_timeout:
        _fail("SOLVER_MANIFEST_INVALID", "Solver timeout_seconds must be finite, greater than 0, and at most 300")
    executable = command[0]
    if os.sep in executable or (os.altsep and os.altsep in executable) or ("\\" in executable and os.name != "nt"):
        try:
            executable_path = Path(executable)
            if not executable_path.is_absolute():
                executable_path = path.parent / executable_path
            command = [str(executable_path.resolve()), *command[1:]]
        except (OSError, RuntimeError, ValueError):
            _fail("SOLVER_MANIFEST_INVALID", "Solver executable path is invalid")
    return {"path": path, "argv": command, "cwd": cwd, "timeout": float(seconds)}


def parse_solver_output(raw: bytes, *, game_id: str, day: int):
    try:
        text = raw.decode("utf-8")
        obj = strict_loads(text)
    except (UnicodeError, CliError):
        _fail("SOLVER_OUTPUT_INVALID", "Solver stdout must contain one strict UTF-8 JSON plan")
    if not isinstance(obj, dict) or set(obj) != {"game_id", "day", "actions"}:
        _fail("SOLVER_OUTPUT_INVALID", "Solver output must contain exactly game_id, day, and actions")
    if obj.get("game_id") != game_id or type(obj.get("day")) is not int or obj["day"] != day:
        _fail("SOLVER_OUTPUT_INVALID", "Solver output targets the wrong game or day")
    try:
        validate_plan(obj)
    except CliError:
        _fail("SOLVER_OUTPUT_INVALID", "Solver plan does not satisfy the raw plan contract")
    return obj
