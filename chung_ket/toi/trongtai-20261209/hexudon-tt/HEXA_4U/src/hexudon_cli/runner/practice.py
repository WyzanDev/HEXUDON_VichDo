"""BTC practice coordinator for the lean command line.

The coordinator owns phase handling and solver execution. All HTTP writes still
go through the CLI's transport, replay, ledger, and one-shot mutation boundary.
"""
from __future__ import annotations

import copy
import ipaddress
import json
import os
import sys
import tempfile
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from .. import cli as backend
from ..contracts import canonical_url
from ..errors import CliError
from ..ledger import Ledger
from ..profiles import Profiles
from ..transport import Budget
from .config import load_solver, parse_solver_output
from .process import ProcessFailure, run_process


def _error(code: str, message: str, exit_code: int = 6, *, operation_status=None) -> None:
    raise CliError(code, message, exit_code, operation_status=operation_status)


def _is_url(value: str) -> bool:
    try:
        parts = urlsplit(value)
        return parts.scheme in {"http", "https"} and bool(parts.hostname)
    except ValueError:
        return False


def _path_key(value: str) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(Path(value).expanduser())))


def _matching_file_profiles(store, service_url: str, token_file: str):
    service = canonical_url(service_url)
    wanted = _path_key(token_file)
    matches = []
    service_profiles = []
    credentials = store.get("credential_refs", {})
    for profile in store.get("profiles", {}).values():
        if canonical_url(profile["base_url"]) != service:
            continue
        service_profiles.append(profile["name"])
        entry = credentials.get(profile.get("auth_ref"))
        if (isinstance(entry, dict) and entry.get("kind") == "file"
                and _path_key(entry.get("source", "")) == wanted
                and entry.get("service_key") == service):
            matches.append(profile["name"])
    return matches, service_profiles


