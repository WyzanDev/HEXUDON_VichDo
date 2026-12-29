"""Portable, target-bound profile and credential reference storage."""

from __future__ import annotations

import copy
import ipaddress
import os
import re
import stat
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from .contracts import atomic_json, canonical_url, sanitize, strict_loads
from .errors import CliError


CONFIG_VERSION = "hexudon.config/v1"
_PROFILE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,47}$")
_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_VALID_MODES = frozenset({"practice", "competitive", "live"})
_VALID_ADAPTERS = frozenset({"btc", "fixture-v1"})
_PROFILE_FIELDS = frozenset(
    {
        "name",
        "base_url",
        "mode",
        "game_id",
        "allow_live",
        "allow_http",
        "auth_ref",
        "adapter",
        "ca_file",
        "proxy",
    }
)
_STORE_FIELDS = frozenset(
    {"schema_version", "revision", "active_profile", "profiles", "credential_refs"}
)
_CREDENTIAL_FIELDS = frozenset({"kind", "service_key", "source"})
_TOKEN_MAX_BYTES = 8192
_CONFIG_MAX_BYTES = 2 * 1024 * 1024
_LOCK_WAIT_SECONDS = 15.0
_KEYRING_SERVICE = "hexudon-cli"


def _error(code, message, details=None, exit_code=2):
    raise CliError(code, message, exit_code, sanitize(details or {}))


def _new_store():
    return {
        "schema_version": CONFIG_VERSION,
        "revision": 0,
        "active_profile": None,
        "profiles": {},
        "credential_refs": {},
    }


def _default_config_path() -> Path:
    configured = os.environ.get("HEXUDON_CONFIG")
    if configured:
        return Path(configured).expanduser().absolute()
    if os.name == "nt":
        roaming = os.environ.get("APPDATA")
        base = Path(roaming).expanduser() if roaming else Path.home() / "AppData" / "Roaming"
        return base / "hexudon" / "cli.json"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg and Path(xdg).is_absolute():
        base = Path(xdg).expanduser()
    else:
        base = Path.home() / ".config"
    return base / "hexudon" / "cli.json"


def _absolute(path) -> Path:
    result = Path(path).expanduser()
    if not result.is_absolute():
        result = Path.cwd() / result
    return Path(os.path.abspath(os.fspath(result)))


def _has_reparse_attribute(path: Path) -> bool:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(metadata.st_mode):
        return True
    attributes = getattr(metadata, "st_file_attributes", 0)
    return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _check_safe_chain(path: Path) -> None:
    absolute = _absolute(path)
    for component in reversed((absolute, *absolute.parents)):
        if _has_reparse_attribute(component):
            _error("UNSAFE_CONFIG_PATH", "Configuration cannot use a symbolic link or reparse point", exit_code=8)


def _validate_name(name: str) -> str:
    if not isinstance(name, str) or not _PROFILE_NAME_RE.fullmatch(name):
        _error(
            "INVALID_PROFILE_NAME",
            "Profile names must match [A-Za-z0-9][A-Za-z0-9_-]{0,47}",
        )
    return name.casefold()


def _is_loopback_url(base_url: str) -> bool:
    host = urlsplit(base_url).hostname or ""
    if host.casefold() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _validate_game_id(game_id):
    if not isinstance(game_id, str) or not game_id or len(game_id) > 256:
        _error("INVALID_GAME_ID", "game_id must be a non-empty string of at most 256 characters")
    if any(ord(char) < 32 or ord(char) == 127 for char in game_id):
        _error("INVALID_GAME_ID", "game_id cannot contain control characters")
    return game_id


