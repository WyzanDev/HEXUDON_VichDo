"""Strict, dependency-free data contracts used by the portable HEXUDON CLI."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import os
import re
import stat
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from .errors import CliError


PLAN_VERSION = "hexudon.plan/v1"
PLAN_FIELDS = frozenset(
    {
        "game_id",
        "day",
        "actions",
    }
)
PLAN_ENVELOPE_FIELDS = frozenset(
    {
        "kind",
        "schema_version",
        "target",
        "payload",
        "payload_sha256",
        "snapshot_sha256",
        "prepared_at",
        "validation",
    }
)
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
_PERCENT_RE = re.compile(r"%([0-9a-fA-F]{2})")
_BAD_PERCENT_RE = re.compile(r"%(?![0-9a-fA-F]{2})")
_ENCODED_PATH_TRICK_RE = re.compile(r"%(?:2e|2f|5c|00|0[0-9a-f]|1[0-9a-f]|7f)", re.I)
_ANSI_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))")
_SECRET_KEY_RE = re.compile(
    r"(?:token|authorization|password|passwd|secret|credential|api[_-]?key|cookie)", re.I
)
_SAFE_SECRET_METADATA_KEYS = frozenset(
    {"credential_source", "token_source", "token_file", "token_env",
     "admin_token_file", "team_token_file"}
)


def _fail(code: str, message: str, details=None, exit_code: int = 2) -> None:
    raise CliError(code, message, exit_code, sanitize(details or {}))


def _reject_constant(value: str):
    raise ValueError("non-finite number: " + value)


def _parse_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("non-finite number")
    return number


def _object_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate object key")
        result[key] = value
    return result


def _check_tree(value, *, max_depth: int, depth: int = 0) -> None:
    if depth > max_depth:
        raise ValueError("maximum JSON depth exceeded")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("non-finite number")
    if isinstance(value, str):
        value.encode("utf-8", errors="strict")
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise ValueError("object keys must be strings")
            key.encode("utf-8", errors="strict")
            _check_tree(child, max_depth=max_depth, depth=depth + 1)
    elif isinstance(value, list):
        for child in value:
            _check_tree(child, max_depth=max_depth, depth=depth + 1)


def strict_loads(text: str):
    """Parse one strict UTF-8 JSON value, rejecting duplicates and non-finite values."""
    if not isinstance(text, str):
        _fail("INVALID_JSON", "JSON input must be text")
    try:
        # A generous ceiling accommodates full snapshots. Plan validation applies the
        # stricter plan-specific depth bound after parsing.
        value = json.loads(
            text,
            object_pairs_hook=_object_pairs,
            parse_constant=_reject_constant,
            parse_float=_parse_float,
        )
        _check_tree(value, max_depth=64)
        return value
    except (ValueError, TypeError, RecursionError) as exc:
        _fail("INVALID_JSON", "Invalid JSON document", {"reason": str(exc)})


def _is_regular_file(path: Path) -> bool:
    try:
        mode = path.stat().st_mode
    except OSError:
        return False
    return stat.S_ISREG(mode)


def load_json(path, limit: int = 8 * 1024 * 1024):
    """Load bounded UTF-8 JSON from a regular file or bounded stdin stream."""
    if type(limit) is not int or limit <= 0:
        _fail("INVALID_LIMIT", "JSON byte limit must be a positive integer")
    try:
        if str(path) == "-":
            # Callers that accept stdin must enforce their shared monotonic budget
            # around this bounded read. A byte ceiling alone cannot time-bound a pipe.
            data = sys.stdin.buffer.read(limit + 1)
        else:
            source = Path(path).expanduser()
            if not _is_regular_file(source):
                _fail("INPUT_NOT_REGULAR", "Input must be a regular file")
            with source.open("rb") as stream:
                data = stream.read(limit + 1)
        if len(data) > limit:
            _fail("INPUT_TOO_LARGE", "JSON input exceeds size limit")
        try:
            decoded = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            _fail(
                "INPUT_ENCODING",
                "JSON input must be UTF-8 (a UTF-8 BOM is allowed)",
                {"reason": str(exc)},
            )
        return strict_loads(decoded)
    except CliError:
        raise
    except (OSError, UnicodeError) as exc:
        _fail("INPUT_READ_FAILED", "Could not read UTF-8 JSON input", {"reason": str(exc)})


def _validate_plan_payload(payload):
    if not isinstance(payload, dict):
        _fail("INVALID_PLAN", "Plan payload must be a JSON object")
    if set(payload) != PLAN_FIELDS:
        _fail(
            "INVALID_PLAN",
            "Plan must contain exactly game_id, day, and actions",
            {"unknown_fields": sorted(set(payload) - PLAN_FIELDS), "missing_fields": sorted(PLAN_FIELDS - set(payload))},
        )
    game_id = payload["game_id"]
    if not isinstance(game_id, str) or not game_id or len(game_id) > 256:
        _fail("INVALID_PLAN", "game_id must be a non-empty string of at most 256 characters")
    if any(ord(char) < 32 or ord(char) == 127 for char in game_id):
        _fail("INVALID_PLAN", "game_id cannot contain control characters")
    day = payload["day"]
    if type(day) is not int or day < 0:
        _fail("INVALID_PLAN", "day must be a non-negative integer")
    actions = payload["actions"]
    if not isinstance(actions, list) or not 3 <= len(actions) <= 8:
        _fail("INVALID_PLAN", "actions must contain 3 to 8 agent action lists")
    for agent_index, agent_actions in enumerate(actions):
        if not isinstance(agent_actions, list):
            _fail(
                "INVALID_PLAN",
                "Each agent action entry must be a list",
                {"agent_index": agent_index},
            )
        for action_index, action in enumerate(agent_actions):
            if type(action) is not int or action > 5:
                _fail(
                    "INVALID_PLAN",
                    "Actions must be integers from 0 to 5 or negative WAIT values",
                    {"agent_index": agent_index, "action_index": action_index},
                )
    try:
        _check_tree(payload, max_depth=32)
    except ValueError as exc:
        _fail("INVALID_PLAN", "Plan exceeds the maximum JSON depth", {"reason": str(exc)})
    return payload


def validate_plan(obj):
    """Validate raw API payload or a prepared v1 envelope and return raw payload."""
    if not isinstance(obj, dict):
        _fail("INVALID_PLAN", "Plan must be a JSON object")

    has_envelope_marker = "kind" in obj or "schema_version" in obj
    if has_envelope_marker:
        # Never reinterpret an unknown or malformed envelope as a raw API payload.
        if set(obj) - PLAN_ENVELOPE_FIELDS:
            _fail("INVALID_PLAN", "Plan envelope contains unknown fields")
        kind = obj.get("kind")
        version = obj.get("schema_version")
        if version != PLAN_VERSION or kind not in ("plan", PLAN_VERSION):
            _fail(
                "PLAN_VERSION_UNSUPPORTED",
                "Plan envelope kind or schema version is not supported",
                {"kind": kind, "schema_version": version},
            )
        required = PLAN_ENVELOPE_FIELDS
        if set(obj) != required:
            _fail(
                "INVALID_PLAN",
                "Plan envelope is incomplete",
                {"missing_fields": sorted(required - set(obj))},
            )
        try:
            _check_tree(obj, max_depth=32)
        except (ValueError, UnicodeError) as exc:
            _fail("INVALID_PLAN", "Plan envelope exceeds the strict JSON contract", {"reason": str(exc)})
        target = obj["target"]
        if not isinstance(target, dict):
            _fail("INVALID_PLAN", "Plan envelope target must be an object")
        # D4 target fields are deliberately metadata only; CLI performs exact
        # resolved-target comparison before any request.
        if not isinstance(target.get("service"), str) or not target["service"]:
            _fail("INVALID_PLAN", "Plan envelope target must include service")
        if not isinstance(target.get("game_id"), str) or not target["game_id"]:
            _fail("INVALID_PLAN", "Plan envelope target must include game_id")
        if target.get("mode") not in ("practice", "competitive", "live"):
            _fail("INVALID_PLAN", "Plan envelope target must include a supported mode")
        if set(target) - {"service", "game_id", "mode"}:
            _fail("INVALID_PLAN", "Plan envelope target contains unsupported metadata")
        target_service = canonical_url(target["service"])
        if target_service != target["service"]:
            _fail("INVALID_PLAN", "Plan envelope target service must be canonical")
        if not isinstance(obj["payload_sha256"], str) or not _HASH_RE.fullmatch(obj["payload_sha256"]):
            _fail("INVALID_PLAN", "Plan envelope payload_sha256 must be a lowercase SHA-256 digest")
        if not isinstance(obj["snapshot_sha256"], str) or not _HASH_RE.fullmatch(obj["snapshot_sha256"]):
            _fail("INVALID_PLAN", "Plan envelope snapshot_sha256 must be a lowercase SHA-256 digest")
        if not isinstance(obj["prepared_at"], str) or not obj["prepared_at"]:
            _fail("INVALID_PLAN", "Plan envelope prepared_at must be a non-empty string")
        try:
            prepared = datetime.fromisoformat(obj["prepared_at"].replace("Z", "+00:00"))
        except ValueError:
            _fail("INVALID_PLAN", "Plan envelope prepared_at must be an ISO timestamp")
        if prepared.tzinfo is None or prepared.utcoffset() is None:
            _fail("INVALID_PLAN", "Plan envelope prepared_at must include a timezone offset")
        if not isinstance(obj["validation"], dict):
            _fail("INVALID_PLAN", "Plan envelope validation must be an object")
        payload = _validate_plan_payload(obj["payload"])
        actual_digest = digest(payload)
        if actual_digest != obj["payload_sha256"]:
            _fail(
                "PLAN_DIGEST_MISMATCH",
                "Plan envelope payload digest does not match its payload",
                {"expected": obj["payload_sha256"], "actual": actual_digest},
            )
        return payload
    return _validate_plan_payload(obj)


def digest(obj) -> str:
    """Return the canonical UTF-8 JSON SHA-256 digest used by the wire payload."""
    try:
        _check_tree(obj, max_depth=64)
        encoded = json.dumps(
            obj,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError, RecursionError) as exc:
        _fail("INVALID_JSON_VALUE", "Value cannot be canonicalized", {"reason": str(exc)})
    return hashlib.sha256(encoded).hexdigest()


def _canonical_host(host: str) -> str:
    if not host or "%" in host:
        raise ValueError("host is empty or contains a zone/escape marker")
    if ":" in host:
        return "[{}]".format(ipaddress.IPv6Address(host).compressed.lower())
    if host.endswith(".."):
        raise ValueError("host has multiple trailing dots")
    dns_host = host[:-1] if host.endswith(".") else host
    ascii_host = dns_host.encode("idna").decode("ascii").lower()
    if len(ascii_host) > 253 or not ascii_host:
        raise ValueError("hostname length is invalid")
    labels = ascii_host.split(".")
    if any(
        not label
        or len(label) > 63
        or label[0] == "-"
        or label[-1] == "-"
        or not re.fullmatch(r"[a-z0-9-]+", label)
        for label in labels
    ):
        raise ValueError("hostname labels are invalid")
    return ascii_host


def canonical_url(url: str) -> str:
    """Canonicalize a service base URL without changing its path-prefix meaning."""
    if not isinstance(url, str) or not url:
        _fail("INVALID_URL", "URL must be a non-empty string")
    if any(char.isspace() or ord(char) < 32 or ord(char) == 127 or char == "\\" for char in url):
        _fail("INVALID_URL", "URL contains whitespace, control characters, or backslashes")
    # Empty query/fragment delimiters are still forbidden, even though urlsplit
    # reports an empty value for them.
    if "?" in url or "#" in url:
        _fail("INVALID_URL", "URL cannot include a query or fragment")
    try:
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        if scheme not in ("http", "https"):
            raise ValueError("only http and https schemes are supported")
        if not parts.netloc or parts.hostname is None:
            raise ValueError("URL must include a host")
        if parts.netloc.endswith(":"):
            raise ValueError("empty ports are forbidden")
        if "@" in parts.netloc or parts.username is not None or parts.password is not None:
            raise ValueError("userinfo is forbidden")
        host = _canonical_host(parts.hostname)
        port = parts.port
        if port is not None and not 1 <= port <= 65535:
            raise ValueError("port is outside the valid range")
        default_port = 443 if scheme == "https" else 80
        netloc = host if port in (None, default_port) else "{}:{}".format(host, port)
        path = parts.path
        if len(path) > 4096 or _BAD_PERCENT_RE.search(path):
            raise ValueError("URL path is too long or contains a malformed escape")
        if _ENCODED_PATH_TRICK_RE.search(path):
            raise ValueError("encoded traversal, separator, or control character in path")
        path = _PERCENT_RE.sub(lambda match: "%" + match.group(1).upper(), path)
        if any(segment in (".", "..") for segment in path.split("/")):
            raise ValueError("dot segments are forbidden in the URL path")
        # Normalize only the separator at the end of a service prefix. Preserve
        # every other path byte so reverse-proxy prefixes remain significant.
        path = path.rstrip("/")
        return urlunsplit((scheme, netloc, path, "", ""))
    except (ValueError, UnicodeError) as exc:
        _fail("INVALID_URL", "URL is not a safe canonical service URL", {"reason": str(exc)})


def service_key(url: str) -> str:
    """Return the canonical service identity, excluding mode and game ID."""
    return canonical_url(url)


def sanitize(obj, secrets=()):
    """Remove credentials and terminal controls recursively from JSON-like data."""
    if isinstance(secrets, (str, bytes)):
        secrets = (secrets,)
    secret_values = [str(secret) for secret in secrets if secret is not None and str(secret)]

    def clean_text(value: str) -> str:
        text = _ANSI_RE.sub("", value)
        # Server text and JSON strings can contain escaped lone surrogates. Keep
        # renderable output even when sanitizing untrusted error payloads.
        text = "".join(
            "�" if 0xD800 <= ord(char) <= 0xDFFF else char
            for char in text
        )
        text = "".join(
            char if char in "\n\t" or ord(char) >= 32 and ord(char) != 127 else "�"
            for char in text
        )
        for secret in secret_values:
            text = text.replace(secret, "[REDACTED]")
        return text

    def clean(value, key: str = ""):
        if (
            key
            and key.casefold() not in _SAFE_SECRET_METADATA_KEYS
            and _SECRET_KEY_RE.search(key)
        ):
            return "[REDACTED]"
        if isinstance(value, dict):
            result = {}
            for original_key, child in value.items():
                safe_key = clean_text(str(original_key))
                # Avoid silently overwriting when hostile input keys sanitize to
                # the same printable key.
                candidate = safe_key
                suffix = 2
                while candidate in result:
                    candidate = "{}#{}".format(safe_key, suffix)
                    suffix += 1
                result[candidate] = clean(child, str(original_key))
            return result
        if isinstance(value, list):
            return [clean(child) for child in value]
        if isinstance(value, tuple):
            return [clean(child) for child in value]
        if isinstance(value, str):
            return clean_text(value)
        if isinstance(value, float) and not math.isfinite(value):
            return None
        if value is None or type(value) in (bool, int, float):
            return value
        return clean_text(str(value))

    return clean(obj)


def _has_reparse_attribute(path: Path) -> bool:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(metadata.st_mode):
        return True
    attributes = getattr(metadata, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(attributes & reparse_flag)


def _check_safe_parent_chain(path: Path) -> None:
    absolute = Path(os.path.abspath(os.fspath(path)))
    chain = list(reversed((absolute, *absolute.parents)))
    for component in chain:
        if _has_reparse_attribute(component):
            _fail("UNSAFE_OUTPUT", "Refusing to write through a symbolic link or reparse point")


def _is_protected_output(path: Path) -> bool:
    parts = {part.casefold() for part in path.parts}
    return bool(parts.intersection({"archive", "fixtures", "fixture", "backup", "checkpoints"}))


def atomic_json(path, obj, overwrite: bool = False):
    """Atomically publish JSON in the destination directory.

    With ``overwrite=False`` the hard-link publication is a true no-clobber
    operation; with ``overwrite=True`` the final replace is atomic.
    """
    if type(overwrite) is not bool:
        _fail("INVALID_ARGUMENT", "overwrite must be a boolean")
    target = Path(path).expanduser()
    if not target.is_absolute():
        target = Path.cwd() / target
    target = Path(os.path.abspath(os.fspath(target)))
    if _is_protected_output(target):
        _fail("PROTECTED_OUTPUT", "Refusing to write into protected repository data")
    try:
        _check_safe_parent_chain(target.parent)
        target.parent.mkdir(parents=True, exist_ok=True)
        _check_safe_parent_chain(target.parent)
        if _has_reparse_attribute(target):
            _fail("UNSAFE_OUTPUT", "Refusing to replace a symbolic link or reparse point")
        if target.exists() and not overwrite:
            _fail("OUTPUT_EXISTS", "Output already exists")
        try:
            data = (
                json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
            ).encode("utf-8")
        except (TypeError, ValueError, UnicodeError, RecursionError) as exc:
            _fail("INVALID_JSON_VALUE", "Value cannot be written as JSON", {"reason": str(exc)})
        fd, temporary_name = tempfile.mkstemp(prefix="." + target.name + ".", dir=str(target.parent))
        temporary = Path(temporary_name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            if _has_reparse_attribute(target):
                _fail("UNSAFE_OUTPUT", "Refusing to replace a symbolic link or reparse point")
            if overwrite:
                os.replace(temporary, target)
            else:
                # os.link fails atomically if another process created the target
                # after the early existence check.
                try:
                    os.link(temporary, target)
                except FileExistsError:
                    _fail("OUTPUT_EXISTS", "Output already exists")
                temporary.unlink()
            if os.name != "nt":
                try:
                    directory_fd = os.open(str(target.parent), os.O_RDONLY)
                    try:
                        os.fsync(directory_fd)
                    finally:
                        os.close(directory_fd)
                except OSError:
                    # Directory fsync is not available on every filesystem.
                    pass
            return target
        finally:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass
    except CliError:
        raise
    except OSError as exc:
        _fail("OUTPUT_WRITE_FAILED", "Could not atomically publish output", {"reason": str(exc)}, 8)