def _resolve_target(args, *, temporary_root: Path | None = None):
    """Resolve one BTC practice identity without changing the user's profile store."""
    profiles = Profiles(path=getattr(args, "config", None))
    name = args.target
    token_file = getattr(args, "token_file", None)
    overrides = {"game": args.game} if getattr(args, "game", None) is not None else {}
    if token_file:
        overrides["token_file"] = token_file

    if _is_url(name):
        base_url = canonical_url(name)
        if token_file:
            # Profiles.resolve hashes the absolute source string verbatim.
            # Canonicalize it before resolving so direct URLs and saved file
            # bindings share the same stable lineage across invocations.
            token_file = _path_key(token_file)
            overrides["token_file"] = token_file
            if temporary_root is None:
                _error("TARGET_CREDENTIAL_REQUIRED", "A URL target needs --token-file", 2)
            if not getattr(args, "game", None):
                _error("GAME_REQUIRED", "A direct URL target requires --game", 2)
            store = profiles.load()
            matched, service_profiles = _matching_file_profiles(store, base_url, token_file)
            if len(matched) > 1:
                _error("TARGET_AMBIGUOUS", "Several saved profiles bind this URL to the same credential source", 2)
            if matched:
                profile_name = matched[0]
                context, token = profiles.resolve(profile_name, mutation=True,
                                                   overrides={"game": args.game}, noninteractive=True)
            elif service_profiles:
                _error("CREDENTIAL_BINDING_UNPROVEN",
                       "This URL already has a saved credential binding; use its profile or matching token file", 4)
            else:
                temp_profiles = Profiles(path=temporary_root / "target.json")
                temp_profiles.add("lean-url", {"base_url": base_url, "mode": "practice",
                                                "game_id": args.game, "adapter": "btc",
                                                "allow_http": _is_loopback(base_url)})
                context, token = temp_profiles.resolve("lean-url", mutation=True,
                                                       overrides={"game": args.game,
                                                                  "token_file": token_file},
                                                       noninteractive=True)
                profile_name = "lean-url"
        else:
            store = profiles.load()
            matches = [item["name"] for item in store["profiles"].values()
                       if canonical_url(item["base_url"]) == base_url]
            if not matches:
                _error("TARGET_CREDENTIAL_REQUIRED", "This URL has no saved credential; supply --token-file", 2)
            if len(matches) != 1:
                _error("TARGET_AMBIGUOUS", "More than one saved profile matches this URL", 2)
            profile_name = matches[0]
            context, token = profiles.resolve(profile_name, mutation=True, overrides=overrides,
                                               noninteractive=True)
            if context["base_url"] != base_url:
                _error("TARGET_MISMATCH", "Resolved profile does not match the requested URL", 4)
    else:
        profile_name = name
        if token_file:
            store = profiles.load()
            profile = store.get("profiles", {}).get(profile_name.casefold())
            if profile is not None:
                entry = store.get("credential_refs", {}).get(profile.get("auth_ref"))
                if entry is not None:
                    matches, _ = _matching_file_profiles(store, profile["base_url"], token_file)
                    if profile_name not in matches:
                        _error("CREDENTIAL_BINDING_CONFLICT",
                               "--token-file differs from this profile's saved credential source", 4)
                    overrides.pop("token_file", None)
        context, token = profiles.resolve(profile_name, mutation=True, overrides=overrides,
                                          noninteractive=True)

    if context.get("mode") != "practice" or context.get("adapter") != "btc":
        _error("PRACTICE_TARGET_REQUIRED", "run and score only support BTC practice targets", 4)
    if not isinstance(token, str) or not token:
        _error("CREDENTIAL_REQUIRED", "No usable credential is configured for this target", 3)
    # Freeze the invocation's identity. Callers use this context for every read
    # and mutation; the saved profile is never rewritten for --game overrides.
    context = copy.deepcopy(context)
    context["profile"] = profile_name
    context["_profiles_path"] = str(profiles.path)
    # Persist only the source reference, never credential contents. The backend
    # refreshes matching profile lineages under its mutation lock.
    if token_file:
        context["_credential_source"] = os.path.abspath(os.fspath(Path(token_file).expanduser()))
    else:
        store = profiles.load()
        entry = store.get("credential_refs", {}).get(context.get("auth_ref"))
        if isinstance(entry, dict) and entry.get("kind") == "file":
            context["_credential_source"] = os.path.abspath(
                os.fspath(Path(entry["source"]).expanduser()))
    if getattr(args, "game", None) is not None:
        context["game_id"] = args.game
    if context.get("auth_ref") is None:
        _error("IDENTITY_REQUIRED", "A stable credential lineage is required", 4)
    context["receipt_aliases"] = _receipt_aliases_for_context(context)
    backend._CURRENT_SECRETS.append(token)
    return context, token


def _receipt_aliases_for_context(context: dict) -> list[str]:
    """Return all proven file-source lineages for this service."""
    source = context.get("_credential_source")
    if not isinstance(source, str):
        return []
    profiles = Profiles(path=context.get("_profiles_path"))
    store = profiles.load()
    exact_sources = {source, _path_key(source)}
    aliases = {str(uuid.uuid5(uuid.NAMESPACE_URL,
                              "{}\nfile\n{}".format(context["service_key"], item)))
               for item in exact_sources}
    service = canonical_url(context["base_url"])
    for profile in store.get("profiles", {}).values():
        if canonical_url(profile.get("base_url", "")) != service:
            continue
        entry = store.get("credential_refs", {}).get(profile.get("auth_ref"))
        if (isinstance(entry, dict) and entry.get("kind") == "file"
                and entry.get("service_key") == context["service_key"]
                and _path_key(entry.get("source", "")) == _path_key(source)):
            aliases.add(profile["auth_ref"])
            exact_ref = str(uuid.uuid5(uuid.NAMESPACE_URL,
                                      "{}\nfile\n{}".format(context["service_key"], entry["source"])))
            aliases.add(exact_ref)
    aliases.discard(context.get("auth_ref"))
    return sorted(aliases)


