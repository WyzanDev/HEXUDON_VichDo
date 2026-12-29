"""Time-bounded input and offline replay subprocess entrypoint."""
from __future__ import annotations

import argparse
import json
import stat
import sys
from pathlib import Path
from typing import Any

from ..contracts import strict_loads
from ..errors import CliError
from ..replay import validate

_PLAN_LIMIT = 8 * 1024 * 1024
_SNAPSHOT_LIMIT = 80 * 1024 * 1024


def _depth(value: Any, limit: int) -> None:
    stack = [(value, 1)]
    while stack:
        item, level = stack.pop()
        if level > limit:
            raise CliError("JSON_TOO_DEEP", "JSON nesting exceeds the supported limit", 2)
        if isinstance(item, dict):
            stack.extend((child, level + 1) for child in item.values())
        elif isinstance(item, list):
            stack.extend((child, level + 1) for child in item)


def _read_json(path: str, limit: int, depth: int) -> Any:
    if path == "-":
        raw = sys.stdin.buffer.read(limit + 1)
    else:
        target = Path(path)
        try:
            info = target.stat()
            if not stat.S_ISREG(info.st_mode):
                raise CliError("UNSAFE_INPUT", "Input must be a regular file or standard input", 2)
            if info.st_size > limit:
                raise CliError("INPUT_TOO_LARGE", "JSON input exceeds the size limit", 2)
            with target.open("rb") as stream:
                raw = stream.read(limit + 1)
        except CliError:
            raise
        except OSError as exc:
            raise CliError("INPUT_READ_FAILED", "Could not read JSON input", 2,
                           {"reason": str(exc)}) from exc
    if len(raw) > limit:
        raise CliError("INPUT_TOO_LARGE", "JSON input exceeds the size limit", 2)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError as exc:
        raise CliError("INPUT_ENCODING_INVALID", "Input must use UTF-8 encoding", 2) from exc
    value = strict_loads(text)
    _depth(value, depth)
    return value


def _read_request() -> dict[str, Any]:
    request_limit = _SNAPSHOT_LIMIT + _PLAN_LIMIT + 1024
    raw = sys.stdin.buffer.read(request_limit + 1)
    if len(raw) > request_limit:
        raise CliError("INPUT_TOO_LARGE", "Worker request exceeds the size limit", 2)
    value = strict_loads(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise CliError("INVALID_WORKER_REQUEST", "Worker request must be an object", 2)
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--op", choices=("load-plan", "load-snapshot", "replay-files", "replay-values"), required=True)
    parser.add_argument("--plan")
    parser.add_argument("--snapshot")
    args = parser.parse_args(argv)
    try:
        if args.op == "load-plan":
            result = _read_json(args.plan, _PLAN_LIMIT, 32)
        elif args.op == "load-snapshot":
            result = _read_json(args.snapshot, _SNAPSHOT_LIMIT, 64)
        elif args.op == "replay-files":
            plan = _read_json(args.plan, _PLAN_LIMIT, 32)
            snapshot = _read_json(args.snapshot, _SNAPSHOT_LIMIT, 64)
            result = validate(plan, snapshot)
        else:
            request = _read_request()
            result = validate(request.get("plan"), request.get("snapshot"))
        payload = {"ok": True, "data": result}
        code = 0
    except CliError as exc:
        payload = {"ok": False, "error": {
            "code": exc.code, "message": exc.message, "exit_code": exc.exit_code,
            "details": exc.details,
        }}
        code = exc.exit_code
    except Exception:
        payload = {"ok": False, "error": {
            "code": "WORKER_FAILURE", "message": "Offline validation worker failed",
            "exit_code": 8, "details": {},
        }}
        code = 8
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
