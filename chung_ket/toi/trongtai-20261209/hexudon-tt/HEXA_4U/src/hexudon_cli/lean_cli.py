"""Small `hex` frontend for BTC practice workflows.

Legacy and advanced commands continue to be served by :mod:`hexudon_cli.cli`.
"""
from __future__ import annotations

import argparse
import json
import sys

from .errors import CliError


class _LeanParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise CliError("USAGE_ERROR", message, 2)


def _parser() -> argparse.ArgumentParser:
    parser = _LeanParser(prog="hex", description="HEXUDON practice CLI")
    parser.add_argument("--json", action="store_true", help="emit a stable JSON envelope")
    parser.add_argument("--config", help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="solve and submit a BTC practice game")
    run.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    run.add_argument("--config", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    run.add_argument("--game", required=True)
    run.add_argument("--target", required=True, help="saved profile name or base URL")
    run.add_argument("--solver", help="external solver manifest (default: hexudon_solver)")
    run.add_argument("--types", help="comma-separated team types, only used during selection")
    run.add_argument("--token-file", help="credential source required for an unprofiled URL")
    run.add_argument("--yes", action="store_true", help="confirm the complete run")
    run.add_argument("--timeout", type=float, default=15.0)
    run.add_argument("--run-timeout", type=float, default=3600.0)
    run.add_argument("--max-days", type=int, default=64)

    score = sub.add_parser("score", help="read the authenticated practice score")
    score.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    score.add_argument("--config", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    score.add_argument("--game", required=True)
    score.add_argument("--target", required=True)
    score.add_argument("--token-file", help="credential source required for an unprofiled URL")
    score.add_argument("--timeout", type=float, default=15.0)

    submit = sub.add_parser("submit", help="submit a precomputed plan safely")
    submit.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    submit.add_argument("--config", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    submit.add_argument("plan")
    submit.add_argument("--target", required=True)
    submit.add_argument("--game", help="override the saved game for this invocation")
    submit.add_argument("--token-file")
    submit.add_argument("--yes", action="store_true")
    submit.add_argument("--timeout", type=float, default=15.0)

    return parser


def _legacy(argv: list[str]) -> int:
    from .cli import main as legacy_main
    return legacy_main(argv)


def _print_root_help() -> None:
    print("""HEXUDON CLI — BTC practice

Usage:
  hex run --game ID --target PROFILE_OR_URL [--solver solver.json] [--types 0,0,...] [--yes]
  hex score --game ID --target PROFILE_OR_URL
  hex submit PLAN --target PROFILE_OR_URL [--game ID] [--yes]

Use `hex profile` and `hex auth` to configure a saved BTC target.
Advanced BTC commands remain available through the existing CLI.
""")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    index = 0
    while index < len(argv):
        if argv[index] == "--json":
            index += 1
        elif argv[index] == "--config":
            index += 2
        elif argv[index].startswith("--config="):
            index += 1
        else:
            break
    command = argv[index] if index < len(argv) else None
    # Preserve every existing command and its mature help/error behavior.
    has_help = "--help" in argv or "-h" in argv
    has_target = any(item == "--target" or item.startswith("--target=") for item in argv)
    legacy_shape = (not has_help and command == "submit"
                    and (not has_target or "-p" in argv or "--profile" in argv))
    if command is None or command in {"-h", "--help"}:
        _print_root_help()
        return 0
    if command not in {"run", "score", "submit"} or legacy_shape:
        return _legacy(argv)
    try:
        if command == "run" and ("-p" in argv or "--profile" in argv):
            raise CliError("TARGET_REQUIRED",
                           "BTC practice runs use --target PROFILE_OR_URL; replace the old -p option.", 2)
        args = _parser().parse_args(argv)
        if args.command == "submit":
            from .runner.practice import submit_plan
            result = submit_plan(args)
        elif args.command == "score":
            from .runner.practice import read_score
            result = read_score(args)
        else:
            from .runner.practice import run_practice
            result = run_practice(args)
        if getattr(args, "json", False):
            print(json.dumps({"schema_version": "hexudon.lean-cli/v1", "ok": True,
                              "command": args.command, "data": result},
                             ensure_ascii=False, separators=(",", ":"), allow_nan=False))
        else:
            _print_human(args.command, result)
        return 0
    except CliError as exc:
        if ("args" in locals() and getattr(args, "json", False)) or "--json" in argv:
            print(json.dumps({"schema_version": "hexudon.lean-cli/v1", "ok": False,
                              "error": {"code": exc.code, "message": exc.message},
                              "operation_status": exc.operation_status,
                              "operation_id": exc.operation_id},
                             ensure_ascii=False, separators=(",", ":"), allow_nan=False))
        else:
            print(f"hex: {exc.code}: {exc.message}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("hex: CANCELED: operation interrupted", file=sys.stderr)
        return 130


def _print_human(command: str, data: dict) -> None:
    if command == "score":
        print("Điểm luyện tập")
        labels = {"Distinct types": "Số loại khác nhau", "Cumulative daily types": "Tổng loại theo ngày",
                  "Total servings": "Tổng khẩu phần"}
        for label, key in (("Distinct types", "distinct_types"),
                           ("Cumulative daily types", "cumulative_daily_types"),
                           ("Total servings", "total_servings")):
            print(f"{labels[label]}: {data.get(key, 'unknown')}")
        return
    if command == "submit":
        print(f"Gửi lượt: {data.get('operation_status', 'unknown')}")
        if data.get("operation_id"):
            print(f"Biên nhận: {data['operation_id']}")
        return
    print(f"Trạng thái luyện tập: {data.get('status', 'unknown')}")
    if data.get("days_completed") is not None:
        print(f"Số ngày đã hoàn tất: {data['days_completed']}")
    if data.get("score"):
        score = data["score"]
        print("Score: " + ", ".join(f"{key}={score.get(key, 'unknown')}"
                                      for key in ("distinct_types", "cumulative_daily_types", "total_servings")))


if __name__ == "__main__":
    raise SystemExit(main())