def _validate_ca_file(value):
    if value is None:
        return None
    if not isinstance(value, (str, os.PathLike)) or not os.fspath(value):
        _error("INVALID_CA_FILE", "ca_file must be a file path")
    pinned = _absolute(value)
    if _has_reparse_attribute(pinned):
        _error("INVALID_CA_FILE", "ca_file cannot be a symbolic link or reparse point")
    try:
        metadata = pinned.stat()
    except OSError as exc:
        _error("INVALID_CA_FILE", "ca_file must exist and be readable", {"reason": str(exc)})
    if not stat.S_ISREG(metadata.st_mode) or not os.access(pinned, os.R_OK):
        _error("INVALID_CA_FILE", "ca_file must be a readable regular file")
    return str(pinned)


def _validate_proxy(value):
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        _error("INVALID_PROXY", "proxy must be a URL")
    proxy_url = canonical_url(value)
    if urlsplit(proxy_url).path:
        _error("INVALID_PROXY", "proxy URL cannot contain a path prefix")
    return proxy_url


def _validate_profile(name, fields, *, existing=None):
    if not isinstance(fields, dict):
        _error("INVALID_PROFILE", "Profile fields must be an object")
    unknown = set(fields) - (set(_PROFILE_FIELDS) - {"name", "auth_ref"})
    if unknown:
        _error("INVALID_PROFILE", "Profile contains unsupported fields", {"unknown_fields": sorted(unknown)})
    if "name" in fields or "auth_ref" in fields:
        _error("INVALID_PROFILE", "name and auth_ref are managed by the profile store")

    if existing is None:
        required = {"base_url", "mode", "game_id"}
        missing = required - set(fields)
        if missing:
            _error("INVALID_PROFILE", "Profile requires base_url, mode, and game_id", {"missing_fields": sorted(missing)})
        result = {
            "name": name,
            "base_url": canonical_url(fields["base_url"]),
            "mode": fields["mode"],
            "game_id": _validate_game_id(fields["game_id"]),
            "allow_live": fields.get("allow_live", False),
            "allow_http": fields.get("allow_http", _is_loopback_url(canonical_url(fields["base_url"]))),
            "auth_ref": str(uuid.uuid4()),
            "adapter": fields.get("adapter", "btc"),
            "ca_file": _validate_ca_file(fields.get("ca_file")),
            "proxy": _validate_proxy(fields.get("proxy")),
        }
    else:
        result = copy.deepcopy(existing)
        result["name"] = name
        for key, value in fields.items():
            if key == "base_url":
                result[key] = canonical_url(value)
            elif key == "game_id":
                result[key] = _validate_game_id(value)
            elif key == "ca_file":
                result[key] = _validate_ca_file(value)
            elif key == "proxy":
                result[key] = _validate_proxy(value)
            else:
                result[key] = value

        service_changed = result["base_url"] != existing["base_url"]
        game_changed = result["game_id"] != existing["game_id"]
        mode_changed = result["mode"] != existing["mode"]
        if service_changed:
            result["auth_ref"] = str(uuid.uuid4())
            result["allow_live"] = fields.get("allow_live", False)
            result["allow_http"] = fields.get("allow_http", _is_loopback_url(result["base_url"]))
            result["ca_file"] = _validate_ca_file(fields.get("ca_file"))
            result["proxy"] = _validate_proxy(fields.get("proxy"))
            result["adapter"] = fields.get("adapter", "btc")
        elif game_changed or mode_changed:
            # Live authorization is scoped to saved service, game, and mode.
            # Changing any one of them requires an explicit re-authorization.
            result["allow_live"] = fields.get("allow_live", False)

    if not isinstance(result["mode"], str) or result["mode"] not in _VALID_MODES:
        _error("INVALID_MODE", "mode must be practice, competitive, or live")
    if type(result["allow_live"]) is not bool:
        _error("INVALID_PROFILE", "allow_live must be a boolean")
    if type(result["allow_http"]) is not bool:
        _error("INVALID_PROFILE", "allow_http must be a boolean")
    if not isinstance(result["adapter"], str) or result["adapter"] not in _VALID_ADAPTERS:
        _error("INVALID_ADAPTER", "adapter must be btc or fixture-v1")
    if result["adapter"] == "fixture-v1" and not _is_loopback_url(result["base_url"]):
        _error("INVALID_ADAPTER", "fixture-v1 is restricted to explicit loopback services")
    if result["allow_live"] and result["mode"] != "live":
        _error("INVALID_PROFILE", "allow_live can only be enabled for a saved live-mode profile")
    if result["base_url"].startswith("http://") and not result["allow_http"]:
        _error("HTTP_NOT_ALLOWED", "HTTP requires explicit allow_http policy or a loopback URL")
    if not _is_uuid(result["auth_ref"]):
        _error("INVALID_PROFILE", "auth_ref is not a valid UUID")
    return result


