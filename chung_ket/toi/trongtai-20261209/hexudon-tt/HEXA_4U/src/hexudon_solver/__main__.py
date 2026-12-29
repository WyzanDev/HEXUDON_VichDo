"""Read one runner envelope on stdin and emit one raw plan on stdout."""
from __future__ import annotations

import json
import sys

from . import SolverError, solve


def main() -> int:
    try:
        raw = sys.stdin.buffer.read(16 * 1024 * 1024 + 1)
        if len(raw) > 16 * 1024 * 1024:
            raise SolverError("Solver input exceeds 16 MiB")
        envelope = json.loads(raw.decode("utf-8"))
        if not isinstance(envelope, dict) or envelope.get("schema_version") != "hexudon.solver.input/v1":
            raise SolverError("Expected a hexudon.solver.input/v1 envelope")
        if set(envelope) != {"schema_version", "snapshot"}:
            raise SolverError("Solver input envelope contains unsupported fields")
        plan = solve(envelope["snapshot"])
        sys.stdout.write(json.dumps(plan, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")
        return 0
    except (UnicodeDecodeError, json.JSONDecodeError, SolverError, ValueError, RuntimeError) as exc:
        sys.stderr.write(f"hexudon_solver: {exc}\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