def _is_loopback(url: str) -> bool:
    try:
        host = (urlsplit(url).hostname or "").casefold()
    except ValueError:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _budget(args) -> Budget:
    return Budget(args.timeout)


def _run_budget(args, started: float) -> Budget:
    remaining = args.run_timeout - (time.monotonic() - started)
    if remaining <= 0:
        _error("RUN_TIMEOUT", "The full practice run exceeded --run-timeout", 5)
    return Budget(min(args.timeout, remaining))


def _post_failure(result):
    status = result.operation_status or "unknown"
    raise CliError(result.error_code or "MUTATION_NOT_ACCEPTED",
                   result.message or f"Mutation result: {status}",
                   result.exit_code if type(result.exit_code) is int else 7,
                   {"receipt": result.data}, operation_status=status,
                   operation_id=result.operation_id)


def _snapshot(context, token, budget, *, strict=False):
    client = backend._client(context, token, budget)
    snap, normalized = backend._online_snapshot(client, context, budget, strict=strict)
    if snap.get("complete_for_submit") is not True or normalized is None:
        return snap, normalized
    return snap, normalized


def _require_practice(snapshot):
    responses = snapshot.get("responses")
    board = responses.get("board") if isinstance(responses, dict) else None
    data = board.get("data") if isinstance(board, dict) and board.get("ok") is True else None
    if not isinstance(data, dict) or type(data.get("is_practice")) is not bool:
        _error("PRACTICE_MODE_UNVERIFIED", "The authenticated board did not verify practice mode", 6)
    if data["is_practice"] is not True:
        _error("PRACTICE_ONLY", "The selected game is not a practice game; no write was sent", 4)


def _phase(snapshot):
    responses = snapshot.get("responses", {})
    # A 409 day response is expected in selection and after finish; phase comes
    # from successful config/state responses in those cases.
    filtered = {key: value for key, value in responses.items() if key != "day"}
    phase, known = backend._phase_from(filtered)
    if not known:
        _error("GAME_PHASE_UNKNOWN", "The service did not establish a supported game phase", 6)
    return phase


def _day(snapshot):
    try:
        value = snapshot["responses"]["day"]["data"]["day"]
    except (KeyError, TypeError):
        # Common aliases are accepted by the established CLI status parser.
        value = None
        data = snapshot.get("responses", {}).get("day", {}).get("data")
        if isinstance(data, dict):
            for key in ("day", "currentDay", "current_day", "dayIndex", "day_index"):
                if type(data.get(key)) is int:
                    value = data[key]
                    break
    if type(value) is not int or value < 0:
        _error("DAY_UNKNOWN", "The service did not establish an open practice day", 6)
    return value


def _total_days(snapshot):
    data = snapshot.get("responses", {}).get("config", {}).get("data")
    steps = data.get("daySteps") if isinstance(data, dict) else None
    if isinstance(steps, list) and 1 <= len(steps) <= 64:
        return len(steps)
    _error("GAME_CONFIG_INVALID", "Game config did not declare a supported day count", 6)


def _ask_types(explicit: str | None):
    if explicit is not None:
        return backend._parse_types(explicit)
    if not sys.stdin.isatty():
        _error("TYPES_REQUIRED", "This game needs team types; provide --types 0,0,...", 2)
    try:
        print("Loại đội (0 tuần tra, 1 tiếp nhiên liệu), phân cách bằng dấu phẩy: ",
              end="", file=sys.stderr, flush=True)
        return backend._parse_types(input())
    except EOFError:
        _error("TYPES_REQUIRED", "Team types were not provided", 2)


def _confirm(args, context):
    if args.yes:
        return
    if not sys.stdin.isatty():
        _error("CONFIRMATION_REQUIRED", "Non-interactive runs require --yes", 2)
    summary = (f"Run the complete practice game {context['game_id']} at {context['base_url']}? "
               "This may submit one action set for each remaining day. [y/N] ")
    print(summary, end="", file=sys.stderr, flush=True)
    if input().strip().casefold() not in {"y", "yes"}:
        _error("CONFIRMATION_DECLINED", "Run canceled before any write", 4)