def _is_uuid(value) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return str(uuid.UUID(value)) == value.lower()
    except (ValueError, AttributeError):
        return False


def _validate_credential_ref(auth_ref, value):
    if not _is_uuid(auth_ref) or not isinstance(value, dict) or set(value) != _CREDENTIAL_FIELDS:
        _error("CONFIG_CORRUPT", "Credential reference is malformed", exit_code=8)
    kind = value.get("kind")
    if kind not in {"keyring", "file", "env"}:
        _error("CONFIG_CORRUPT", "Credential reference kind is unsupported", exit_code=8)
    service_value = value.get("service_key")
    service = canonical_url(service_value)
    if service != service_value:
        _error("CONFIG_CORRUPT", "Credential service key is not canonical", exit_code=8)
    source = value.get("source")
    if not isinstance(source, str) or not source:
        _error("CONFIG_CORRUPT", "Credential reference source is malformed", exit_code=8)
    if kind == "file":
        path = Path(source)
        if not path.is_absolute() or str(_absolute(path)) != source:
            _error("CONFIG_CORRUPT", "Credential token-file path is not pinned", exit_code=8)
    elif kind == "env" and not _ENV_NAME_RE.fullmatch(source):
        _error("CONFIG_CORRUPT", "Credential environment variable name is malformed", exit_code=8)
    elif kind == "keyring" and source != auth_ref:
        _error("CONFIG_CORRUPT", "Keyring credential reference does not match its UUID", exit_code=8)
    return {"kind": kind, "service_key": service, "source": source}


def _validate_store(value):
    if not isinstance(value, dict) or set(value) != _STORE_FIELDS:
        _error("CONFIG_CORRUPT", "Configuration file has an invalid structure", exit_code=8)
    if value.get("schema_version") != CONFIG_VERSION:
        _error("CONFIG_VERSION_UNSUPPORTED", "Configuration schema version is not supported", exit_code=8)
    revision = value.get("revision")
    if type(revision) is not int or revision < 0:
        _error("CONFIG_CORRUPT", "Configuration revision is invalid", exit_code=8)
    profiles = value.get("profiles")
    credentials = value.get("credential_refs")
    if not isinstance(profiles, dict) or not isinstance(credentials, dict):
        _error("CONFIG_CORRUPT", "Configuration profile/reference tables are invalid", exit_code=8)

    clean_profiles = {}
    for key, profile in profiles.items():
        norm = _validate_name(key)
        if norm != key or not isinstance(profile, dict) or set(profile) != _PROFILE_FIELDS:
            _error("CONFIG_CORRUPT", "Configuration profile entry is malformed", {"profile": key}, 8)
        display_name = profile.get("name")
        if _validate_name(display_name) != key:
            _error("CONFIG_CORRUPT", "Profile key does not match its display name", {"profile": key}, 8)
        try:
            canonical = _validate_profile(display_name, {k: profile[k] for k in _PROFILE_FIELDS if k not in {"name", "auth_ref"}}, existing=None)
        except CliError as exc:
            _error("CONFIG_CORRUPT", "Configuration contains an invalid profile", {"profile": key, "cause": exc.code}, 8)
        # The normalizer generates a new auth_ref; persisted references must be
        # stable, so keep the validated UUID from the file after field checks.
        if not _is_uuid(profile.get("auth_ref")):
            _error("CONFIG_CORRUPT", "Profile auth_ref is not a valid UUID", {"profile": key}, 8)
        canonical["auth_ref"] = profile["auth_ref"]
        if canonical != profile:
            _error("CONFIG_CORRUPT", "Stored profile fields are not canonical", {"profile": key}, 8)
        clean_profiles[key] = canonical

    clean_credentials = {}
    for auth_ref, entry in credentials.items():
        clean_credentials[auth_ref] = _validate_credential_ref(auth_ref, entry)
    for profile in clean_profiles.values():
        ref = clean_credentials.get(profile["auth_ref"])
        if ref is not None and ref["service_key"] != service_key_for(profile["base_url"]):
            _error("CONFIG_CORRUPT", "Credential reference is bound to another service", {"profile": profile["name"]}, 8)

    active = value.get("active_profile")
    if active is not None:
        norm = _validate_name(active)
        if norm not in clean_profiles or clean_profiles[norm]["name"] != active:
            _error("CONFIG_CORRUPT", "Active profile does not exist", exit_code=8)
    return {
        "schema_version": CONFIG_VERSION,
        "revision": revision,
        "active_profile": active,
        "profiles": clean_profiles,
        "credential_refs": clean_credentials,
    }


