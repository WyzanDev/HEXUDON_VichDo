"""HEXUDON CLI parser and output rendering boundary."""
from __future__ import annotations

import argparse
import datetime as _datetime
import getpass
import ipaddress
import io
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import time
import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import __version__
from .api import RESOURCE_PATHS as _RESOURCE_PATHS, read_path, read_resource
from .contracts import atomic_json, canonical_url, digest, sanitize, validate_plan
from .errors import CliError
from .profiles import Profiles
from . import replay
from .transport import Budget, Client
from .ledger import Ledger

_SCHEMA_VERSION = "hexudon.cli/v1"
_GLOBAL_VALUE_OPTIONS = {
    "--profile": "profile", "-p": "profile", "--config": "config",
    "--base-url": "base_url", "--mode": "mode", "--game": "game",
    "--output": "output", "--lang": "lang", "--timeout": "timeout",
    "--token-file": "token_file", "--token-env": "token_env",
}
_GLOBAL_FLAG_OPTIONS = {"--json", "--yes", "--allow-live"}
_VALUE_OPTIONS = set(_GLOBAL_VALUE_OPTIONS) | {
    "--snapshot", "--out", "-o", "--reason", "--ack-unknown", "--replace-receipt",
    "--ca-file", "--proxy", "--adapter", "--ack-reset", "--data-dir", "--file",
    "--bind", "--port", "--solver", "--types", "--run-timeout", "--max-days", "--cancel-file",
}
_CURRENT_SECRETS: list[str] = []
_HELP_TEXT = {
    "root": """HEXUDON CLI

Lệnh thường dùng:
  hex status -p PROFILE
  hex fetch snapshot -p PROFILE -o snapshot.json
  hex check PLAN.json --snapshot snapshot.json
  hex submit PLAN.json -p PROFILE
  hex run -p PROFILE --solver SOLVER.json --out NEW_DIR --types 0,0,0 --yes

Thiết lập:
  hex profile add local --base-url http://127.0.0.1:9000 --mode practice --game demo
  hex auth set -p local
  hex profile show local

Dùng hex COMMAND --help để xem chi tiết. BTC hỗ trợ chọn loại xe và nộp bài
theo phản hồi HTTP 200 có JSON object; schema nội dung phản hồi chưa mô tả nên
kết quả mơ hồ sẽ giữ unknown. Reset BTC vẫn bị chặn. fixture-v1 chỉ là giả lập.
Host luyện tập cục bộ: hex host init|create|serve --data-dir DIR.
""",
    "profile": "hex profile add|set|list|show|use\n\nQuản lý cấu hình đích và credential cục bộ. Không gửi yêu cầu trò chơi.\n",
    "profile add": """hex profile add NAME --base-url URL --mode practice|competitive|live --game ID

Tạo profile cục bộ. Lệnh mutation luôn cần chỉ rõ -p PROFILE.
fixture-v1 chỉ là adapter giả lập cho máy loopback.
""",
    "profile set": """hex profile set NAME [--base-url URL] [--mode MODE] [--game ID]

Chỉ thay đổi trường được nêu rõ. Đổi service sẽ vô hiệu liên kết credential;
không sao chép credential sang host mới.
""",
    "profile list": "hex profile list\n\nLiệt kê profile và profile đọc đang hoạt động.\n",
    "profile show": "hex profile show NAME\n\nHiện thông tin profile đã che credential.\n",
    "profile use": "hex profile use NAME\n\nChọn profile mặc định cho lệnh chỉ đọc.\n",
    "auth set": """hex auth set -p PROFILE [--token-file FILE | --token-env NAME]

Lưu tham chiếu credential. Trong terminal tương tác có thể nhập token bằng
ô nhập kín. Không truyền token trong đối số lệnh.
""",
    "status": "hex status [-p PROFILE]\n\nĐọc đích, đội, ngày và giai đoạn hiện biết. Không tải replay/history.\n",
    "fetch": """hex fetch RESOURCE [-p PROFILE] [-o FILE]

RESOURCE: config, board, day, state, result, history, replay, practice-score,
practice-peer, competitive-state, snapshot. Snapshot có thể chưa đầy đủ.
""",
    "check": "hex check PLAN --snapshot SNAPSHOT\n\nKiểm tra và replay offline theo snapshot đã lưu.\n",
    "prepare": "hex prepare PLAN -p PROFILE -o FILE\n\nTải snapshot mới, replay và lưu plan gắn target. Không nộp bài.\n",
    "submit": """hex submit PLAN -p PROFILE [--yes] [--allow-live]

Tải lại trạng thái và replay toàn đội trước tối đa một POST. JSON/non-TTY cần
--yes. Kết quả unknown phải được xem trong receipt; CLI không tự gửi lại.
BTC dùng HTTP 200 có JSON object theo OpenAPI; body schema chưa mô tả, nên kết
quả mơ hồ giữ unknown. Reset BTC vẫn bị chặn.
""",
    "types": """hex types 0,0,0,1 -p PROFILE [--yes] [--allow-live]

Chọn loại xe theo thứ tự đội (0 tuần tra, 1 tiếp xăng), tối đa một POST.
BTC chấp nhận HTTP 200 có JSON object; body mơ hồ giữ unknown.
""",
    "practice reset": """hex practice reset -p PROFILE [--yes] [--ack-unknown ID[,ID...]]

Reset lượt practice, tối đa một POST. Acknowledge unknown chỉ ghi nhận rủi ro,
không tự thử lại. BTC reset vẫn bị chặn.
""",
    "receipts": "hex receipts list|show|inspect|acknowledge\n\nXem nhật ký cục bộ; các lệnh này không gửi lại mutation.\n",
    "runs new": """hex runs new -p PROFILE (--ack-reset ID[,ID...] | --external-reset) --reason TEXT --yes

Ghi nhận lượt practice cục bộ sau reset chưa rõ hoặc reset ngoài CLI.
Không liên hệ máy chủ.
""",
    "doctor": "hex doctor [-p PROFILE]\n\nKiểm tra profile và khả năng kết nối giới hạn; không mutation.\n",
    "schema": "hex schema plan|output\n\nXuất JSON Schema không cần profile hoặc mạng.\n",
    "host": "hex host init|create|serve --data-dir DIR\n\nTạo vùng dữ liệu, tạo trận từ tệp JSON hoặc chạy máy chủ loopback.\n",
    "host init": "hex host init --data-dir DIR\n\nKhởi tạo host cục bộ và tạo tệp token quản trị riêng tư.\n",
    "host create": "hex host create --data-dir DIR --file MATCH.json\n\nTạo một trận local từ JSON; CLI chỉ hiện đường dẫn tệp token.\n",
    "host serve": "hex host serve --data-dir DIR [--bind 127.0.0.1] [--port 8766]\n\nChạy host foreground tới khi dừng bằng Ctrl+C.\n",
    "run": "hex run -p PROFILE --solver SOLVER.json --out NEW_DIR --types 0,0,0 --yes [--run-timeout SEC] [--max-days N] [--cancel-file FILE]\n\nChạy solver cục bộ qua host luyện tập self-paced trên localhost. Cần profile BTC practice được chọn rõ và --yes cho toàn bộ lượt tự động.\n",
}
_HELP_TEXT_EN = {
    "root": """HEXUDON CLI

Common commands:
  hex status -p PROFILE
  hex fetch snapshot -p PROFILE -o snapshot.json
  hex check PLAN.json --snapshot snapshot.json
  hex submit PLAN.json -p PROFILE

Setup:
  hex profile add local --base-url http://127.0.0.1:9000 --mode practice --game demo
  hex auth set -p local
  hex profile show local

Use `hex COMMAND --help` for command help. BTC types and submit use documented
HTTP 200 JSON-object responses; the body schema is unspecified, so ambiguous
outcomes stay unknown. BTC reset remains blocked. fixture-v1 is synthetic.
Local practice host: hex host init|create|serve --data-dir DIR.
Automatic localhost practice: hex run -p PROFILE --solver SOLVER.json --out NEW_DIR --types 0,0,0 --yes.
""",
    "profile": "hex profile add|set|list|show|use\n\nManage local target settings and credential references. No game requests are sent.\n",
    "profile add": "hex profile add NAME --base-url URL --mode practice|competitive|live --game ID\n\nCreate a local profile. Game mutations require an explicit -p PROFILE. fixture-v1 is a synthetic loopback adapter.\n",
    "profile set": "hex profile set NAME [--base-url URL] [--mode MODE] [--game ID]\n\nChange only named fields. Changing the service invalidates its credential binding.\n",
    "profile list": "hex profile list\n\nList profiles and the active read profile.\n",
    "profile show": "hex profile show NAME\n\nShow target settings and masked credential source.\n",
    "profile use": "hex profile use NAME\n\nSet the default profile for read commands.\n",
    "auth set": "hex auth set -p PROFILE [--token-file FILE | --token-env NAME]\n\nSave a credential reference. In an interactive terminal, a token can be entered in a hidden prompt. Never pass a token as an argument.\n",
    "status": "hex status [-p PROFILE]\n\nRead the target, team, day, and known game phase. Does not fetch replay/history.\n",
    "fetch": "hex fetch RESOURCE [-p PROFILE] [-o FILE]\n\nRESOURCE: config, board, day, state, result, history, replay, practice-score, practice-peer, competitive-state, snapshot. A snapshot may be incomplete.\n",
    "check": "hex check PLAN --snapshot SNAPSHOT\n\nValidate and replay offline using a saved snapshot.\n",
    "prepare": "hex prepare PLAN -p PROFILE -o FILE\n\nFetch a snapshot, replay the plan, and save target-bound metadata. Does not submit.\n",
    "submit": "hex submit PLAN -p PROFILE [--yes] [--allow-live]\n\nRefresh state and replay the full team before at most one POST. JSON/non-TTY requires --yes. BTC uses documented HTTP 200 with a JSON object; the response body schema is unspecified, so ambiguous outcomes stay unknown. Inspect unknown outcomes; the CLI never resends automatically. BTC reset remains blocked.\n",
    "types": "hex types 0,0,0,1 -p PROFILE [--yes] [--allow-live]\n\nChoose vehicle types in team order (0 patrol, 1 refuel vehicle), with at most one POST. BTC uses documented HTTP 200 with a JSON object; ambiguous responses stay unknown.\n",
    "practice reset": "hex practice reset -p PROFILE [--yes] [--ack-unknown ID[,ID...]]\n\nReset the selected practice run, with at most one POST. Acknowledging an unknown result records risk; it does not retry. BTC reset is blocked.\n",
    "receipts": "hex receipts list|show|inspect|acknowledge\n\nReview the local journal. These commands never resend a mutation.\n",
    "receipts list": "hex receipts list\n\nList locally journaled mutation receipts.\n",
    "receipts show": "hex receipts show ID\n\nShow one local receipt.\n",
    "receipts inspect": "hex receipts inspect ID -p PROFILE\n\nRead action history when available. History is observational and does not establish this request's outcome.\n",
    "receipts acknowledge": "hex receipts acknowledge ID[,ID...] --reason TEXT -p PROFILE [--yes]\n\nRecord a local decision to proceed despite unknown type-selection context. No network write is sent.\n",
    "runs new": "hex runs new -p PROFILE (--ack-reset ID[,ID...] | --external-reset) --reason TEXT --yes\n\nRecord a local practice run after an uncertain or external reset. Does not contact the server.\n",
    "doctor": "hex doctor [-p PROFILE]\n\nCheck local configuration and, when selected, limited read connectivity. Does not mutate game state.\n",
    "schema": "hex schema plan|output\n\nPrint a JSON Schema without a profile or network access.\n",
    "schema plan": "hex schema plan\n\nPrint the accepted raw-plan JSON Schema.\n",
    "schema output": "hex schema output\n\nPrint the CLI envelope JSON Schema.\n",
    "host": "hex host init|create|serve --data-dir DIR\n\nInitialize storage, create a match from JSON, or run the loopback server.\n",
    "host init": "hex host init --data-dir DIR\n\nInitialize local host storage and create a private admin-token file.\n",
    "host create": "hex host create --data-dir DIR --file MATCH.json\n\nCreate one local match from JSON; only token file paths are shown.\n",
    "host serve": "hex host serve --data-dir DIR [--bind 127.0.0.1] [--port 8766]\n\nRun the foreground loopback server until Ctrl+C.\n",
    "run": "hex run -p PROFILE --solver SOLVER.json --out NEW_DIR --types 0,0,0 --yes [--run-timeout SEC] [--max-days N] [--cancel-file FILE]\n\nRun a local solver through a self-paced localhost practice host. Requires an explicit BTC practice profile and --yes for the complete automatic run.\n",
}