def _safe_solver_env(source_names=()):
    env = dict(os.environ)
    for key in list(env):
        upper = key.upper()
        if ("TOKEN" in upper or "SECRET" in upper or "PASSWORD" in upper
                or "CREDENTIAL" in upper or "API_KEY" in upper or "COOKIE" in upper
                or upper in {"HEXUDON_CONFIG", "HEXUDON_PROFILE", "HEXUDON_RUNNER_PRIVATE_AUTH"}):
            env.pop(key, None)
    for key in source_names:
        if key:
            env.pop(key, None)
    return env


def _credential_env_names(args, context):
    """Find the configured env variable name without reading its value again."""
    try:
        store = Profiles(path=getattr(args, "config", None)).load()
        entry = store.get("credential_refs", {}).get(context.get("auth_ref"))
    except CliError:
        return ()
    if isinstance(entry, dict) and entry.get("kind") == "env":
        return (entry.get("source"),)
    return ()


def _solver(spec_path, input_data, game_id, day, token_env_names=(), timeout_limit=300.0):
    if spec_path:
        spec = load_solver(spec_path)
        command, cwd, timeout = spec["argv"], spec["cwd"], spec["timeout"]
    else:
        command, cwd, timeout = [sys.executable, "-m", "hexudon_solver"], Path.cwd(), 300.0
    timeout = min(timeout, timeout_limit)
    if timeout <= 0:
        _error("RUN_TIMEOUT", "The full practice run exceeded --run-timeout", 5)
    wire = json.dumps({"schema_version": "hexudon.solver.input/v1", "snapshot": input_data},
                      ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(wire) > 16 * 1024 * 1024:
        _error("SOLVER_INPUT_TOO_LARGE", "Snapshot exceeds the solver input limit", 6)
    try:
        code, stdout, _stderr = run_process(command, cwd=cwd, env=_safe_solver_env(token_env_names),
                                            input_bytes=wire, timeout=timeout,
                                            stdout_limit=1024 * 1024, stderr_limit=64 * 1024)
    except ProcessFailure as exc:
        if exc.kind == "timeout":
            _error("SOLVER_TIMEOUT", "The solver exceeded its time limit", 5)
        _error("SOLVER_FAILED", "The solver could not be run safely", 6)
    if code != 0:
        _error("SOLVER_FAILED", "The solver exited unsuccessfully", 6)
    return parse_solver_output(stdout, game_id=game_id, day=day)


def _read_score_with(context, token, budget, snapshot=None):
    if snapshot is None:
        snapshot, _ = _snapshot(context, token, budget, strict=False)
    _require_practice(snapshot)
    board_data = snapshot["responses"]["board"]["data"]
    composite = board_data.get("game_id")
    from ..replay import _btc_practice_board_team_suffix
    score_team_id = _btc_practice_board_team_suffix(
        {"adapter": "btc", "mode": "practice", "game_id": context.get("game_id")},
        board_data, composite, context.get("game_id")) if isinstance(composite, str) else None
    if score_team_id is None:
        _error("PRACTICE_SCORE_ID_MISSING", "The authenticated board did not provide the practice score ID", 6)
    team_id = score_team_id
    board_team_ids = []
    for key in ("team_id", "teamId"):
        val = board_data.get(key)
        if val is not None:
            board_team_ids.append(str(val))
    team_obj = board_data.get("team")
    if isinstance(team_obj, dict) and team_obj.get("id") is not None:
        board_team_ids.append(str(team_obj["id"]))
    if any(value != team_id for value in board_team_ids):
        _error("PRACTICE_SCORE_ID_INVALID", "Board team identity conflicts with the score ID", 6)
    client = backend._client(context, token, budget)
    response = client.request("GET", "/api/game/practice/score", params={"game_id": composite})
    if response.get("status") in (401, 403):
        raise backend._http_failure(response, path="/api/game/practice/score")
    if response.get("status") != 200 or response.get("body_valid_json") is not True:
        _error("PRACTICE_SCORE_UNAVAILABLE", "Practice score could not be read", 6)
    data = response.get("data")
    details = data.get("detail") if isinstance(data, dict) else None
    team = details.get(team_id) if isinstance(details, dict) else None
    if not isinstance(team, dict):
        _error("PRACTICE_SCORE_INVALID", "Score response did not include the authenticated team", 6)
    score_values = [team.get(key) for key in
                    ("distinct_types", "cumulative_daily_types", "total_servings")]
    if any(type(value) is not int or value < 0 for value in score_values):
        _error("PRACTICE_SCORE_INVALID", "Score response contained invalid values", 6)
    return {"game_id": context["game_id"], "score_game_id": composite,
            "distinct_types": team.get("distinct_types"),
            "cumulative_daily_types": team.get("cumulative_daily_types"),
            "total_servings": team.get("total_servings")}


def read_score(args):
    with tempfile.TemporaryDirectory(prefix="hex-lean-") as raw:
        context, token = _resolve_target(args, temporary_root=Path(raw))
        return _read_score_with(context, token, _budget(args))


def submit_plan(args):
    """Safe one-shot submit for an existing plan, using the current backend gates."""
    with tempfile.TemporaryDirectory(prefix="hex-lean-") as raw:
        context, token = _resolve_target(args, temporary_root=Path(raw))
        budget = _budget(args)
        plan_obj = backend._load_plan(args.plan, budget)
        backend._check_plan_target(plan_obj, context)
        payload = backend._payload_from_object(plan_obj)
        if payload["game_id"] != context["game_id"]:
            _error("PLAN_TARGET_MISMATCH", "Plan game ID differs from --game or the selected profile", 4,
                   operation_status="not_sent")
        budget = _budget(args)
        client = backend._client(context, token, budget)
        initial, _ = backend._online_snapshot(client, context, budget, strict=True)
        _require_practice(initial)
        replay = backend._replay_values(plan_obj, initial, _budget(args))
        if not args.yes:
            if not sys.stdin.isatty():
                _error("CONFIRMATION_REQUIRED", "Non-interactive submit requires --yes", 2)
            print(f"Gửi một lượt luyện tập cho {context['game_id']} tại {context['base_url']}? [y/N] ",
                  end="", file=sys.stderr, flush=True)
            if input().strip().casefold() not in {"y", "yes"}:
                _error("CONFIRMATION_DECLINED", "Submission canceled before any write", 4)

        mutation_budget = _budget(args)
        def final_preflight():
            fresh_client = backend._client(context, token, mutation_budget)
            fresh, normalized = backend._online_snapshot(fresh_client, context, mutation_budget, strict=True)
            _require_practice(fresh)
            checked = backend._replay_values(plan_obj, fresh, mutation_budget)
            if checked.get("replay_state_sha256") != replay.get("replay_state_sha256"):
                raise CliError("STATE_CHANGED", "Practice state changed; no submission was sent", 4,
                               operation_status="not_sent")
            if normalized is None:
                raise CliError("SNAPSHOT_INCOMPLETE", "Current practice state cannot be replayed", 6,
                               operation_status="not_sent")

        result = backend._post_once(context, token, mutation_budget, Ledger(), "submit", payload,
                                    backend._submit_path("practice"),
                                    SimpleNamespace(yes=True), preflight=final_preflight)
        if result.operation_status != "accepted" or result.exit_code != 0:
            _post_failure(result)
        return {"game_id": context["game_id"], "operation_status": result.operation_status,
                "operation_id": result.operation_id, "receipt": result.data}


def run_practice(args):
    try:
        if not math_is_finite_positive(args.timeout, 300):
            _error("INVALID_TIMEOUT", "--timeout must be greater than 0 and at most 300", 2)
        if not math_is_finite_positive(args.run_timeout, 86400):
            _error("INVALID_RUN_TIMEOUT", "--run-timeout must be greater than 0 and at most 86400", 2)
        if type(args.max_days) is not int or not 1 <= args.max_days <= 64:
            _error("INVALID_MAX_DAYS", "--max-days must be from 1 to 64", 2)
            started = None
        with tempfile.TemporaryDirectory(prefix="hex-lean-") as raw:
            context, token = _resolve_target(args, temporary_root=Path(raw))
            budget = _budget(args)
            initial, _ = _snapshot(context, token, budget, strict=False)
            _require_practice(initial)
            phase = _phase(initial)
            if phase == "waiting":
                _error("GAME_NOT_OPEN", "The practice game has not opened", 4)
            team_types = None
            if phase == "selection":
                team_types = _ask_types(args.types)
            if phase != "finished":
                _confirm(args, context)
            # Human type selection and confirmation can take as long as needed;
            # the full-run deadline begins only after those inputs are complete.
            started = time.monotonic()
            context["_run_deadline"] = started + args.run_timeout
            solver_env_names = _credential_env_names(args, context)
            days_completed = 0
            last_receipt = None
            if phase == "finished":
                score = _read_score_with(context, token, _budget(args), initial)
                return {"status": "finished", "game_id": context["game_id"],
                        "days_completed": 0, "score": score}

            if phase == "selection":
                mutation_budget = _run_budget(args, started)
                client = backend._client(context, token, mutation_budget)
                backend._types_preflight(client, context, len(team_types))
                def selection_preflight():
                    fresh, _ = _snapshot(context, token, mutation_budget, strict=False)
                    _require_practice(fresh)
                    if _phase(fresh) != "selection":
                        raise CliError("SELECTION_CLOSED", "Team selection closed before confirmation", 4,
                                       operation_status="not_sent")
                selected = backend._post_once(
                    context, token, mutation_budget, Ledger(), "types",
                    {"game_id": context["game_id"], "types": team_types},
                    "/api/game/agent-types", SimpleNamespace(yes=True),
                    preflight=selection_preflight)
                if selected.operation_status != "accepted":
                    _post_failure(selected)
                last_receipt = selected.operation_id
                phase = "open"

            for _ in range(args.max_days):
                remaining = args.run_timeout - (time.monotonic() - started)
                if remaining <= 0:
                    _error("RUN_TIMEOUT", "The full practice run exceeded --run-timeout", 5)
                snapshot, normalized = _snapshot(context, token, _run_budget(args, started), strict=True)
                _require_practice(snapshot)
                phase = _phase(snapshot)
                if phase == "finished":
                    break
                if phase != "open":
                    _error("GAME_PHASE_UNSUPPORTED", "Practice game is not open for submissions", 6)
                day = _day(snapshot)
                total = _total_days(snapshot)
                print(f"Ngày {day + 1}/{total}: đang tính phương án.", file=sys.stderr, flush=True)
                # Config may omit game_id or return a composite. Solver plans
                # and mutations always retain the frozen original request ID.
                game_id = context["game_id"]
                plan = _solver(args.solver, snapshot, game_id, day,
                               token_env_names=solver_env_names, timeout_limit=remaining)
                if plan["game_id"] != context["game_id"]:
                    _error("SOLVER_OUTPUT_INVALID", "Solver output targets a different game", 6)
                replay_result = backend._replay_values(plan, snapshot, _run_budget(args, started))

                mutation_budget = _run_budget(args, started)
                def final_preflight():
                    fresh, fresh_normalized = _snapshot(context, token, mutation_budget, strict=True)
                    _require_practice(fresh)
                    if _phase(fresh) != "open" or _day(fresh) != day:
                        raise CliError("DAY_CHANGED", "Practice day changed; no submission was sent", 4,
                                       operation_status="not_sent")
                    checked = backend._replay_values(plan, fresh, mutation_budget)
                    if checked.get("replay_state_sha256") != replay_result.get("replay_state_sha256"):
                        raise CliError("STATE_CHANGED", "Practice state changed; no submission was sent", 4,
                                       operation_status="not_sent")
                    if fresh_normalized is None:
                        raise CliError("SNAPSHOT_INCOMPLETE", "Current state cannot be replayed", 6,
                                       operation_status="not_sent")

                submitted = backend._post_once(
                    context, token, mutation_budget, Ledger(), "submit", plan,
                    "/api/game/practice/actions", SimpleNamespace(yes=True),
                    preflight=final_preflight)
                if submitted.operation_status != "accepted":
                    _post_failure(submitted)
                last_receipt = submitted.operation_id
                days_completed += 1
                print(f"Ngày {day + 1}/{total}: máy chủ đã nhận (biên nhận {last_receipt or 'không rõ'}); đang xác minh.",
                      file=sys.stderr, flush=True)
                try:
                    after, _ = _snapshot(context, token, _run_budget(args, started), strict=False)
                    _require_practice(after)
                    next_phase = _phase(after)
                except CliError as exc:
                    raise CliError("ADVANCE_UNVERIFIED",
                                   "Máy chủ đã nhận lượt, nhưng chưa xác minh được ngày tiếp theo",
                                   7, {"receipt_id": last_receipt, "accepted": True,
                                       "cause": exc.code},
                                   operation_status="unknown", operation_id=last_receipt) from exc
                if next_phase == "finished":
                    if day + 1 != total:
                        raise CliError("ADVANCE_UNVERIFIED", "Game finished before the configured final day", 7,
                                       {"receipt_id": last_receipt, "accepted": True}, operation_status="unknown",
                                       operation_id=last_receipt)
                    phase = "finished"
                    break
                try:
                    next_day = _day(after) if next_phase == "open" else None
                except CliError as exc:
                    raise CliError("ADVANCE_UNVERIFIED",
                                   "Accepted submission advanced, but the next API day is unknown", 7,
                                   {"receipt_id": last_receipt, "accepted": True,
                                    "cause": exc.code}, operation_status="unknown",
                                   operation_id=last_receipt) from exc
                if next_phase != "open" or next_day != day + 1:
                    raise CliError("ADVANCE_UNVERIFIED", "Accepted submission did not advance exactly one day", 7,
                                   {"receipt_id": last_receipt, "accepted": True}, operation_status="unknown",
                                   operation_id=last_receipt)
                phase = next_phase
            if phase != "finished":
                raise CliError("MAX_DAYS_REACHED", "Run reached --max-days before the game finished", 5,
                               {"receipt_id": last_receipt, "accepted": bool(days_completed)},
                               operation_status="accepted" if days_completed else None,
                               operation_id=last_receipt if days_completed else None)
            try:
                final_snapshot, _ = _snapshot(context, token, _run_budget(args, started), strict=False)
                score = _read_score_with(context, token, _run_budget(args, started), final_snapshot)
            except CliError as exc:
                raise CliError("SCORE_UNVERIFIED",
                               "Lượt cuối đã được nhận, nhưng chưa xác minh được điểm thực tế",
                               7, {"receipt_id": last_receipt, "accepted": True,
                                   "cause": exc.code},
                               operation_status="unknown", operation_id=last_receipt) from exc
            return {"status": "finished", "game_id": context["game_id"],
                    "days_completed": days_completed, "last_receipt": last_receipt,
                    "score": score}
    except CliError:
        raise


def math_is_finite_positive(value, maximum):
    import math
    try:
        return (not isinstance(value, bool) and math.isfinite(float(value))
                and 0 < float(value) <= maximum)
    except (TypeError, ValueError, OverflowError):
        return False