def service_key_for(url: str) -> str:
    return canonical_url(url)


def _validate_token(token: str) -> str:
    if not isinstance(token, str) or not token:
        _error("INVALID_TOKEN", "Token must be a non-empty value no larger than 8 KiB")
    try:
        if len(token.encode("utf-8")) > _TOKEN_MAX_BYTES:
            _error("INVALID_TOKEN", "Token must be a non-empty value no larger than 8 KiB")
    except UnicodeEncodeError:
        _error("INVALID_TOKEN", "Token must be valid UTF-8 text")
    if token != token.strip() or any(ord(char) < 32 or ord(char) == 127 for char in token):
        _error("INVALID_TOKEN", "Token cannot contain surrounding whitespace or control characters")
    return token


def _read_token_file(path: Path) -> str:
    if _has_reparse_attribute(path):
        _error("INVALID_TOKEN_FILE", "Token file cannot be a symbolic link or reparse point")
    try:
        metadata = path.stat()
        if not stat.S_ISREG(metadata.st_mode):
            _error("INVALID_TOKEN_FILE", "Token source must be a regular file")
        with path.open("rb") as stream:
            raw = stream.read(_TOKEN_MAX_BYTES + 2)
    except CliError:
        raise
    except OSError as exc:
        _error("TOKEN_FILE_READ_FAILED", "Could not read token file", {"reason": str(exc)})
    if len(raw) > _TOKEN_MAX_BYTES + 1:
        _error("INVALID_TOKEN_FILE", "Token file exceeds the 8 KiB limit")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        _error("INVALID_TOKEN_FILE", "Token file must contain UTF-8", {"reason": str(exc)})
    if text.endswith("\r\n"):
        text = text[:-2]
    elif text.endswith("\n"):
        text = text[:-1]
    if "\n" in text or "\r" in text:
        _error("INVALID_TOKEN_FILE", "Token file must contain exactly one token line")
    return _validate_token(text)


def _credential_token(entry, *, profile_name: str):
    kind = entry["kind"]
    source = entry["source"]
    if kind == "file":
        return _read_token_file(Path(source))
    if kind == "env":
        value = os.environ.get(source)
        if value is None:
            _error("TOKEN_ENV_MISSING", "Configured token environment variable is not set", {"variable": source})
        return _validate_token(value)
    if kind == "keyring":
        try:
            import keyring
        except ImportError:
            _error(
                "KEYRING_UNAVAILABLE",
                "OS keyring support is unavailable; configure a token-file or token-env reference",
            )
        try:
            value = keyring.get_password(_KEYRING_SERVICE, source)
        except Exception:  # keyring backends raise backend-specific errors
            _error("KEYRING_UNAVAILABLE", "Could not read the OS keyring", exit_code=8)
        if value is None:
            _error("TOKEN_REQUIRED", "No token is stored in the OS keyring", {"profile": profile_name})
        return _validate_token(value)
    _error("CONFIG_CORRUPT", "Credential source is unsupported", exit_code=8)