_ERROR_TEXT = {
    "vi": {
        "USAGE_ERROR": "Cú pháp lệnh không hợp lệ.",
        "PROFILE_REQUIRED": "Cần chọn profile; lệnh thay đổi trò chơi phải nêu rõ --profile.",
        "CREDENTIAL_MISSING": "Chưa cấu hình thông tin xác thực cho profile.",
        "TOKEN_REQUIRED": "Chưa cấu hình token cho profile.",
        "HEADLESS_TOKEN_SOURCE_REQUIRED": "Lệnh không tương tác cần nguồn token --token-file hoặc --token-env.",
        "ADAPTER_UNVERIFIED": "Thao tác này trên BTC vẫn bị chặn vì chưa xác minh hợp đồng phản hồi; chưa gửi POST.",
        "CONFIRMATION_REQUIRED": "Lệnh không tương tác cần --yes.",
        "MUTATION_UNKNOWN": "Chưa rõ máy chủ đã áp dụng yêu cầu hay chưa; hãy kiểm tra receipt.",
        "API_REJECTED": "Máy chủ trả về lỗi kiểm tra yêu cầu đã được tài liệu hóa.",
        "SNAPSHOT_INCOMPLETE": "Dữ liệu hiện tại chưa đủ để replay toàn đội.",
        "VALIDATION_FAILED": "Plan không hợp lệ với snapshot.",
        "LOCAL_PERSIST_FAILED_AFTER_ACCEPT": "Máy chủ đã chấp nhận nhưng receipt cục bộ không lưu được.",
    },
    "en": {
        "USAGE_ERROR": "The command syntax is invalid.",
        "PROFILE_REQUIRED": "Select a profile; game mutations require an explicit --profile.",
        "CREDENTIAL_MISSING": "No credential is configured for this profile.",
        "TOKEN_REQUIRED": "No token is configured for this profile.",
        "HEADLESS_TOKEN_SOURCE_REQUIRED": "Non-interactive commands need --token-file or --token-env.",
        "ADAPTER_UNVERIFIED": "This BTC mutation remains blocked because its response contract is unverified; no POST was sent.",
        "CONFIRMATION_REQUIRED": "Non-interactive commands require --yes.",
        "MUTATION_UNKNOWN": "The server outcome is unknown; inspect the receipt.",
        "API_REJECTED": "The service returned a documented request-validation error.",
        "SNAPSHOT_INCOMPLETE": "Current data is insufficient for full-team replay.",
        "VALIDATION_FAILED": "The plan is invalid for this snapshot.",
        "LOCAL_PERSIST_FAILED_AFTER_ACCEPT": "The server accepted the request, but the local receipt could not be saved.",
    },
}

@dataclass
class CommandResult:
    data: Any = None
    warnings: list[Any] = field(default_factory=list)
    exit_code: int = 0
    error_code: str | None = None
    message: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    operation_status: str | None = None
    operation_id: str | None = None
    target: dict[str, Any] | None = None
    meta: dict[str, Any] = field(default_factory=dict)


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise CliError("USAGE_ERROR", message, 2, {"usage": self.format_usage().strip()})


def _machine_mode(argv: list[str]) -> bool:
    """Recognize explicit JSON selectors only before the option separator."""
    chosen: list[bool] = []
    i = 0
    while i < len(argv):
        token = argv[i]
        if token == "--":
            break
        if token.startswith("--output="):
            value = token.split("=", 1)[1]
            if value in ("text", "json"):
                chosen.append(value == "json")
            i += 1
            continue
        if token == "--output":
            if i + 1 < len(argv):
                value = argv[i + 1]
                if value in ("text", "json"):
                    chosen.append(value == "json")
                i += 2
            else:
                i += 1
            continue
        option = token.split("=", 1)[0] if token.startswith("--") else token
        if option in _VALUE_OPTIONS and "=" not in token:
            # A following value that happens to spell --json is still data.
            i += 2 if i + 1 < len(argv) else 1
            continue
        if token == "--json":
            chosen.append(True)
        i += 1
    return any(chosen)


def _extract_globals(argv: list[str]) -> list[str]:
    """Move globals before subcommands, rejecting duplicate declarations."""
    prefix: list[str] = []
    rest: list[str] = []
    seen: set[str] = set()
    i = 0
    after_separator = False
    while i < len(argv):
        token = argv[i]
        if after_separator:
            rest.append(token)
            i += 1
            continue
        if token == "--":
            after_separator = True
            rest.append(token)
            i += 1
            continue
        option = token
        inline_value = None
        if token.startswith("--") and "=" in token:
            option, inline_value = token.split("=", 1)
        if option in _GLOBAL_VALUE_OPTIONS:
            name = _GLOBAL_VALUE_OPTIONS[option]
            if name in seen:
                raise CliError("DUPLICATE_OPTION", f"Global option {option} was specified more than once", 2)
            seen.add(name)
            if inline_value is not None:
                prefix.append(option + "=" + inline_value)
            elif i + 1 < len(argv):
                prefix.extend([option, argv[i + 1]])
                i += 1
            else:
                prefix.append(option)
        elif option in _GLOBAL_FLAG_OPTIONS:
            if option in seen:
                raise CliError("DUPLICATE_OPTION", f"Global option {option} was specified more than once", 2)
            seen.add(option)
            prefix.append(option)
        else:
            rest.append(token)
        i += 1
    has_json = "--json" in prefix
    if has_json and any(x == "--output" or x.startswith("--output=") for x in prefix):
        raise CliError("CONFLICTING_OUTPUT_OPTIONS", "Chỉ chọn --json hoặc --output json", 2)
    return prefix + rest


def _guess_command(argv: list[str]) -> str | None:
    words = []
    i = 0
    while i < len(argv):
        token = argv[i]
        if token == "--":
            break
        option = token.split("=", 1)[0] if token.startswith("--") else token
        if option in _VALUE_OPTIONS and "=" not in token:
            i += 2 if i + 1 < len(argv) else 1
            continue
        if not token.startswith("-"):
            words.append(token)
        i += 1
    known = {"profile", "auth", "status", "fetch", "check", "prepare", "submit", "host", "run",
             "types", "practice", "receipts", "runs", "doctor", "schema"}
    for i, word in enumerate(words):
        if word in known:
            if word in {"profile", "receipts", "runs", "practice", "schema", "host"} and i + 1 < len(words):
                return word + " " + words[i + 1]
            return word
    return None


def _global_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("-p", "--profile", dest="profile")
    parser.add_argument("--config")
    parser.add_argument("--base-url", dest="base_url")
    parser.add_argument("--mode", choices=("practice", "competitive", "live"))
    parser.add_argument("--game")
    parser.add_argument("--output", choices=("text", "json"))
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--lang", choices=("vi", "en"), default="vi")
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--token-file", dest="token_file")
    parser.add_argument("--token-env", dest="token_env")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--allow-live", action="store_true")


def _build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(prog="hex", description="Portable HEXUDON CLI",
                             allow_abbrev=False, add_help=False)
    _global_arguments(parser)
    sub = parser.add_subparsers(dest="command", required=True)
    profile = sub.add_parser("profile", allow_abbrev=False, add_help=False)
    profile_sub = profile.add_subparsers(dest="profile_action", required=True)
    add = profile_sub.add_parser("add", allow_abbrev=False, add_help=False)
    add.add_argument("name")
    add.add_argument("--allow-live", dest="profile_allow_live", action="store_true")
    add.add_argument("--deny-live", dest="profile_deny_live", action="store_true")
    add.add_argument("--allow-http", dest="profile_allow_http", action="store_true")
    add.add_argument("--deny-http", dest="profile_deny_http", action="store_true")
    add.add_argument("--ca-file")
    add.add_argument("--proxy")
    add.add_argument("--adapter", choices=("btc", "fixture-v1"), default="btc")
    setp = profile_sub.add_parser("set", allow_abbrev=False, add_help=False)
    setp.add_argument("name")
    setp.add_argument("--allow-live", dest="profile_allow_live", action="store_true")
    setp.add_argument("--deny-live", dest="profile_deny_live", action="store_true")
    setp.add_argument("--allow-http", dest="profile_allow_http", action="store_true")
    setp.add_argument("--deny-http", dest="profile_deny_http", action="store_true")
    setp.add_argument("--ca-file")
    setp.add_argument("--proxy")
    setp.add_argument("--adapter", choices=("btc", "fixture-v1"))
    profile_sub.add_parser("list", allow_abbrev=False, add_help=False)
    show = profile_sub.add_parser("show", allow_abbrev=False, add_help=False)
    show.add_argument("name")
    use = profile_sub.add_parser("use", allow_abbrev=False, add_help=False)
    use.add_argument("name")
    auth = sub.add_parser("auth", allow_abbrev=False, add_help=False)
    auth_sub = auth.add_subparsers(dest="auth_action", required=True)
    auth_sub.add_parser("set", allow_abbrev=False, add_help=False)
    sub.add_parser("status", allow_abbrev=False, add_help=False)
    run = sub.add_parser("run", allow_abbrev=False, add_help=False)
    run.add_argument("--solver", required=True)
    run.add_argument("--out", required=True)
    run.add_argument("--types")
    run.add_argument("--run-timeout", type=float, default=3600)
    run.add_argument("--max-days", type=int, default=64)
    run.add_argument("--cancel-file")
    fetch = sub.add_parser("fetch", allow_abbrev=False, add_help=False)
    fetch.add_argument("resource", choices=tuple(_RESOURCE_PATHS) + ("snapshot",))
    fetch.add_argument("-o", "--out")
    fetch.add_argument("--overwrite", action="store_true")
    check = sub.add_parser("check", allow_abbrev=False, add_help=False)
    check.add_argument("plan")
    check.add_argument("--snapshot", required=True)
    prepare = sub.add_parser("prepare", allow_abbrev=False, add_help=False)
    prepare.add_argument("plan")
    prepare.add_argument("-o", "--out", required=True)
    submit = sub.add_parser("submit", allow_abbrev=False, add_help=False)
    submit.add_argument("plan")
    submit.add_argument("--ack-unknown")
    submit.add_argument("--replace", action="store_true")
    submit.add_argument("--replace-receipt")
    submit.add_argument("--keep-payload", action="store_true")
    types = sub.add_parser("types", allow_abbrev=False, add_help=False)
    types.add_argument("types")
    types.add_argument("--ack-unknown")
    types.add_argument("--replace", action="store_true")
    types.add_argument("--replace-receipt")
    practice = sub.add_parser("practice", allow_abbrev=False, add_help=False)
    practice_sub = practice.add_subparsers(dest="practice_action", required=True)
    reset = practice_sub.add_parser("reset", allow_abbrev=False, add_help=False)
    reset.add_argument("--ack-unknown")
    receipts = sub.add_parser("receipts", allow_abbrev=False, add_help=False)
    receipt_sub = receipts.add_subparsers(dest="receipt_action", required=True)
    receipt_sub.add_parser("list", allow_abbrev=False, add_help=False)
    show_receipt = receipt_sub.add_parser("show", allow_abbrev=False, add_help=False)
    show_receipt.add_argument("id")
    inspect = receipt_sub.add_parser("inspect", allow_abbrev=False, add_help=False)
    inspect.add_argument("id")
    ack = receipt_sub.add_parser("acknowledge", allow_abbrev=False, add_help=False)
    ack.add_argument("id")
    ack.add_argument("--reason", required=True)
    runs = sub.add_parser("runs", allow_abbrev=False, add_help=False)
    runs_sub = runs.add_subparsers(dest="runs_action", required=True)
    new_run = runs_sub.add_parser("new", allow_abbrev=False, add_help=False)
    group = new_run.add_mutually_exclusive_group(required=True)
    group.add_argument("--ack-reset")
    group.add_argument("--external-reset", action="store_true")
    new_run.add_argument("--reason", required=True)
    sub.add_parser("doctor", allow_abbrev=False, add_help=False)
    schema = sub.add_parser("schema", allow_abbrev=False, add_help=False)
    schema_sub = schema.add_subparsers(dest="schema_kind", required=True)
    schema_sub.add_parser("plan", allow_abbrev=False, add_help=False)
    schema_sub.add_parser("output", allow_abbrev=False, add_help=False)
    # Keep service/storage modules out of ordinary CLI imports.
    try:
        from .host.commands import register_parser as _register_host_parser
    except ModuleNotFoundError as exc:
        if exc.name not in {"hexudon_cli.host", "hexudon_cli.host.commands"}:
            raise
    else:
        _register_host_parser(sub)
    return parser


def _output_mode(args: argparse.Namespace) -> str:
    return "json" if args.json or args.output == "json" else "text"


def _public_target(context: dict[str, Any] | None) -> dict[str, Any] | None:
    if not context:
        return None
    return {"profile": context.get("profile") or context.get("name"),
            "base_url": context.get("base_url"), "mode": context.get("mode"),
            "game_id": context.get("game_id"), "adapter": context.get("adapter")}


def _error_next_action(code: str) -> str:
    if code in {"SUBMISSION_UNKNOWN", "MUTATION_UNKNOWN"}:
        return "inspect_receipt"
    if code in {"ADAPTER_UNVERIFIED", "PROTOCOL_UNRECOGNIZED"}:
        return "review_adapter_contract"
    if code in {"INVALID_PLAN", "VALIDATION_FAILED", "SNAPSHOT_INCOMPLETE"}:
        return "review_input"
    if code in {"PROFILE_NOT_FOUND", "CREDENTIAL_MISSING", "HEADLESS_TOKEN_SOURCE_REQUIRED"}:
        return "configure_profile_or_auth"
    if code in {"AUTH_FAILED", "FORBIDDEN"}:
        return "check_credential_or_permissions"
    if code in {"OUTPUT_EXISTS", "OUTPUT_WRITE_FAILED", "LOCAL_PERSIST_FAILED_AFTER_ACCEPT"}:
        return "choose_output_or_repair_local_storage"
    return "review_error_details"


def _envelope(command: str | None, *, ok: bool, target: dict[str, Any] | None = None,
              operation_status: str | None = None, operation_id: str | None = None,
              data: Any = None, error: dict[str, Any] | None = None,
              warnings: list[Any] | None = None, meta: dict[str, Any] | None = None,
              exit_code: int = 0) -> dict[str, Any]:
    return {
        "schema_version": _SCHEMA_VERSION, "ok": bool(ok), "command": command,
        "target": target, "operation_status": operation_status, "operation_id": operation_id,
        "data": data, "error": error, "warnings": warnings or [],
        "meta": {"exit_code": int(exit_code), **(meta or {})},
    }


def _human_summary(command: str | None, result: CommandResult, language: str) -> str:
    """Render a brief human view without dumping server or receipt JSON."""
    raw_data = result.data
    data = raw_data if isinstance(raw_data, dict) else {}
    en = language == "en"
    target = result.target if isinstance(result.target, dict) else data.get("target", {})
    target = target if isinstance(target, dict) else {}
    profile = target.get("profile") or data.get("profile") or data.get("name")
    mode = target.get("mode") or "?"
    game = target.get("game_id") or "?"
    lines: list[str] = []

    if command == "status":
        phase = data.get("phase", "unknown")
        day = data.get("current_day")
        day_label = (f"API day {day} (Day {day + 1})" if en else f"Ngày API {day} (Ngày {day + 1})") if type(day) is int else ("API day unknown" if en else "Chưa rõ ngày API")
        lines = [f"{profile or '?'} · {mode} · {game} · {target.get('base_url', '?')}",
                 f"{('Phase' if en else 'Giai đoạn')}: {phase} · {day_label}",
                 ("Mutation readiness: " if en else "Khả năng ghi: ")
                 + (("BTC types/submit: HTTP 200 JSON object; ambiguous = unknown; reset blocked"
                     if en else "BTC types/submit: HTTP 200 JSON object; phản hồi mơ hồ = unknown; reset bị chặn")
                    if target.get("adapter") == "btc" else "fixture-v1 synthetic loopback only")]
    elif command in {"submit", "types", "practice reset"}:
        status = result.operation_status or "unknown"
        labels = ({"accepted": "Đã chấp nhận", "rejected": "Bị từ chối", "unknown": "Chưa rõ kết quả", "not_sent": "Chưa gửi"}
                  if not en else {"accepted": "Accepted", "rejected": "Rejected", "unknown": "Outcome unknown", "not_sent": "Not sent"})
        lines = [f"{labels.get(status, status)} · {mode} · {game}"]
        if result.operation_id:
            lines.append(f"{('Receipt' if en else 'Receipt')}: {result.operation_id}")
        receipt = data.get("receipt")
        if isinstance(receipt, dict) and receipt.get("api_day") is not None:
            day = receipt["api_day"]
            lines.append((f"API day {day} (Day {day + 1})" if en else f"Ngày API {day} (Ngày {day + 1})"))
        if status == "unknown":
            lines.append("Inspect the receipt; do not resend." if en else "Hãy kiểm tra receipt; không gửi lại.")
    elif command == "check":
        lines = ["Replay hợp lệ với snapshot." if not en else "Replay is valid for this snapshot."]
        if data.get("day") is not None:
            day = data["day"]
            lines.append(f"{('API day' if en else 'Ngày API')} {day} ({'Day' if en else 'Ngày'} {day + 1})")
        if data.get("brands") is not None or data.get("servings") is not None:
            lines.append(f"Brands: {data.get('brands', 0)} · Servings: {data.get('servings', 0)}")
        fingerprint = data.get("replay_state_sha256")
        if isinstance(fingerprint, str):
            lines.append(f"Replay state SHA-256: {fingerprint}")
    elif command == "prepare":
        lines = ["Đã lưu plan đã kiểm tra; chưa gửi." if not en else "Validated plan saved; not submitted."]
        if data.get("prepared_path"):
            lines.append(str(data["prepared_path"]))
    elif command == "fetch":
        resource = data.get("resource", "resource")
        saved = data.get("saved_path")
        lines = [f"{('Fetched' if en else 'Đã tải')}: {resource}"]
        if saved:
            lines.append(f"{('Saved to' if en else 'Đã lưu tại')}: {saved}")
        result_data = data.get("result")
        if isinstance(result_data, dict) and resource == "snapshot":
            lines.append("Complete for replay: " + ("yes" if result_data.get("complete_for_submit") else "no"))
    elif command in {"profile add", "profile set", "profile show"}:
        name = data.get("name") or data.get("profile") or "?"
        lines = [f"{('Profile saved' if en else 'Đã lưu profile')}: {name}"]
        if data.get("base_url"):
            lines.append(str(data["base_url"]))
        if data.get("mode") or data.get("game_id"):
            lines.append(f"{data.get('mode', '?')} · {data.get('game_id', '?')}")
    elif command == "profile list":
        rows = raw_data if isinstance(raw_data, list) else data.get("profiles", [])
        lines = [f"{len(rows)} {('profiles' if en else 'profile')}"]
        for row in rows[:8]:
            if isinstance(row, dict):
                lines.append(f"{'* ' if row.get('active') else '  '}{row.get('name', '?')} · {row.get('mode', '?')} · {row.get('game_id', '?')}")
    elif command == "auth set":
        lines = [f"{('Credential source saved for' if en else 'Đã lưu nguồn credential cho')} {data.get('profile', '?')}."]
    elif command == "profile use":
        lines = [f"{('Active read profile' if en else 'Profile đọc đang hoạt động')}: {data.get('active_profile', '?')}"]
    elif command == "receipts list":
        rows = data.get("receipts", [])
        lines = [f"{len(rows)} {('local receipts' if en else 'receipt cục bộ')}"]
        for row in rows[:8]:
            if isinstance(row, dict):
                lines.append(f"{row.get('operation_status', '?')} · {row.get('operation_kind', '?')} · {row.get('id', '?')}")
    elif command == "receipts show":
        receipt = data.get("receipt", {})
        lines = [f"{receipt.get('operation_status', '?')} · {receipt.get('operation_kind', '?')}",
                 str(receipt.get("id", "?")),
                 f"{receipt.get('mode', '?')} · {receipt.get('game_id', '?')} · SHA-256 {receipt.get('payload_sha256', '?')}"]
    elif command == "receipts inspect":
        receipt = data.get("receipt", {})
        lines = [f"Local receipt: {receipt.get('operation_status', '?')} · {receipt.get('id', '?')}",
                 "History does not prove this request's outcome." if en else "Dữ liệu history không chứng minh kết quả của request này."]
    elif command == "receipts acknowledge":
        lines = ["Đã ghi nhận quyết định cục bộ; trạng thái server không đổi." if not en else "Local acknowledgement recorded; server state is unchanged."]
    elif command == "runs new":
        lines = ["Đã tạo local practice run." if not en else "Local practice run recorded."]
        if data.get("epoch"):
            lines.append(str(data["epoch"]))
    elif command == "doctor":
        lines = [f"HEXUDON CLI {data.get('package_version', __version__)} · Python {data.get('python', '?')}",
                 f"{('Profiles' if en else 'Profile')}: {data.get('profile_count', 0)} · {data.get('mutation_readiness', '?')}"]
        if target:
            lines.append(f"{target.get('profile', '?')} · {target.get('mode', '?')} · {target.get('game_id', '?')}")
    else:
        lines = ["Done." if en else "Hoàn tất."]
    return "\n".join(lines)


def _emit(result: CommandResult, command: str | None, output_mode: str,
          language: str = "vi") -> int:
    language = "en" if language == "en" else "vi"
    error_message = result.message or result.error_code or "Lệnh thất bại"
    error_message = _ERROR_TEXT[language].get(result.error_code, error_message)
    if output_mode == "json":
        err = None
        if result.error_code:
            err = {"code": result.error_code,
                   "message": error_message, "retryable": False,
                   "next_action": _error_next_action(result.error_code),
                   "details": result.details or {}}
        obj = _envelope(command, ok=result.exit_code == 0, target=result.target,
                        operation_status=result.operation_status, operation_id=result.operation_id,
                        data=result.data, error=err, warnings=result.warnings,
                        meta=result.meta, exit_code=result.exit_code)
        sys.stdout.write(json.dumps(sanitize(obj, _CURRENT_SECRETS), ensure_ascii=False, separators=(",", ":"),
                                    allow_nan=False) + "\n")
    elif result.exit_code == 0:
        if result.data is None:
            print("Hoàn tất." if language == "vi" else "Done.")
        else:
            print(sanitize(_human_summary(command, result, language), _CURRENT_SECRETS))
        for warning in result.warnings:
            print(sanitize(f"Warning: {warning}", _CURRENT_SECRETS), file=sys.stderr)
    else:
        print(sanitize(error_message, _CURRENT_SECRETS), file=sys.stderr)
        if result.details:
            print(json.dumps(sanitize(result.details, _CURRENT_SECRETS), ensure_ascii=False, indent=2), file=sys.stderr)
    return result.exit_code