@contextmanager
def _configuration_lock(config_path: Path):
    """Cross-process advisory lock for config revision check and replace."""
    parent = config_path.parent
    try:
        parent.mkdir(parents=True, exist_ok=True)
        _check_safe_chain(parent)
        lock_path = Path(str(config_path) + ".lock")
        if _has_reparse_attribute(lock_path):
            _error("UNSAFE_CONFIG_PATH", "Configuration lock cannot be a symbolic link", exit_code=8)
        flags = os.O_CREAT | os.O_RDWR
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(os.fspath(lock_path), flags, 0o600)
        try:
            metadata = os.fstat(descriptor)
            if not stat.S_ISREG(metadata.st_mode):
                _error("UNSAFE_CONFIG_PATH", "Configuration lock must be a regular file", exit_code=8)
            if os.name == "nt" and metadata.st_size == 0:
                os.write(descriptor, b"\0")
                os.fsync(descriptor)
            deadline = time.monotonic() + _LOCK_WAIT_SECONDS
            locked = False
            if os.name == "nt":
                import msvcrt

                while time.monotonic() < deadline:
                    os.lseek(descriptor, 0, os.SEEK_SET)
                    try:
                        msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
                        locked = True
                        break
                    except OSError:
                        time.sleep(0.05)
                if not locked:
                    _error("CONFIG_LOCK_TIMEOUT", "Timed out waiting for configuration lock", exit_code=8)
            else:
                import fcntl

                while time.monotonic() < deadline:
                    try:
                        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        locked = True
                        break
                    except BlockingIOError:
                        time.sleep(0.05)
                if not locked:
                    _error("CONFIG_LOCK_TIMEOUT", "Timed out waiting for configuration lock", exit_code=8)
            try:
                yield
            finally:
                if os.name == "nt":
                    os.lseek(descriptor, 0, os.SEEK_SET)
                    msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)
    except CliError:
        raise
    except OSError as exc:
        _error("CONFIG_LOCK_FAILED", "Could not lock configuration", {"reason": str(exc)}, 8)