def _schema_plan() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "HEXUDON API plan payload", "type": "object",
        "required": ["game_id", "day", "actions"], "additionalProperties": False,
        "properties": {
            "game_id": {"type": "string", "minLength": 1},
            "day": {"type": "integer", "minimum": 0},
            "actions": {"type": "array", "minItems": 3, "maxItems": 8,
                        "items": {"type": "array", "items": {"type": "integer", "maximum": 5}}},
        },
    }


def _schema_output() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "HEXUDON CLI JSON output", "type": "object",
        "required": ["schema_version", "ok", "command", "target", "operation_status",
                     "operation_id", "data", "error", "warnings", "meta"],
        "properties": {
            "schema_version": {"const": _SCHEMA_VERSION}, "ok": {"type": "boolean"},
            "command": {"type": ["string", "null"]}, "target": {"type": ["object", "null"]},
            "operation_status": {"type": ["string", "null"],
                                 "enum": ["not_sent", "accepted", "rejected", "unknown", None]},
            "operation_id": {"type": ["string", "null"]}, "data": {},
            "error": {"type": ["object", "null"]}, "warnings": {"type": "array"},
            "meta": {"type": "object", "required": ["exit_code"],
                     "properties": {"exit_code": {"type": "integer"}}},
        },
    }


def _reject_duplicate_options(argv: list[str]) -> None:
    aliases = {
        "-p": "profile", "--profile": "profile",
        "-o": "out", "--out": "out",
        "--json": "json",
    }
    seen: set[str] = set()
    i = 0
    while i < len(argv):
        token = argv[i]
        if token == "--":
            break
        name = token.split("=", 1)[0] if token.startswith("--") else token
        if name not in _VALUE_OPTIONS and name not in _GLOBAL_FLAG_OPTIONS:
            i += 1
            continue
        key = aliases.get(name, name)
        if key in seen:
            raise CliError("DUPLICATE_OPTION", f"Tùy chọn {name} chỉ được nêu một lần", 2)
        seen.add(key)
        if name in _VALUE_OPTIONS and "=" not in token and i + 1 < len(argv):
            i += 2
        else:
            i += 1


def _profile_store(args: argparse.Namespace) -> Profiles:
    return Profiles(path=args.config)


def _budget(args: argparse.Namespace) -> Budget:
    return Budget(args.timeout)


def _resolve(args: argparse.Namespace, *, mutation: bool, profiles: Profiles | None = None):
    store = profiles or _profile_store(args)
    if mutation and not args.profile:
        raise CliError("PROFILE_REQUIRED", "Mutation yêu cầu chỉ rõ --profile", 2,
                       operation_status="not_sent")
    overrides = {}
    for key in ("base_url", "mode", "game", "token_file", "token_env"):
        value = getattr(args, key, None)
        if value is not None:
            overrides[key] = value
    context, token = store.resolve(
        args.profile, mutation=mutation, overrides=overrides,
        noninteractive=_output_mode(args) == "json" or not sys.stdin.isatty(),
    )
    if token:
        _CURRENT_SECRETS.append(token)
    return context, token


def _client(context: dict[str, Any], token: str | None, budget: Budget) -> Client:
    return Client(context, token, budget)


def _http_failure(response: dict[str, Any], *, path: str) -> CliError:
    status = response.get("status")
    data = sanitize(response.get("data"), _CURRENT_SECRETS)
    details = {"http_status": status, "path": path}
    if isinstance(data, dict):
        details["response"] = data
    if status in (401, 403):
        code = "AUTH_FAILED" if status == 401 else "FORBIDDEN"
        return CliError(code, "The service did not authorize this request", 3, details)
    if status is not None and 300 <= status < 400:
        return CliError("REDIRECT_BLOCKED", "Redirects are disabled for authenticated requests", 6, details)
    if status is not None and status >= 500:
        return CliError("SERVICE_UNAVAILABLE", "The service did not complete the read request", 5, details)
    return CliError("API_RESPONSE_REJECTED", "The service returned an unsupported or rejected response", 6, details)


def _get(client: Client, path: str, game_id: str, *, allow_conflict: bool = False) -> dict[str, Any]:
    response = read_path(client, path, game_id)
    if response.get("status") in (401, 403):
        raise _http_failure(response, path=path)
    if allow_conflict and response.get("status") == 409:
        return response
    if response.get("status") is None or not response.get("body_valid_json", False):
        raise CliError("PROTOCOL_UNRECOGNIZED", "The service response was not valid JSON", 6,
                       {"path": path, "http_status": response.get("status")})
    if not 200 <= response.get("status", 0) < 300:
        raise _http_failure(response, path=path)
    return response


def _loopback_service(url: str) -> bool:
    try:
        host = urlsplit(canonical_url(url)).hostname
        if not host:
            return False
        return ipaddress.ip_address(host).is_loopback
    except (ValueError, CliError):
        return False


def _require_mutation_adapter(context: dict[str, Any], kind: str) -> None:
    adapter = context.get("adapter")
    if adapter == "btc":
        if kind in {"types", "submit"}:
            return
        raise CliError("ADAPTER_UNVERIFIED", "BTC response semantics are not verified for this mutation; no POST was sent", 6,
                       {"adapter": "btc", "mutation": kind, "next_action": "review_adapter_contract"},
                       operation_status="not_sent")
    if adapter != "fixture-v1" or not _loopback_service(context.get("base_url", "")):
        raise CliError("ADAPTER_UNSUPPORTED", "Only BTC types/submit and the explicit loopback fixture-v1 adapter support writes", 6,
                       operation_status="not_sent")


def _require_confirmation(args: argparse.Namespace, summary: str, budget: Budget | None = None) -> bool:
    machine_or_non_tty = _output_mode(args) == "json" or not sys.stdin.isatty()
    if machine_or_non_tty and not args.yes:
        raise CliError("CONFIRMATION_REQUIRED", "Non-interactive mutation requires --yes", 4,
                       {"next_action": "review_target_then_add_yes"}, operation_status="not_sent")
    if args.yes:
        return True
    if budget is None:
        answer = input(summary + "\nTiếp tục? [y/N] ").strip().casefold()
    else:
        with budget.pause():
            answer = input(summary + "\nTiếp tục? [y/N] ").strip().casefold()
    if answer not in {"y", "yes", "c", "co"}:
        raise CliError("USER_DECLINED", "Đã hủy trước khi gửi", 4, operation_status="not_sent")
    return True


def _split_ids(value: str | None) -> list[str] | None:
    if value is None:
        return None
    parts = [part.strip() for part in value.split(",")]
    if not parts or any(not part for part in parts):
        raise CliError("INVALID_ACK_IDS", "Danh sách ID phải phân tách bằng dấu phẩy", 2)
    if len(parts) != len(set(parts)):
        raise CliError("INVALID_ACK_IDS", "ID không được lặp lại", 2)
    return parts


def _run_worker(args: list[str], budget: Budget, *, input_bytes: bytes | None = None,
                inherit_stdin: bool = False) -> Any:
    budget.check()
    command = [sys.executable, "-m", "hexudon_cli._engine.worker", *args]
    process = subprocess.Popen(
        command,
        stdin=None if inherit_stdin else (subprocess.PIPE if input_bytes is not None else subprocess.DEVNULL),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        try:
            stdout, _stderr = process.communicate(input=input_bytes, timeout=budget.remaining())
        except subprocess.TimeoutExpired as exc:
            raise CliError("LOCAL_VALIDATION_TIMEOUT", "Local input/replay exceeded the operation time budget", 4,
                           operation_status="not_sent") from exc
    finally:
        if process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=0.25)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            except OSError:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        if process.poll() is not None:
            try:
                process.communicate()
            except (OSError, ValueError):
                pass
    if len(stdout) > 90 * 1024 * 1024:
        raise CliError("WORKER_OUTPUT_TOO_LARGE", "Local validation output exceeded the size limit", 8)
    try:
        response = json.loads(stdout.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise CliError("WORKER_PROTOCOL_ERROR", "Local validation worker returned an invalid response", 8) from exc
    if not isinstance(response, dict) or response.get("ok") is not True:
        err = response.get("error", {}) if isinstance(response, dict) else {}
        raise CliError(err.get("code", "WORKER_FAILURE"), err.get("message", "Local validation failed"),
                       err.get("exit_code", 8), err.get("details", {}),
                       operation_status="not_sent")
    return response.get("data")


def _load_plan(path: str, budget: Budget) -> Any:
    return _run_worker(["--op", "load-plan", "--plan=" + path], budget,
                       inherit_stdin=path == "-")


def _load_snapshot(path: str, budget: Budget) -> Any:
    return _run_worker(["--op", "load-snapshot", "--snapshot=" + path], budget,
                       inherit_stdin=path == "-")


def _replay_values(plan: Any, snapshot: dict[str, Any], budget: Budget) -> dict[str, Any]:
    request = json.dumps({"plan": plan, "snapshot": snapshot}, ensure_ascii=False,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(request) > 89 * 1024 * 1024:
        raise CliError("INPUT_TOO_LARGE", "Plan and snapshot exceed the replay request limit", 2)
    return _run_worker(["--op", "replay-values"], budget, input_bytes=request)


def _same_path(first: str, second: str) -> bool:
    if first == "-" or second == "-":
        return False
    try:
        return Path(first).expanduser().resolve(strict=False) == Path(second).expanduser().resolve(strict=False)
    except OSError:
        return os.path.abspath(first).casefold() == os.path.abspath(second).casefold()


def _reject_unsafe_destination(path: str) -> None:
    target = Path(path).expanduser().absolute()
    try:
        info = target.lstat()
    except FileNotFoundError:
        return
    except OSError as exc:
        raise CliError("OUTPUT_CHECK_FAILED", "Could not inspect output destination", 8) from exc
    if target.is_symlink() or getattr(info, "st_file_attributes", 0) & getattr(__import__("stat"), "FILE_ATTRIBUTE_REPARSE_POINT", 0):
        raise CliError("UNSAFE_OUTPUT", "Refusing to replace a symbolic link or reparse point", 8)


def _target_from_context(context: dict[str, Any]) -> dict[str, Any]:
    target = _public_target(context) or {}
    target["service"] = context.get("service_key") or canonical_url(context.get("base_url", ""))
    target["adapter"] = context.get("adapter")
    return target


def _check_plan_target(plan_obj: Any, context: dict[str, Any]) -> None:
    if not isinstance(plan_obj, dict) or not ("kind" in plan_obj or "schema_version" in plan_obj):
        return
    target = plan_obj.get("target")
    if not isinstance(target, dict):
        raise CliError("INVALID_PLAN", "Versioned plan requires a target object", 2)
    service = target.get("service", target.get("base_url"))
    if not service or canonical_url(service) != canonical_url(context.get("service_key") or context.get("base_url")):
        raise CliError("PLAN_TARGET_MISMATCH", "Prepared plan belongs to another service target", 4,
                       {"field": "service"})
    if target.get("mode") != context.get("mode"):
        raise CliError("PLAN_TARGET_MISMATCH", "Prepared plan mode does not match the profile", 4,
                       {"field": "mode"})
    if target.get("game_id") != context.get("game_id"):
        raise CliError("PLAN_TARGET_MISMATCH", "Prepared plan game does not match the profile", 4,
                       {"field": "game_id"})


def _read_deadline(deadline: Any) -> float | None:
    if type(deadline) in (int, float) and math.isfinite(float(deadline)):
        return float(deadline)
    if not isinstance(deadline, str) or not deadline:
        return None
    raw = deadline.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = _datetime.datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.timestamp()


def _check_deadline(normalized: dict[str, Any], mode: str, *,
                    verified_btc_practice_board: bool = False) -> None:
    deadline = normalized.get("deadline")
    if deadline is None:
        if mode == "live":
            raise CliError("DEADLINE_UNVERIFIED", "Live submission has no verifiable deadline", 4,
                           operation_status="not_sent")
        return
    timestamp = _read_deadline(deadline)
    if timestamp is None:
        if mode == "live":
            raise CliError("DEADLINE_UNVERIFIED", "Live deadline is missing a timezone or has an unknown format", 4,
                           operation_status="not_sent")
        return
    now = time.time()
    if timestamp <= now + 0.5:
        historical_self_paced_practice = (
            timestamp <= now and mode == "practice" and verified_btc_practice_board
        )
        if not historical_self_paced_practice:
            raise CliError("DEADLINE_PASSED", "Submission deadline has passed or is too close", 4,
                           operation_status="not_sent")


def _verified_btc_practice_board(snapshot: dict[str, Any], context: dict[str, Any]) -> bool:
    """Require explicit practice proof from the successful BTC board response."""
    if context.get("adapter") != "btc" or context.get("mode") != "practice":
        return False
    responses = snapshot.get("responses")
    if not isinstance(responses, dict):
        return False
    board_response = responses.get("board")
    if not isinstance(board_response, dict) or board_response.get("ok") is not True:
        return False
    board_data = board_response.get("data")
    return isinstance(board_data, dict) and board_data.get("is_practice") is True


def _mutation_summary(context: dict[str, Any], action: str, *, api_day: int | None = None,
                      payload_digest: str | None = None, extra: str | None = None) -> str:
    day_text = ("ngày API chưa xác định (Ngày hiển thị chưa xác định)" if api_day is None
                else f"ngày API {api_day} (Ngày {api_day + 1})")
    values = [
        f"Lệnh: {action}",
        f"Profile: {context.get('profile') or context.get('name')}",
        f"Đích: {context.get('base_url')}",
        f"Mode: {context.get('mode')}",
        f"Game: {context.get('game_id')}",
        day_text,
    ]
    if payload_digest:
        values.append(f"Payload SHA-256: {payload_digest}")
    if extra:
        values.append(extra)
    return "\n".join(values)


def _raw_snapshot_target(context: dict[str, Any]) -> dict[str, Any]:
    return _target_from_context(context)


def _request_resource(client: Client, resource: str, game_id: str) -> dict[str, Any]:
    return _get(client, _RESOURCE_PATHS[resource], game_id)


def _online_snapshot(client: Client, context: dict[str, Any], budget: Budget,
                     *, strict: bool) -> tuple[dict[str, Any], dict[str, Any] | None]:
    responses: dict[str, Any] = {}
    raw_errors: dict[str, Any] = {}
    for name in ("config", "board", "day", "state"):
        path = _RESOURCE_PATHS[name]
        try:
            response = read_resource(client, name, context["game_id"])
            if response.get("status") in (401, 403):
                raise _http_failure(response, path=path)
            valid = (response.get("body_valid_json") is True and 200 <= response.get("status", 0) < 300
                     and isinstance(response.get("data"), dict))
            responses[name] = {
                "ok": valid, "status": response.get("status"), "data": response.get("data"),
                "headers": {k: v for k, v in response.get("headers", {}).items()
                            if k in {"date", "content-type"}},
            }
            if not valid:
                raw_errors[name] = {"http_status": response.get("status"),
                                    "code": "RESOURCE_INCOMPLETE"}
        except CliError as exc:
            if exc.code in {"AUTH_FAILED", "FORBIDDEN"}:
                raise
            responses[name] = {"ok": False, "status": None, "data": None,
                               "error": {"code": exc.code}}
            raw_errors[name] = {"code": exc.code}
    snapshot = {
        "schema_version": "hexudon.snapshot/v1",
        "target": _raw_snapshot_target(context),
        "responses": responses,
        "captured_at": time.time(),
        "complete_for_submit": True,
        "errors": raw_errors,
    }
    try:
        normalized = replay.normalize(snapshot)
        snapshot["consistency"] = "verified_local_checks"
        snapshot["replay_state_sha256"] = normalized["replay_state_sha256"]
    except CliError as exc:
        snapshot["complete_for_submit"] = False
        snapshot["consistency"] = "unverifiable"
        raw_errors["normalization"] = {"code": exc.code, "details": exc.details}
        normalized = None
        if strict:
            raise CliError("SNAPSHOT_INCOMPLETE", "Current server data is insufficient for full-team replay", 6,
                           {"reason": exc.code, **exc.details}) from exc
    return snapshot, normalized


def _profile_fields(args: argparse.Namespace, *, adding: bool) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for key, source in (("base_url", "base_url"), ("mode", "mode"), ("game_id", "game"),
                       ("ca_file", "ca_file"), ("proxy", "proxy"), ("adapter", "adapter")):
        value = getattr(args, source, None)
        if value is not None:
            fields[key] = value
    if getattr(args, "profile_allow_live", False) or getattr(args, "allow_live", False):
        fields["allow_live"] = True
    elif getattr(args, "profile_deny_live", False):
        fields["allow_live"] = False
    if getattr(args, "profile_allow_http", False):
        fields["allow_http"] = True
    elif getattr(args, "profile_deny_http", False):
        fields["allow_http"] = False
    if adding:
        for field_name in ("base_url", "mode", "game_id"):
            if field_name not in fields:
                raise CliError("PROFILE_FIELDS_REQUIRED", "profile add cần --base-url, --mode và --game", 2)
        fields.setdefault("adapter", "btc")
    if (getattr(args, "profile_allow_live", False) or getattr(args, "allow_live", False)) and getattr(args, "profile_deny_live", False):
        raise CliError("CONFLICTING_OPTIONS", "Dùng --allow-live hoặc --deny-live", 2)
    if getattr(args, "profile_allow_http", False) and getattr(args, "profile_deny_http", False):
        raise CliError("CONFLICTING_OPTIONS", "Dùng --allow-http hoặc --deny-http", 2)
    return fields


def _dispatch_profile(args: argparse.Namespace) -> CommandResult:
    profiles = _profile_store(args)
    if args.profile_action == "add":
        fields = _profile_fields(args, adding=True)
        profiles.add(args.name, fields)
        return CommandResult(data=profiles.show(args.name))
    if args.profile_action == "set":
        fields = _profile_fields(args, adding=False)
        if not fields:
            raise CliError("PROFILE_FIELDS_REQUIRED", "Nêu ít nhất một trường cần thay đổi", 2)
        profiles.set(args.name, fields)
        return CommandResult(data=profiles.show(args.name))
    if args.profile_action == "list":
        return CommandResult(data=profiles.list())
    if args.profile_action == "show":
        return CommandResult(data=profiles.show(args.name))
    if args.profile_action == "use":
        return CommandResult(data={"active_profile": profiles.use(args.name)})
    raise CliError("USAGE_ERROR", "Lệnh profile không hợp lệ", 2)


def _dispatch_auth(args: argparse.Namespace) -> CommandResult:
    if not args.profile:
        raise CliError("PROFILE_REQUIRED", "auth set cần chỉ rõ -p PROFILE", 2)
    if args.token_file and args.token_env:
        raise CliError("TOKEN_SOURCE_CONFLICT", "Chọn --token-file hoặc --token-env", 2)
    profiles = _profile_store(args)
    token = None
    if not args.token_file and not args.token_env:
        if _output_mode(args) == "json" or not sys.stdin.isatty():
            raise CliError("TOKEN_SOURCE_REQUIRED", "JSON/non-TTY cần --token-file hoặc --token-env", 2)
        token = getpass.getpass("Token (không hiển thị): ")
        if not token:
            raise CliError("TOKEN_REQUIRED", "Token không được để trống", 2)
        _CURRENT_SECRETS.append(token)
    result = profiles.auth(args.profile, token_file=args.token_file,
                           token_env=args.token_env, token=token)
    return CommandResult(data=result)


def _dispatch_offline(args: argparse.Namespace) -> CommandResult:
    budget = _budget(args)
    if args.command == "check":
        if args.plan == "-" and args.snapshot == "-":
            raise CliError("MULTIPLE_STDIN_INPUTS", "Chỉ một trong PLAN và SNAPSHOT có thể là '-'", 2)
        data = _run_worker(["--op", "replay-files", "--plan=" + args.plan,
                            "--snapshot=" + args.snapshot], budget,
                           inherit_stdin=args.plan == "-" or args.snapshot == "-")
        return CommandResult(data=data, meta={"snapshot_sha256": data.get("replay_state_sha256")})
    if args.command == "schema":
        schema = _schema_plan() if args.schema_kind == "plan" else _schema_output()
        return CommandResult(data={"schema": schema})
    raise CliError("USAGE_ERROR", "Lệnh offline không hợp lệ", 2)


def _resource_summary(response: dict[str, Any]) -> dict[str, Any]:
    return {"http_status": response.get("status"), "data": response.get("data"),
            "headers": response.get("headers", {})}


def _phase_from(responses: dict[str, Any]) -> tuple[str, bool]:
    aliases = {
        "selection": "selection", "selecting": "selection", "selection_open": "selection",
        "selecting_agents": "selection",
        "waiting": "waiting", "not_started": "waiting",
        "open": "open", "running": "open", "in_progress": "open",
        "finished": "finished", "complete": "finished", "completed": "finished",
    }
    candidates: list[str] = []
    for response in responses.values():
        data = response.get("data") if isinstance(response, dict) else None
        if not isinstance(data, dict):
            continue
        for key in ("phase", "gamePhase", "game_phase", "lifecycle", "status"):
            value = data.get(key)
            if isinstance(value, str):
                normalized = value.casefold().replace("-", "_").replace(" ", "_")
                canonical = aliases.get(normalized)
                if canonical is not None:
                    candidates.append(canonical)
    if not candidates:
        return "unknown", False
    state = candidates[0]
    if any(value != state for value in candidates[1:]):
        return "unknown", False
    return state, True


def _dispatch_status(args: argparse.Namespace) -> CommandResult:
    context, token = _resolve(args, mutation=False)
    budget = _budget(args)
    client = _client(context, token, budget)
    responses = {}
    for name in ("config", "day", "state"):
        path = _RESOURCE_PATHS[name]
        try:
            responses[name] = client.request("GET", path, params={"game_id": context["game_id"]})
            if responses[name].get("status") in (401, 403):
                raise _http_failure(responses[name], path=path)
        except CliError as exc:
            if exc.code in {"AUTH_FAILED", "FORBIDDEN"}:
                raise
            responses[name] = {"status": None, "data": None,
                               "error": {"code": exc.code, "message": exc.message}}
    phase, phase_known = _phase_from(responses)
    can_submit = True if phase == "open" else (False if phase in {"selection", "waiting", "finished"} else None)
    data = {
        "target": _public_target(context), "phase": phase, "phase_known": phase_known,
        "can_preflight_submit": can_submit,
        "current_day": None,
        "responses": {name: _resource_summary(resp) for name, resp in responses.items()},
        "response_semantics": {
            "submit": ("documented_200_json_object_422_validation_error_other_unknown_body_schema_unspecified"
                       if context.get("adapter") == "btc"
                       else "verified_synthetic"),
            "types": ("documented_200_json_object_422_validation_error_other_unknown_body_schema_unspecified"
                      if context.get("adapter") == "btc"
                      else "verified_synthetic"),
            "practice_reset": "unverified" if context.get("adapter") == "btc" else "verified_synthetic",
        },
    }
    day_data = responses.get("day", {}).get("data")
    if isinstance(day_data, dict):
        for key in ("day", "currentDay", "current_day", "dayIndex", "day_index"):
            if type(day_data.get(key)) is int:
                data["current_day"] = day_data[key]
                break
    warnings = []
    if any(not 200 <= r.get("status", 0) < 300 for r in responses.values()):
        warnings.append("One or more optional lifecycle resources were unavailable")
    return CommandResult(data=data, warnings=warnings, target=_public_target(context))


def _dispatch_fetch(args: argparse.Namespace) -> CommandResult:
    context, token = _resolve(args, mutation=False)
    budget = _budget(args)
    client = _client(context, token, budget)
    code = message = None
    exit_code = 0
    if args.resource == "snapshot":
        snapshot, _normalized = _online_snapshot(client, context, budget, strict=False)
        code = None
        message = None
        exit_code = 0
        if not snapshot["complete_for_submit"]:
            code, message, exit_code = "SNAPSHOT_INCOMPLETE", "Snapshot lưu được nhưng chưa đủ cho replay/submit", 6
        data = snapshot
    else:
        response = _request_resource(client, args.resource, context["game_id"])
        data = response["data"]
    saved_path = None
    if args.out:
        _reject_unsafe_destination(args.out)
        saved_path = str(atomic_json(args.out, data, overwrite=args.overwrite))
    return CommandResult(data={"resource": args.resource, "saved_path": saved_path, "result": data},
                         exit_code=exit_code if args.resource == "snapshot" else 0,
                         error_code=code if args.resource == "snapshot" else None,
                         message=message, details={"complete_for_submit": data.get("complete_for_submit")}
                         if args.resource == "snapshot" else {}, target=_public_target(context))


def _payload_from_object(plan_obj: Any) -> dict[str, Any]:
    payload = validate_plan(plan_obj)
    if isinstance(plan_obj, dict) and ("kind" in plan_obj or "schema_version" in plan_obj):
        if plan_obj.get("payload_sha256") != digest(payload):
            raise CliError("PLAN_DIGEST_MISMATCH", "Prepared plan payload digest is incorrect", 2)
    return payload


def _dispatch_check(args: argparse.Namespace) -> CommandResult:
    budget = _budget(args)
    if args.plan == "-" and args.snapshot == "-":
        raise CliError("MULTIPLE_STDIN_INPUTS", "Chỉ một trong PLAN và SNAPSHOT có thể là '-'", 2)
    data = _run_worker(["--op", "replay-files", "--plan=" + args.plan,
                        "--snapshot=" + args.snapshot], budget,
                       inherit_stdin=args.plan == "-" or args.snapshot == "-")
    return CommandResult(data=data, meta={"replay_state_sha256": data.get("replay_state_sha256")})


def _dispatch_prepare(args: argparse.Namespace) -> CommandResult:
    context, token = _resolve(args, mutation=False)
    budget = _budget(args)
    plan_obj = _load_plan(args.plan, budget)
    _check_plan_target(plan_obj, context)
    payload = _payload_from_object(plan_obj)
    if payload["game_id"] != context["game_id"]:
        raise CliError("PLAN_TARGET_MISMATCH", "Plan game_id differs from selected profile", 4,
                       {"field": "game_id"})
    if _same_path(args.plan, args.out):
        raise CliError("INPUT_OUTPUT_SAME", "Input plan and output file must be different", 2)
    client = _client(context, token, budget)
    snapshot, _normalized = _online_snapshot(client, context, budget, strict=True)
    validation = _replay_values(plan_obj, snapshot, budget)
    prepared = {
        "kind": "plan", "schema_version": "hexudon.plan/v1",
        "target": {"service": context.get("service_key") or canonical_url(context["base_url"]),
                   "mode": context["mode"], "game_id": context["game_id"]},
        "payload": payload, "payload_sha256": digest(payload),
        "snapshot_sha256": validation["replay_state_sha256"],
        "prepared_at": _datetime.datetime.now(_datetime.timezone.utc).isoformat(timespec="seconds"),
        "validation": validation,
    }
    _reject_unsafe_destination(args.out)
    saved = atomic_json(args.out, prepared, overwrite=False)
    return CommandResult(data={"prepared_path": str(saved), "target": prepared["target"],
                               "payload_sha256": prepared["payload_sha256"],
                               "snapshot_sha256": prepared["snapshot_sha256"],
                               "validation": validation}, target=_public_target(context))


def _classify_fixture(response: dict[str, Any]) -> str:
    status = response.get("status")
    if response.get("body_valid_json") is not True:
        return "unknown"
    data = response.get("data")
    if not isinstance(data, dict):
        return "unknown"
    if status is not None and 200 <= status < 300 and data.get("ok") is True:
        return "accepted"
    if (status is not None and 400 <= status < 500 and data.get("ok") is False
            and any(key in data for key in ("error", "detail", "code", "message"))):
        return "rejected"
    return "unknown"


def _has_btc_failure_signal(value: Any) -> bool:
    """Detect explicit negative outcomes without interpreting arbitrary text."""
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = str(key).casefold().replace("-", "_")
            if normalized in {"ok", "success", "accepted"}:
                if type(child) is not bool or child is False:
                    return True
            if normalized in {"rejected", "failed"} and child is True:
                return True
            if normalized in {"status", "result", "outcome"} and isinstance(child, str):
                state = re.sub(r"[\s-]+", "_", child.strip().casefold())
                if state in {
                    "error", "fail", "failed", "failure", "denied", "rejected", "reject",
                    "pending", "processing", "unknown", "in_progress", "queued", "running",
                }:
                    return True
            if normalized in {"error", "errors", "failure", "failures", "exception", "detail"}:
                if child not in (None, "", [], {}):
                    return True
            if isinstance(child, (dict, list)) and _has_btc_failure_signal(child):
                return True
    elif isinstance(value, list):
        return any(_has_btc_failure_signal(child) for child in value)
    return False


def _has_btc_success_signal(value: Any) -> bool:
    """Identify success claims that would contradict a documented 422 rejection."""
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = str(key).casefold().replace("-", "_")
            if normalized in {"ok", "success", "accepted"}:
                if type(child) is not bool or child is True:
                    return True
            if isinstance(child, (dict, list)) and _has_btc_success_signal(child):
                return True
    elif isinstance(value, list):
        return any(_has_btc_success_signal(child) for child in value)
    return False


def _is_openapi_validation_error(value: Any) -> bool:
    """Match the documented FastAPI HTTPValidationError response shape."""
    if not isinstance(value, dict):
        return False
    detail = value.get("detail")
    if not isinstance(detail, list) or not detail:
        return False
    return all(
        isinstance(item, dict)
        and isinstance(item.get("loc"), list)
        and isinstance(item.get("msg"), str)
        and isinstance(item.get("type"), str)
        for item in detail
    )


def _classify_btc(response: dict[str, Any]) -> str:
    """Classify only outcomes supported by the BTC OpenAPI contract.

    The API documents HTTP 200 as success but leaves its response schema empty.
    A JSON object with no explicit failure is therefore accepted; contradictions,
    undocumented success codes, and unrecognized validation bodies stay unknown.
    """
    status = response.get("status")
    if response.get("body_valid_json") is not True:
        return "unknown"
    data = response.get("data")
    if status == 200 and isinstance(data, dict):
        return "unknown" if _has_btc_failure_signal(data) else "accepted"
    if status == 422 and _is_openapi_validation_error(data) and not _has_btc_success_signal(data):
        return "rejected"
    return "unknown"


def _post_once(context: dict[str, Any], token: str, budget: Budget, ledger: Ledger,
               kind: str, payload: dict[str, Any], path: str, args: argparse.Namespace,
               *, ack_ids: list[str] | None = None, preflight=None) -> CommandResult:
    client = _client(context, token, budget)
    replace_id = getattr(args, "replace_receipt", None)
    replace = bool(getattr(args, "replace", False))
    keep_payload = bool(getattr(args, "keep_payload", False))
    operation_id = None
    with ledger.lock(context, budget):
        if preflight is not None:
            preflight()
        # The lean URL target and a later saved profile can be proven to use
        # the same service-bound token file while retaining different legacy
        # auth_ref values. Guard those deterministic source aliases before
        # creating a receipt under the primary profile lineage.
        aliases = set(context.get("receipt_aliases", ()))
        # Refresh under the service/game ledger lock. A profile may have been
        # added after target resolution, and multiple saved names may bind the
        # same normalized file source with different historical auth_refs.
        if context.get("_credential_source"):
            from .runner.practice import _receipt_aliases_for_context
            aliases.update(_receipt_aliases_for_context(context))
        aliases.discard(context.get("auth_ref"))
        if isinstance(aliases, (set, list, tuple)):
            for alias in sorted(aliases):
                if not isinstance(alias, str) or not alias:
                    raise CliError("INVALID_CONTEXT", "Credential receipt alias is invalid", 8,
                                   operation_status="not_sent")
                alias_context = copy.deepcopy(context)
                alias_context["auth_ref"] = alias
                alias_context["receipt_aliases"] = []
                try:
                    ledger.guard(alias_context, kind, payload)
                except CliError as exc:
                    required = exc.details.get("required_ack_ids") if isinstance(exc.details, dict) else None
                    receipt_id = required[0] if exc.code == "UNKNOWN_OUTCOME_HOLD" and required else None
                    raise CliError(exc.code, exc.message, exc.exit_code, exc.details,
                                   operation_status=exc.operation_status,
                                   operation_id=receipt_id) from exc
        ledger.guard(context, kind, payload, ack_ids=ack_ids, replace=replace,
                     replace_id=replace_id)
        # One mutation Budget covers lock acquisition, final preflight, replay,
        # and the network POST. Check it again before persisting the intent.
        budget.check()
        operation_id = ledger.intent(context, kind, payload, ack_ids=ack_ids,
                                     replace=replace, replace_id=replace_id,
                                     keep_payload=keep_payload, request_path=path)
        try:
            response = client.request("POST", path, body=copy.deepcopy(payload))
        except BaseException as exc:
            # Once intent is committed, any worker/transport failure is unknown.
            message = {"code": getattr(exc, "code", type(exc).__name__),
                       "message": sanitize(str(exc), _CURRENT_SECRETS)}
            if isinstance(exc, CliError):
                message["details"] = sanitize(exc.details, _CURRENT_SECRETS)
                if exc.operation_status == "not_sent":
                    try:
                        receipt = ledger.finish(operation_id, "not_sent",
                                                error=sanitize(message, _CURRENT_SECRETS))
                    except BaseException as persist_exc:
                        raise CliError("LOCAL_PERSIST_FAILED_BEFORE_DISPATCH",
                                       "Request was not dispatched and its receipt could not be finalized", 8,
                                       {"receipt_id": operation_id}, operation_status="not_sent",
                                       operation_id=operation_id) from persist_exc
                    raise CliError(exc.code, exc.message, exc.exit_code, exc.details,
                                   operation_status="not_sent", operation_id=operation_id) from exc
            try:
                ledger.finish(operation_id, "unknown", error=sanitize(message, _CURRENT_SECRETS))
            except CliError:
                pass
            raise CliError("MUTATION_UNKNOWN", "The server may or may not have applied the request", 7,
                           {"receipt_id": operation_id}, operation_status="unknown",
                           operation_id=operation_id) from exc
        outcome = (_classify_btc(response) if context.get("adapter") == "btc"
                   else _classify_fixture(response))
        safe_response = sanitize({k: response.get(k) for k in ("status", "data", "headers", "body_valid_json")},
                                 _CURRENT_SECRETS)
        try:
            receipt = ledger.finish(operation_id, outcome, response=safe_response)
        except BaseException as exc:
            if outcome in {"accepted", "rejected"}:
                code = "LOCAL_PERSIST_FAILED_AFTER_ACCEPT" if outcome == "accepted" else "LOCAL_PERSIST_FAILED_AFTER_REJECT"
                exit_code = 8
                raise CliError(code, "The response is known but the local receipt could not be saved", exit_code,
                               {"http_status": response.get("status")}, operation_status=outcome,
                               operation_id=operation_id) from exc
            raise CliError("MUTATION_UNKNOWN", "The response outcome is unknown and could not be journaled", 7,
                           operation_status="unknown", operation_id=operation_id) from exc
    data = {"receipt": receipt, "response": safe_response}
    target = _public_target(context)
    if outcome == "accepted":
        return CommandResult(data=data, operation_status="accepted", operation_id=operation_id,
                             target=target, meta={"payload_sha256": digest(payload)})
    if outcome == "rejected":
        status = response.get("status")
        exit_code = 3 if status in (401, 403) else (4 if status in (409, 422) else 6)
        return CommandResult(data=data, exit_code=exit_code, error_code="API_REJECTED",
                             message=("The BTC API returned its documented validation error"
                                      if context.get("adapter") == "btc"
                                      else "The fixture service explicitly rejected the mutation"),
                             details={"http_status": status}, operation_status="rejected",
                             operation_id=operation_id, target=target,
                             meta={"payload_sha256": digest(payload)})
    return CommandResult(data=data, exit_code=7, error_code="MUTATION_UNKNOWN",
                         message="The service response did not establish acceptance or rejection; inspect the receipt",
                         details={"http_status": response.get("status")},
                         operation_status="unknown", operation_id=operation_id, target=target,
                         meta={"payload_sha256": digest(payload)})


def _explicit_selection_closed(data: Any) -> bool:
    if not isinstance(data, dict):
        return False
    false_keys = {"selectionOpen", "selection_open", "canSelectTypes", "can_select_types",
                  "typeSelectionOpen", "type_selection_open"}
    true_keys = {"selectionClosed", "selection_closed", "typesLocked", "types_locked"}
    stack = [data]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if any(node.get(k) is False for k in false_keys) or any(node.get(k) is True for k in true_keys):
                return True
            stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
        elif isinstance(node, list):
            stack.extend(v for v in node if isinstance(v, (dict, list)))
    return False


def _known_agent_count(data: Any) -> int | None:
    counts: set[int] = set()
    stack = [data]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key in ("agentCount", "agent_count", "numAgents", "num_agents"):
                value = node.get(key)
                if type(value) is int and 3 <= value <= 8:
                    counts.add(value)
            for key in ("agents", "myAgents", "my_agents", "teamAgents", "team_agents"):
                value = node.get(key)
                if isinstance(value, list) and 3 <= len(value) <= 8:
                    counts.add(len(value))
            stack.extend(value for value in node.values() if isinstance(value, (dict, list)))
        elif isinstance(node, list):
            stack.extend(value for value in node if isinstance(value, (dict, list)))
    if len(counts) > 1:
        raise CliError("TEAM_COUNT_CONFLICT", "Config has conflicting team agent counts", 6)
    return next(iter(counts)) if counts else None


def _types_preflight(client: Client, context: dict[str, Any], expected_count: int) -> int | None:
    config_path = _RESOURCE_PATHS["config"]
    response = client.request("GET", config_path, params={"game_id": context["game_id"]})
    status = response.get("status")
    if status in (401, 403):
        raise _http_failure(response, path=config_path)
    config_data = response.get("data") if isinstance(response.get("data"), dict) else None
    if status is not None and 200 <= status < 300 and not response.get("body_valid_json"):
        raise CliError("PROTOCOL_UNRECOGNIZED", "Config response was not valid JSON", 6)
    if config_data is not None:
        if _explicit_selection_closed(config_data):
            raise CliError("SELECTION_CLOSED", "The server reports that type selection is closed", 4,
                           operation_status="not_sent")
        count = _known_agent_count(config_data)
        if count is not None and count != expected_count:
            raise CliError("TEAM_COUNT_MISMATCH", "Type vector length differs from the authenticated team", 4,
                           {"expected": count, "actual": expected_count}, operation_status="not_sent")
    elif status not in (409, 404):
        raise _http_failure(response, path=config_path)

    day_response = client.request("GET", _RESOURCE_PATHS["day"],
                                  params={"game_id": context["game_id"]})
    if day_response.get("status") in (401, 403):
        raise _http_failure(day_response, path=_RESOURCE_PATHS["day"])
    day_status = day_response.get("status")
    if day_status not in (409, 404) and not 200 <= (day_status or 0) < 300:
        raise _http_failure(day_response, path=_RESOURCE_PATHS["day"])
    if day_status not in (409, 404) and not day_response.get("body_valid_json"):
        raise CliError("PROTOCOL_UNRECOGNIZED", "Day response was not valid JSON", 6)
    day_data = day_response.get("data") if isinstance(day_response.get("data"), dict) else {}
    for key in ("day", "currentDay", "current_day", "dayIndex", "day_index"):
        value = day_data.get(key)
        if type(value) is int and value >= 0:
            raise CliError("SELECTION_CLOSED",
                           "The server has opened a day; vehicle types must be selected before the match",
                           4, {"day": value}, operation_status="not_sent")
    return None


def _parse_types(value: str) -> list[int]:
    if not isinstance(value, str):
        raise CliError("INVALID_TYPES", "Types must be comma-separated integers", 2)
    fields = [part.strip() for part in value.split(",")]
    if not 3 <= len(fields) <= 8 or any(not re.fullmatch(r"[01]", part) for part in fields):
        raise CliError("INVALID_TYPES", "Types need 3 to 8 values, each 0 or 1", 2)
    return [int(part) for part in fields]


def _dispatch_types(args: argparse.Namespace) -> CommandResult:
    context, token = _resolve(args, mutation=True)
    _require_mutation_adapter(context, "types")
    if context["mode"] == "live" and (not context.get("allow_live") or not args.allow_live):
        raise CliError("LIVE_PERMISSION_REQUIRED", "Live types need profile allow-live and command --allow-live", 4,
                       operation_status="not_sent")
    types = _parse_types(args.types)
    payload = {"game_id": context["game_id"], "types": types}
    budget = _budget(args)
    client = _client(context, token, budget)

    def preflight():
        return _types_preflight(client, context, len(types))

    if (_output_mode(args) == "json" or not sys.stdin.isatty()) and not args.yes:
        _require_confirmation(args, "")
    api_day = preflight()
    _require_confirmation(args, _mutation_summary(context, "types", api_day=api_day,
                                                   payload_digest=digest(payload), extra=f"types={types}"), budget)

    def locked_preflight():
        final_api_day = preflight()
        if api_day is not None and final_api_day is not None and final_api_day != api_day:
            raise CliError("DAY_CHANGED", "API day changed during type-selection confirmation", 4,
                           operation_status="not_sent")

    return _post_once(context, token, budget, Ledger(), "types", payload,
                       "/api/game/agent-types", args,
                       ack_ids=_split_ids(args.ack_unknown), preflight=locked_preflight)


def _submit_path(mode: str) -> str:
    paths = {"practice": "/api/game/practice/actions",
             "competitive": "/api/game/competitive/actions",
             "live": "/api/game/actions"}
    try:
        return paths[mode]
    except KeyError as exc:
        raise CliError("INVALID_MODE", "Unsupported submission mode", 2) from exc


def _dispatch_submit(args: argparse.Namespace) -> CommandResult:
    context, token = _resolve(args, mutation=True)
    _require_mutation_adapter(context, "submit")
    if context["mode"] == "live" and (not context.get("allow_live") or not args.allow_live):
        raise CliError("LIVE_PERMISSION_REQUIRED", "Live submit needs profile allow-live and command --allow-live", 4,
                       operation_status="not_sent")
    budget = _budget(args)
    plan_obj = _load_plan(args.plan, budget)
    _check_plan_target(plan_obj, context)
    payload = _payload_from_object(plan_obj)
    if payload["game_id"] != context["game_id"]:
        raise CliError("PLAN_TARGET_MISMATCH", "Plan game_id differs from selected profile", 4,
                       {"field": "game_id"}, operation_status="not_sent")
    if (_output_mode(args) == "json" or not sys.stdin.isatty()) and not args.yes:
        _require_confirmation(args, "")
    client = _client(context, token, budget)
    initial_snapshot, _initial_normalized = _online_snapshot(client, context, budget, strict=True)
    initial_replay = _replay_values(plan_obj, initial_snapshot, budget)
    _require_confirmation(args, _mutation_summary(context, "submit", api_day=payload["day"],
                                                   payload_digest=digest(payload)), budget)
    path = _submit_path(context["mode"])
    ledger = Ledger()

    def final_preflight():
        final_snapshot, final_normalized = _online_snapshot(client, context, budget, strict=True)
        if final_normalized is None:
            raise CliError("SNAPSHOT_INCOMPLETE", "Current state is not sufficient for replay", 6,
                           operation_status="not_sent")
        final_replay = _replay_values(plan_obj, final_snapshot, budget)
        if final_replay["replay_state_sha256"] != initial_replay["replay_state_sha256"]:
            raise CliError("STATE_CHANGED", "Server replay state changed after confirmation; no POST was sent", 4,
                           {"before": initial_replay["replay_state_sha256"],
                            "after": final_replay["replay_state_sha256"]}, operation_status="not_sent")
        if final_replay["day"] != payload["day"]:
            raise CliError("DAY_CHANGED", "Current API day changed after confirmation", 4,
                           operation_status="not_sent")
        _check_deadline(
            final_normalized, context["mode"],
            verified_btc_practice_board=_verified_btc_practice_board(final_snapshot, context),
        )
        budget.check()

    return _post_once(context, token, budget, ledger, "submit", payload, path, args,
                      ack_ids=_split_ids(args.ack_unknown), preflight=final_preflight)


def _dispatch_reset(args: argparse.Namespace) -> CommandResult:
    context, token = _resolve(args, mutation=True)
    if context.get("mode") != "practice":
        raise CliError("PRACTICE_REQUIRED", "practice reset requires a practice profile", 4,
                       operation_status="not_sent")
    _require_mutation_adapter(context, "practice_reset")
    payload = {"game_id": context["game_id"]}
    budget = _budget(args)
    _require_confirmation(args, _mutation_summary(context, "practice reset",
                                                   payload_digest=digest(payload),
                                                   extra="Tác động toàn lượt luyện tập."), budget)
    return _post_once(context, token, budget, Ledger(), "practice_reset", payload,
                      "/api/game/practice/reset", args,
                      ack_ids=_split_ids(args.ack_unknown))


def _local_profile_context(args: argparse.Namespace) -> dict[str, Any]:
    """Resolve the saved identity scope for local ledger-only commands."""
    if not args.profile:
        raise CliError("PROFILE_REQUIRED", "Nêu rõ --profile cho thao tác receipt/run cục bộ", 2)
    if any(getattr(args, key, None) is not None for key in
           ("base_url", "mode", "game", "token_file", "token_env")):
        raise CliError("LOCAL_TARGET_OVERRIDE_FORBIDDEN",
                       "Thao tác receipt/run cục bộ dùng target đã lưu trong profile", 2)
    profile = _profile_store(args).show(args.profile)
    context = dict(profile)
    context["profile"] = profile["name"]
    context["service_key"] = profile.get("target_fingerprint", {}).get("service")
    return context


def _dispatch_receipts(args: argparse.Namespace) -> CommandResult:
    ledger = Ledger()
    action = args.receipt_action
    if action == "list":
        return CommandResult(data={"receipts": ledger.list()})
    if action == "show":
        record = ledger.show(args.id)
        if record is None:
            raise CliError("RECEIPT_NOT_FOUND", "Không có receipt với ID này", 4)
        return CommandResult(data={"receipt": record})
    if action == "acknowledge":
        ids = _split_ids(args.id)
        context = _local_profile_context(args)
        if not args.reason.strip():
            raise CliError("REASON_REQUIRED", "Cần nêu lý do acknowledge", 2)
        summary = _mutation_summary(context, "acknowledge local types receipt",
                                    extra=f"Receipt IDs: {', '.join(ids or [])}\nLý do: {args.reason.strip()}\nChỉ ghi metadata cục bộ; không gửi yêu cầu tới máy chủ.")
        _require_confirmation(args, summary)
        data = ledger.acknowledge(ids or [], args.reason, context)
        return CommandResult(data=data, target=_public_target(context))
    if action == "inspect":
        record = ledger.show(args.id)
        if record is None:
            raise CliError("RECEIPT_NOT_FOUND", "Không có receipt với ID này", 4)
        if not args.profile:
            raise CliError("PROFILE_REQUIRED", "receipts inspect cần nêu rõ -p PROFILE", 2)
        context, token = _resolve(args, mutation=False)
        checks = {
            "service": canonical_url(record.get("service", "")) == canonical_url(context.get("base_url", "")),
            "game_id": str(record.get("game_id")) == str(context.get("game_id")),
            "auth_ref": record.get("auth_ref") == context.get("auth_ref"),
            "mode": record.get("mode") == context.get("mode"),
        }
        if not all(checks.values()):
            raise CliError("RECEIPT_SCOPE_MISMATCH", "Profile target/credential does not match this receipt", 4,
                           {"scope_match": checks})
        response = None
        observation_error = None
        try:
            response = _client(context, token, _budget(args)).request(
                "GET", _RESOURCE_PATHS["history"], params={"game_id": context["game_id"]})
        except CliError as exc:
            observation_error = {"code": exc.code, "message": exc.message,
                                 "details": sanitize(exc.details, _CURRENT_SECRETS)}
        if response is not None and response.get("status") in (401, 403):
            observation_error = {"code": "AUTH_FAILED" if response.get("status") == 401 else "FORBIDDEN",
                                 "http_status": response.get("status")}
        available = (response is not None and response.get("body_valid_json") is True
                     and response.get("status") is not None
                     and 200 <= response["status"] < 300)
        data = {
            "receipt": record,
            "history_observation": sanitize(response, _CURRENT_SECRETS) if response is not None else None,
            "history_available": available,
            "observation_error": observation_error,
            "interpretation": "Read-only history observation; does not establish this receipt's outcome.",
        }
        warnings = [] if available else ["History was unavailable or inconclusive; local receipt status is unchanged."]
        return CommandResult(data=data, warnings=warnings, target=_public_target(context))
    raise CliError("USAGE_ERROR", "Lệnh receipts không hợp lệ", 2)


def _dispatch_runs(args: argparse.Namespace) -> CommandResult:
    context = _local_profile_context(args)
    if context.get("mode") != "practice":
        raise CliError("PRACTICE_REQUIRED", "runs new chỉ dùng cho profile practice", 4)
    ids = _split_ids(args.ack_reset)
    summary = _mutation_summary(context, "declare local practice run",
                                extra=(f"Reset receipt IDs: {', '.join(ids or [])}" if ids else "External reset: declared")
                                + f"\nLý do: {args.reason.strip()}\nChỉ cập nhật ledger cục bộ; không gửi yêu cầu tới máy chủ.")
    _require_confirmation(args, summary)
    data = Ledger().new_run(context, args.reason, ack_reset_ids=ids,
                            external_reset=bool(args.external_reset))
    return CommandResult(data=data, target=_public_target(context))


def _dispatch_doctor(args: argparse.Namespace) -> CommandResult:
    store = _profile_store(args)
    ledger = Ledger()
    data: dict[str, Any] = {
        "package_version": __version__,
        "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "config_path": str(store.path),
        "config_exists": store.path.exists(),
        "state_path": str(ledger.state_dir),
        "ledger_exists": ledger.db_path.exists(),
        "state_parent_writable": os.access(ledger.state_dir if ledger.state_dir.exists()
                                           else ledger.state_dir.parent, os.W_OK),
        "keyring_module_available": importlib.util.find_spec("keyring") is not None,
    }
    try:
        loaded = store.load()
        data["profile_count"] = len(loaded["profiles"])
        data["active_profile"] = loaded["active_profile"]
        selected = args.profile or os.environ.get("HEXUDON_PROFILE") or loaded["active_profile"]
    except CliError as exc:
        data["configuration_error"] = {"code": exc.code, "message": exc.message}
        selected = args.profile or os.environ.get("HEXUDON_PROFILE")
    if selected:
        try:
            context, token = _resolve(args, mutation=False)
            saved = store.show(context["profile"])
            adapter = context.get("adapter")
            if adapter == "btc":
                readiness = "btc_types_submit_supported_reset_blocked"
            elif adapter == "fixture-v1" and _loopback_service(context.get("base_url", "")):
                readiness = "synthetic_loopback_only"
            else:
                readiness = "writes_unsupported"
            data["target"] = _public_target(context)
            data["credential_source"] = saved.get("credential_source")
            data["mutation_readiness"] = readiness
            data["principal_identity"] = "not inferred from bearer token"
            responses: dict[str, Any] = {}
            client = _client(context, token, _budget(args))
            for resource in ("config", "day"):
                try:
                    response = client.request("GET", _RESOURCE_PATHS[resource],
                                              params={"game_id": context["game_id"]})
                    responses[resource] = {
                        "http_status": response.get("status"),
                        "json_body": response.get("body_valid_json"),
                    }
                except CliError as exc:
                    responses[resource] = {"error": exc.code}
            data["limited_read_checks"] = responses
        except CliError as exc:
            data["profile_resolution"] = {"code": exc.code, "message": exc.message,
                                          "details": sanitize(exc.details, _CURRENT_SECRETS)}
            data["mutation_readiness"] = "unknown"
    else:
        data["target"] = None
        data["mutation_readiness"] = "no profile selected"
    return CommandResult(data=data, target=data.get("target"))


def _command_name(args: argparse.Namespace) -> str:
    command = getattr(args, "command", None)
    if command in {"profile", "auth", "practice", "receipts", "runs", "schema", "host"}:
        child_name = {
            "profile": "profile_action", "auth": "auth_action", "practice": "practice_action",
            "receipts": "receipt_action", "runs": "runs_action", "schema": "schema_kind",
            "host": "host_action",
        }[command]
        child = getattr(args, child_name, None)
        return f"{command} {child}" if child else command
    return command or ""


def _dispatch(args: argparse.Namespace) -> CommandResult:
    if args.command == "host":
        from .host.commands import dispatch as _dispatch_host
        return CommandResult(data=_dispatch_host(args))
    if args.command == "profile":
        return _dispatch_profile(args)
    if args.command == "auth":
        return _dispatch_auth(args)
    if args.command == "status":
        return _dispatch_status(args)
    if args.command == "run":
        from .runner.commands import dispatch as _dispatch_run
        return CommandResult(data=_dispatch_run(args))
    if args.command == "fetch":
        return _dispatch_fetch(args)
    if args.command == "check":
        return _dispatch_check(args)
    if args.command == "schema":
        return _dispatch_offline(args)
    if args.command == "prepare":
        return _dispatch_prepare(args)
    if args.command == "submit":
        return _dispatch_submit(args)
    if args.command == "types":
        return _dispatch_types(args)
    if args.command == "practice":
        return _dispatch_reset(args)
    if args.command == "receipts":
        return _dispatch_receipts(args)
    if args.command == "runs":
        return _dispatch_runs(args)
    if args.command == "doctor":
        return _dispatch_doctor(args)
    raise CliError("USAGE_ERROR", "Lệnh không được hỗ trợ", 2)


def _help_requested(argv: list[str]) -> bool:
    i = 0
    while i < len(argv):
        token = argv[i]
        if token == "--":
            return False
        name = token.split("=", 1)[0] if token.startswith("--") else token
        if name in _VALUE_OPTIONS and "=" not in token:
            i += 2 if i + 1 < len(argv) else 1
            continue
        if token in ("-h", "--help"):
            return True
        i += 1
    return False


def _version_requested(argv: list[str]) -> bool:
    i = 0
    while i < len(argv):
        token = argv[i]
        if token == "--":
            return False
        name = token.split("=", 1)[0] if token.startswith("--") else token
        if name in _VALUE_OPTIONS and "=" not in token:
            i += 2 if i + 1 < len(argv) else 1
            continue
        if token == "--version":
            return True
        i += 1
    return False


def _language_from_argv(argv: list[str]) -> str:
    i = 0
    language = "vi"
    while i < len(argv):
        token = argv[i]
        if token == "--":
            break
        if token.startswith("--lang="):
            value = token.split("=", 1)[1]
            if value in {"vi", "en"}:
                language = value
            i += 1
            continue
        if token == "--lang" and i + 1 < len(argv):
            value = argv[i + 1]
            if value in {"vi", "en"}:
                language = value
            i += 2
            continue
        name = token.split("=", 1)[0] if token.startswith("--") else token
        if name in _VALUE_OPTIONS and "=" not in token:
            i += 2 if i + 1 < len(argv) else 1
        else:
            i += 1
    return language


def _help_text(command: str | None, language: str) -> str:
    key = command or "root"
    table = _HELP_TEXT_EN if language == "en" else _HELP_TEXT
    return table.get(key, table.get("root", _HELP_TEXT["root"]))


def _utf8_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper) and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="strict")
            except (OSError, ValueError):
                pass