class Profiles:
    """Versioned profile store with explicit, service-bound credential references."""

    def __init__(self, path=None):
        self.path = _absolute(path) if path is not None else _default_config_path()
        self._loaded_revision = None
        self._store = _new_store()

    def _read_store(self):
        if _has_reparse_attribute(self.path):
            _error("UNSAFE_CONFIG_PATH", "Configuration file cannot be a symbolic link or reparse point", exit_code=8)
        try:
            metadata = self.path.stat()
        except FileNotFoundError:
            return _new_store()
        except OSError as exc:
            _error("CONFIG_READ_FAILED", "Could not inspect configuration file", {"reason": str(exc)}, 8)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > _CONFIG_MAX_BYTES:
            _error("CONFIG_CORRUPT", "Configuration must be a regular file no larger than 2 MiB", exit_code=8)
        try:
            with self.path.open("rb") as stream:
                raw = stream.read(_CONFIG_MAX_BYTES + 1)
            if len(raw) > _CONFIG_MAX_BYTES:
                _error("CONFIG_CORRUPT", "Configuration exceeds the 2 MiB limit", exit_code=8)
            parsed = strict_loads(raw.decode("utf-8-sig"))
        except CliError as exc:
            _error("CONFIG_CORRUPT", "Configuration JSON is invalid", {"cause": exc.code}, 8)
        except (OSError, UnicodeError) as exc:
            _error("CONFIG_READ_FAILED", "Could not read configuration file", {"reason": str(exc)}, 8)
        return _validate_store(parsed)

    def load(self):
        """Return a validated copy of the current on-disk configuration."""
        self._store = self._read_store()
        self._loaded_revision = self._store["revision"]
        return copy.deepcopy(self._store)

    def _update(self, change, before_publish=None):
        with _configuration_lock(self.path):
            current = self._read_store()
            if self._loaded_revision is not None and current["revision"] != self._loaded_revision:
                _error(
                    "CONFIG_CONFLICT",
                    "Configuration changed since it was loaded; reload and repeat the edit",
                    {"expected_revision": self._loaded_revision, "actual_revision": current["revision"]},
                    4,
                )
            candidate = copy.deepcopy(current)
            change(candidate)
            candidate["revision"] = current["revision"] + 1
            candidate = _validate_store(candidate)
            if before_publish is not None:
                before_publish(candidate)
            try:
                atomic_json(self.path, candidate, overwrite=True)
            except CliError:
                raise
            self._store = candidate
            self._loaded_revision = candidate["revision"]
            return copy.deepcopy(candidate)

    def add(self, name, fields):
        key = _validate_name(name)
        profile = _validate_profile(name, fields)

        def change(store):
            if key in store["profiles"]:
                _error("PROFILE_EXISTS", "A profile with this name already exists", {"profile": name}, 2)
            store["profiles"][key] = profile

        return self._update(change)["profiles"][key].copy()

    def set(self, name, fields):
        key = _validate_name(name)
        if not isinstance(fields, dict):
            _error("INVALID_PROFILE", "Profile fields must be an object")
        if not fields:
            _error("INVALID_PROFILE", "At least one profile field must be changed")

        def change(store):
            if key not in store["profiles"]:
                _error("PROFILE_NOT_FOUND", "Profile does not exist", {"profile": name}, 2)
            old = store["profiles"][key]
            updated = _validate_profile(old["name"], fields, existing=old)
            store["profiles"][key] = updated

        return self._update(change)["profiles"][key].copy()

    def use(self, name):
        key = _validate_name(name)

        def change(store):
            if key not in store["profiles"]:
                _error("PROFILE_NOT_FOUND", "Profile does not exist", {"profile": name}, 2)
            store["active_profile"] = store["profiles"][key]["name"]

        return self._update(change)["active_profile"]

    def list(self):
        store = self._read_store()
        rows = []
        for key in sorted(store["profiles"]):
            profile = copy.deepcopy(store["profiles"][key])
            credential = store["credential_refs"].get(profile["auth_ref"])
            profile["credential_source"] = self._credential_display(credential)
            profile["active"] = profile["name"] == store["active_profile"]
            rows.append(profile)
        return rows

    def show(self, name):
        key = _validate_name(name)
        store = self._read_store()
        profile = store["profiles"].get(key)
        if profile is None:
            _error("PROFILE_NOT_FOUND", "Profile does not exist", {"profile": name}, 2)
        result = copy.deepcopy(profile)
        credential = store["credential_refs"].get(profile["auth_ref"])
        result["credential_source"] = self._credential_display(credential)
        result["active"] = profile["name"] == store["active_profile"]
        result["target_fingerprint"] = {
            "service": service_key_for(profile["base_url"]),
            "mode": profile["mode"],
            "game_id": profile["game_id"],
        }
        return result

    @staticmethod
    def _credential_display(entry):
        if entry is None:
            return {"configured": False, "kind": None}
        result = {"configured": True, "kind": entry["kind"]}
        if entry["kind"] == "file":
            result["path"] = entry["source"]
        elif entry["kind"] == "env":
            result["variable"] = entry["source"]
        return result

    def auth(self, name, token_file=None, token_env=None, token=None):
        key = _validate_name(name)
        selected = sum(value is not None for value in (token_file, token_env, token))
        if selected != 1:
            _error("TOKEN_SOURCE_REQUIRED", "Choose exactly one token-file, token-env, or keyring token source")

        current_store = self._read_store()
        if key not in current_store["profiles"]:
            _error("PROFILE_NOT_FOUND", "Profile does not exist", {"profile": name}, 2)
        profile = current_store["profiles"][key]
        auth_ref = profile["auth_ref"]

        # Read and validate a token file once during setup; retain only its pinned
        # absolute path. At command time the file is read once into memory before
        # the request/preflight confirmation boundary.
        if token_file is not None:
            pinned = _absolute(token_file)
            _read_token_file(pinned)
            kind, source = "file", str(pinned)
        elif token_env is not None:
            if not isinstance(token_env, str) or not _ENV_NAME_RE.fullmatch(token_env):
                _error("INVALID_TOKEN_ENV", "token_env must be an environment variable name")
            kind, source = "env", token_env
        else:
            _validate_token(token)
            try:
                import keyring
            except ImportError:
                _error(
                    "KEYRING_UNAVAILABLE",
                    "OS keyring support is unavailable; configure a token-file or token-env reference",
                )
            kind = "keyring"
            # The profile auth_ref is the stable local credential lineage. Rotating
            # its source must not erase unknown receipt ancestry from the ledger.
            source = auth_ref

        def change(store):
            if key not in store["profiles"]:
                _error("PROFILE_NOT_FOUND", "Profile does not exist", {"profile": name}, 2)
            profile = store["profiles"][key]
            if profile["auth_ref"] != auth_ref:
                _error("CONFIG_CONFLICT", "Profile credential lineage changed while auth was being updated", exit_code=4)
            store["credential_refs"][auth_ref] = {
                "kind": kind,
                "service_key": service_key_for(profile["base_url"]),
                "source": source,
            }

        def save_keyring(_candidate):
            if kind == "keyring":
                try:
                    keyring.set_password(_KEYRING_SERVICE, auth_ref, token)
                except Exception:
                    # Backend exception text can echo the value being stored.
                    _error("KEYRING_UNAVAILABLE", "Could not save token in the OS keyring", exit_code=8)

        self._update(change, before_publish=save_keyring)
        return {"profile": name, "auth_ref": auth_ref, "source": self._credential_display({"kind": kind, "source": source})}

    def resolve(self, name=None, mutation=False, overrides=None, noninteractive=False):
        """Resolve one immutable target context and read its credential once."""
        overrides = {} if overrides is None else overrides
        if not isinstance(overrides, dict):
            _error("INVALID_OVERRIDE", "Target overrides must be an object")
        allowed_overrides = {"base_url", "mode", "game", "game_id", "token_file", "token_env"}
        unknown = set(overrides) - allowed_overrides
        if unknown:
            _error("INVALID_OVERRIDE", "Unsupported target override", {"unknown_fields": sorted(unknown)})
        if "game" in overrides and "game_id" in overrides:
            _error("INVALID_OVERRIDE", "Use only one of game or game_id")
        if mutation and "mode" in overrides:
            _error("MODE_OVERRIDE_FORBIDDEN", "Mutation commands cannot override profile mode")
        if type(mutation) is not bool:
            _error("INVALID_ARGUMENT", "mutation must be a boolean")
        if type(noninteractive) is not bool:
            _error("INVALID_ARGUMENT", "noninteractive must be a boolean")

        selected_name = name
        if mutation and not selected_name:
            _error("PROFILE_REQUIRED", "Mutation commands require an explicit --profile")
        if selected_name is None:
            selected_name = os.environ.get("HEXUDON_PROFILE")
        store = self._read_store()
        if selected_name is None:
            selected_name = store["active_profile"]
        if selected_name is None:
            _error("PROFILE_REQUIRED", "Choose a profile with --profile or hex profile use")
        key = _validate_name(selected_name)
        profile = store["profiles"].get(key)
        if profile is None:
            _error("PROFILE_NOT_FOUND", "Profile does not exist", {"profile": selected_name})

        context = copy.deepcopy(profile)
        context["profile"] = profile["name"]
        if "base_url" in overrides:
            context["base_url"] = canonical_url(overrides["base_url"])
        context["service_key"] = service_key_for(context["base_url"])
        mode = overrides.get("mode", profile["mode"])
        if mode not in _VALID_MODES:
            _error("INVALID_MODE", "mode must be practice, competitive, or live")
        context["mode"] = mode
        game_id = overrides.get("game_id", overrides.get("game", profile["game_id"]))
        context["game_id"] = _validate_game_id(game_id)
        target_service_changed = service_key_for(context["base_url"]) != service_key_for(profile["base_url"])
        target_game_changed = context["game_id"] != profile["game_id"]
        saved_scope_matches = mode == profile["mode"] and not target_game_changed and not target_service_changed
        context["allow_live"] = bool(profile["allow_live"] and saved_scope_matches)
        if target_service_changed:
            # An override is an independent service target. It inherits neither
            # service policy nor a credential binding from the saved profile.
            context["auth_ref"] = None
            context["adapter"] = "btc"
            context["ca_file"] = None
            context["proxy"] = None
            context["allow_http"] = _is_loopback_url(context["base_url"])
        else:
            context["allow_http"] = profile["allow_http"]
            context["adapter"] = profile["adapter"]
            context["ca_file"] = profile["ca_file"]
            context["proxy"] = profile["proxy"]

        scheme = urlsplit(context["base_url"]).scheme
        if scheme == "http" and not context["allow_http"]:
            _error("HTTP_NOT_ALLOWED", "This profile does not allow HTTP for the selected service")
        if scheme == "http" and not _is_loopback_url(context["base_url"]) and not profile["allow_http"]:
            _error("HTTP_NOT_ALLOWED", "Remote HTTP requires explicit allow_http profile policy")

        token_file = overrides.get("token_file")
        token_env = overrides.get("token_env")
        if token_file is not None and token_env is not None:
            _error("INVALID_OVERRIDE", "Choose only one of token_file or token_env")
        explicit_credential = token_file is not None or token_env is not None
        if target_service_changed and not explicit_credential:
            _error(
                "CREDENTIAL_REQUIRED_FOR_TARGET_OVERRIDE",
                "Changing the service requires an explicit token-file or token-env source",
            )

        if explicit_credential:
            if token_file is not None:
                pinned = _absolute(token_file)
                token = _read_token_file(pinned)
                kind, source = "file", str(pinned)
            else:
                if not isinstance(token_env, str) or not _ENV_NAME_RE.fullmatch(token_env):
                    _error("INVALID_TOKEN_ENV", "token_env must be an environment variable name")
                value = os.environ.get(token_env)
                if value is None:
                    _error("TOKEN_ENV_MISSING", "Token environment variable is not set", {"variable": token_env})
                token = _validate_token(value)
                kind, source = "env", token_env
            # An invocation-level source is a distinct but stable local lineage;
            # derive it from its explicit reference, never from token contents.
            lineage_material = "{}\n{}\n{}".format(context["service_key"], kind, source)
            context["auth_ref"] = str(uuid.uuid5(uuid.NAMESPACE_URL, lineage_material))
        else:
            auth_ref = profile["auth_ref"]
            entry = store["credential_refs"].get(auth_ref)
            if entry is None:
                _error("TOKEN_REQUIRED", "No credential is configured for this profile", {"profile": profile["name"]})
            if entry["service_key"] != context["service_key"]:
                _error("CREDENTIAL_TARGET_MISMATCH", "Profile credential is bound to another service", exit_code=8)
            context["auth_ref"] = auth_ref
            if noninteractive and entry["kind"] == "keyring":
                _error(
                    "HEADLESS_TOKEN_SOURCE_REQUIRED",
                    "Noninteractive commands require an explicit token-file or token-env reference",
                )
            token = _credential_token(entry, profile_name=profile["name"])

        # No caller can mutate the stored profile through the returned context.
        return context, token