def main(argv: list[str] | None = None) -> int:
    """Run the `hex` command. Returns an OS exit code and never raises CLI errors."""
    _utf8_streams()
    _CURRENT_SECRETS.clear()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    output_mode = "json" if _machine_mode(raw_argv) else "text"
    language = _language_from_argv(raw_argv)
    command_hint = _guess_command(raw_argv)

    if _help_requested(raw_argv):
        help_text = _help_text(command_hint, language)
        if output_mode == "json":
            return _emit(CommandResult(data={"help_text": help_text}), command_hint or "help",
                         output_mode, language)
        sys.stdout.write(help_text)
        return 0
    if _version_requested(raw_argv):
        if output_mode == "json":
            return _emit(CommandResult(data={"version": __version__}), "version", output_mode, language)
        sys.stdout.write(f"hex {__version__}\n")
        return 0
    if not raw_argv:
        help_text = _help_text(None, language)
        if output_mode == "json":
            return _emit(CommandResult(data={"help_text": help_text}), "help", output_mode, language)
        sys.stdout.write(help_text)
        return 0

    command = command_hint
    try:
        _reject_duplicate_options(raw_argv)
        normalized = _extract_globals(raw_argv)
        parser = _build_parser()
        args = parser.parse_args(normalized)
        command = _command_name(args)
        output_mode = _output_mode(args)
        result = _dispatch(args)
        if args.command == "schema" and output_mode == "text":
            schema = result.data.get("schema")
            sys.stdout.write(json.dumps(schema, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
            return result.exit_code
        return _emit(result, command, output_mode, args.lang)
    except CliError as exc:
        if command is None:
            command = _guess_command(raw_argv)
        operation_status = exc.operation_status
        operation_id = exc.operation_id
        if operation_status is None and command in {"submit", "types", "practice reset"}:
            operation_status = "not_sent"
        result = CommandResult(exit_code=exc.exit_code, error_code=exc.code,
                               message=exc.message, details=sanitize(exc.details, _CURRENT_SECRETS),
                               operation_status=operation_status, operation_id=operation_id)
        try:
            return _emit(result, command, output_mode, language)
        except BrokenPipeError:
            return exc.exit_code
    except KeyboardInterrupt:
        status = "not_sent" if command in {"submit", "types", "practice reset"} else None
        result = CommandResult(exit_code=130, error_code="INTERRUPTED",
                               message="Đã hủy trước khi hoàn tất.", operation_status=status)
        try:
            return _emit(result, command, output_mode, language)
        except BrokenPipeError:
            return 130
    except BrokenPipeError:
        return 8
    except Exception as exc:
        result = CommandResult(exit_code=8, error_code="INTERNAL_ERROR",
                               message="An unexpected local error occurred; no diagnostic data was exposed.",
                               details={"exception_type": type(exc).__name__},
                               operation_status="not_sent" if command in {"submit", "types", "practice reset"} else None)
        try:
            return _emit(result, command, output_mode, language)
        except BrokenPipeError:
            return 8
