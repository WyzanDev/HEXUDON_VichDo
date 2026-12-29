"""Contract tests for strict plan/config data and portable profile storage."""

from __future__ import annotations

import json
import multiprocessing
import os
import sys
import types
from pathlib import Path

import pytest

import hexudon_cli.profiles as profiles_module
from hexudon_cli.contracts import (
    atomic_json,
    canonical_url,
    digest,
    load_json,
    sanitize,
    service_key,
    strict_loads,
    validate_plan,
)
from hexudon_cli.errors import CliError
from hexudon_cli.profiles import Profiles


def _payload():
    return {"game_id": "round-17", "day": 0, "actions": [[0], [-1], [5]]}


def _profile_fields(**overrides):
    fields = {
        "base_url": "https://solver.example/hexudon",
        "mode": "practice",
        "game_id": "round-17",
    }
    fields.update(overrides)
    return fields


def _child_add_profile(config_path, name, start_event, result_queue):
    try:
        start_event.wait(5)
        Profiles(config_path).add(
            name,
            {
                "base_url": "https://solver.example",
                "mode": "practice",
                "game_id": name,
            },
        )
        result_queue.put((name, None))
    except Exception as exc:  # surfaced in the parent assertion
        result_queue.put((name, type(exc).__name__ + ": " + str(exc)))


@pytest.mark.parametrize(
    "source",
    [
        '{"x":1,"x":2}',
        '{"x":NaN}',
        '{"x":Infinity}',
        '{"x":1e999}',
        '{"x":"\\ud800"}',
        "[" * 66 + "0" + "]" * 66,
        "{} {}",
    ],
)
def test_strict_loads_rejects_ambiguous_or_unbounded_json(source):
    with pytest.raises(CliError):
        strict_loads(source)


def test_strict_loads_accepts_utf8_values_without_duplicate_keys():
    assert strict_loads('{"thành_công":true,"n":1.25}') == {"thành_công": True, "n": 1.25}


def test_load_json_is_bounded_and_accepts_utf8_bom(tmp_path):
    path = tmp_path / "input.json"
    path.write_bytes(b"\xef\xbb\xbf{\"day\":0}")
    assert load_json(path) == {"day": 0}
    path.write_bytes(b" " * 32)
    with pytest.raises(CliError) as error:
        load_json(path, limit=8)
    assert error.value.code == "INPUT_TOO_LARGE"


def test_load_json_rejects_non_regular_paths(tmp_path):
    with pytest.raises(CliError) as error:
        load_json(tmp_path)
    assert error.value.code == "INPUT_NOT_REGULAR"


def test_validate_plan_rejects_python_bool_float_and_unknown_fields():
    cases = [
        {"game_id": "g", "day": True, "actions": [[0], [0], [0]]},
        {"game_id": "g", "day": 1.0, "actions": [[0], [0], [0]]},
        {"game_id": "g", "day": 0, "actions": [[True], [0], [0]]},
        {"game_id": "g", "day": 0, "actions": [[1.0], [0], [0]]},
        {"game_id": "g", "day": 0, "actions": [[0], [0], [0]], "extra": 1},
    ]
    for value in cases:
        with pytest.raises(CliError):
            validate_plan(value)


def test_validate_plan_preserves_raw_payload_and_allows_negative_wait():
    payload = _payload()
    assert validate_plan(payload) is payload
    assert validate_plan(payload)["actions"][1] == [-1]


def test_plan_envelope_requires_exact_v1_metadata_and_matching_digest():
    payload = _payload()
    envelope = {
        "kind": "plan",
        "schema_version": "hexudon.plan/v1",
        "target": {
            "service": "https://solver.example/hexudon",
            "game_id": "round-17",
            "mode": "practice",
        },
        "payload": payload,
        "payload_sha256": digest(payload),
        "snapshot_sha256": "a" * 64,
        "prepared_at": "2026-11-06T13:15:00Z",
        "validation": {"ok": True},
    }
    assert validate_plan(envelope) == payload

    bad_digest = dict(envelope, payload_sha256="b" * 64)
    with pytest.raises(CliError) as error:
        validate_plan(bad_digest)
    assert error.value.code == "PLAN_DIGEST_MISMATCH"

    bad_marker = dict(envelope, kind="other")
    with pytest.raises(CliError) as error:
        validate_plan(bad_marker)
    assert error.value.code == "PLAN_VERSION_UNSUPPORTED"


def test_plan_envelope_rejects_unknown_markers_without_raw_fallback():
    value = {"kind": "future-plan", "game_id": "g", "day": 0, "actions": [[0], [0], [0]]}
    with pytest.raises(CliError):
        validate_plan(value)


@pytest.mark.parametrize(
    "url",
    [
        "ftp://solver.example",
        "https://user:pass@solver.example",
        "https://solver.example/path/../escape",
        "https://solver.example/%2e%2e/escape",
        "https://solver.example/a%2fb",
        "https://solver.example/path?",
        "https://solver.example/path#",
        "https://solver.example\\evil",
        "https://solver.example:0",
        "https://[2001:db8::1%25eth0]/",
    ],
)
def test_canonical_url_rejects_unsafe_or_ambiguous_targets(url):
    with pytest.raises(CliError):
        canonical_url(url)


def test_canonical_url_normalizes_host_default_port_and_preserves_prefix():
    assert canonical_url("HTTPS://Solver.Example:443/HEXUDON/") == "https://solver.example/HEXUDON"
    assert canonical_url("http://[::1]:80/hexudon") == "http://[::1]/hexudon"
    assert service_key("https://solver.example/hexudon") != service_key("https://solver.example/other")


def test_sanitize_redacts_sensitive_keys_values_and_terminal_controls():
    clean = sanitize(
        {
            "Authorization": "Bearer secret-token",
            "credential_source": {"configured": True, "kind": "env", "variable": "HEXUDON_TOKEN"},
            "safe": "value secret-token\x1b[31mred\x1b[0m",
            "bad\x1b[2Jtoken": "secret-token",
        },
        secrets=("secret-token",),
    )
    assert "secret-token" not in json.dumps(clean)
    assert "\x1b" not in json.dumps(clean)
    assert clean["Authorization"] == "[REDACTED]"
    assert clean["credential_source"]["configured"] is True
    assert clean["badtoken"] == "[REDACTED]"


def test_sanitize_replaces_unpaired_surrogate_for_safe_output():
    clean = sanitize({"message": "bad\ud800value"})
    json.dumps(clean, ensure_ascii=False).encode("utf-8")
    assert "�" in clean["message"]


def test_atomic_json_is_utf8_no_bom_and_no_clobber(tmp_path):
    target = tmp_path / "result.json"
    atomic_json(target, {"ok": True, "message": "ภาษาไทย"})
    raw = target.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert json.loads(raw.decode("utf-8"))["message"] == "ภาษาไทย"
    with pytest.raises(CliError) as error:
        atomic_json(target, {"ok": False})
    assert error.value.code == "OUTPUT_EXISTS"
    assert json.loads(target.read_text(encoding="utf-8"))["ok"] is True


def test_atomic_json_rejects_protected_paths(tmp_path):
    protected = tmp_path / "archive" / "output.json"
    with pytest.raises(CliError) as error:
        atomic_json(protected, {})
    assert error.value.code == "PROTECTED_OUTPUT"


def test_atomic_json_rejects_symlink_target_when_supported(tmp_path):
    actual = tmp_path / "actual.json"
    link = tmp_path / "link.json"
    actual.write_text("{}", encoding="utf-8")
    try:
        link.symlink_to(actual)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are unavailable on this platform")
    with pytest.raises(CliError) as error:
        atomic_json(link, {"new": True}, overwrite=True)
    assert error.value.code == "UNSAFE_OUTPUT"


def _default_path_across_working_directories(tmp_path, monkeypatch):
    first_cwd = tmp_path / "first-cwd"
    second_cwd = tmp_path / "second-cwd"
    first_cwd.mkdir()
    second_cwd.mkdir()
    monkeypatch.chdir(first_cwd)
    first_path = Profiles().path
    monkeypatch.chdir(second_cwd)
    second_path = Profiles().path
    assert second_path == first_path
    return first_path


def _mock_profile_platform(monkeypatch, name):
    # Patch only the module's os reference. Mutating global os.name can make
    # pathlib select WindowsPath on POSIX and break otherwise unrelated paths.
    monkeypatch.setattr(
        profiles_module,
        "os",
        types.SimpleNamespace(name=name, environ=os.environ),
    )


def test_profiles_default_windows_path_uses_appdata_and_ignores_cwd(tmp_path, monkeypatch):
    monkeypatch.delenv("HEXUDON_CONFIG", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    roaming = tmp_path / "roaming"
    monkeypatch.setenv("APPDATA", str(roaming))
    _mock_profile_platform(monkeypatch, "nt")

    assert _default_path_across_working_directories(tmp_path, monkeypatch) == (
        roaming / "hexudon" / "cli.json"
    )


def test_profiles_default_windows_path_falls_back_to_home_and_ignores_cwd(tmp_path, monkeypatch):
    monkeypatch.delenv("HEXUDON_CONFIG", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    home = tmp_path / "home"
    monkeypatch.setattr(profiles_module.Path, "home", lambda: home)
    _mock_profile_platform(monkeypatch, "nt")

    assert _default_path_across_working_directories(tmp_path, monkeypatch) == (
        home / "AppData" / "Roaming" / "hexudon" / "cli.json"
    )


def test_profiles_default_posix_path_uses_absolute_xdg_config_home(tmp_path, monkeypatch):
    monkeypatch.delenv("HEXUDON_CONFIG", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    xdg_config = tmp_path / "xdg-config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg_config))
    _mock_profile_platform(monkeypatch, "posix")

    assert _default_path_across_working_directories(tmp_path, monkeypatch) == (
        xdg_config / "hexudon" / "cli.json"
    )


@pytest.mark.parametrize("xdg_value", [None, "relative-config"])
def test_profiles_default_posix_path_falls_back_to_home_when_xdg_is_not_absolute(
    tmp_path, monkeypatch, xdg_value
):
    monkeypatch.delenv("HEXUDON_CONFIG", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    if xdg_value is None:
        monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    else:
        monkeypatch.setenv("XDG_CONFIG_HOME", xdg_value)
    home = tmp_path / "home"
    monkeypatch.setattr(profiles_module.Path, "home", lambda: home)
    _mock_profile_platform(monkeypatch, "posix")

    assert _default_path_across_working_directories(tmp_path, monkeypatch) == (
        home / ".config" / "hexudon" / "cli.json"
    )


def test_profile_crud_is_case_insensitive_and_returns_copies(tmp_path):
    store = Profiles(tmp_path / "config" / "cli.json")
    created = store.add("Local_1", _profile_fields(adapter="fixture-v1", base_url="http://127.0.0.1:8088"))
    assert created["allow_http"] is True
    assert store.use("local_1") == "Local_1"
    shown = store.show("LOCAL_1")
    assert shown["active"] is True
    assert shown["credential_source"] == {"configured": False, "kind": None}
    assert shown["target_fingerprint"]["service"] == "http://127.0.0.1:8088"
    assert store.list()[0]["name"] == "Local_1"
    with pytest.raises(CliError) as error:
        store.add("LOCAL_1", _profile_fields())
    assert error.value.code == "PROFILE_EXISTS"
    loaded = store.load()
    loaded["profiles"]["local_1"]["game_id"] = "tampered"
    assert store.show("local_1")["game_id"] == "round-17"


def test_profile_set_service_change_rotates_auth_and_clears_old_policy(tmp_path):
    ca = tmp_path / "root.pem"
    ca.write_text("not a real cert; path is only stored here", encoding="utf-8")
    store = Profiles(tmp_path / "cli.json")
    original = store.add(
        "live",
        _profile_fields(
            base_url="https://one.example/api",
            mode="live",
            allow_live=True,
            allow_http=True,
            ca_file=ca,
            proxy="http://proxy.example:9000",
        ),
    )
    updated = store.set("live", {"base_url": "https://two.example/new"})
    assert updated["auth_ref"] != original["auth_ref"]
    assert updated["allow_live"] is False
    assert updated["allow_http"] is False
    assert updated["ca_file"] is None
    assert updated["proxy"] is None
    assert updated["adapter"] == "btc"


def test_profile_game_or_mode_change_requires_fresh_live_authorization(tmp_path):
    store = Profiles(tmp_path / "cli.json")
    store.add("live", _profile_fields(mode="live", allow_live=True))
    assert store.set("live", {"game_id": "another-game"})["allow_live"] is False
    assert store.set("live", {"allow_live": True})["allow_live"] is True
    assert store.set("live", {"mode": "practice"})["allow_live"] is False


def test_profile_set_pins_ca_path_at_edit_time(tmp_path, monkeypatch):
    root = tmp_path / "working"
    root.mkdir()
    ca = root / "ca.pem"
    ca.write_text("test", encoding="utf-8")
    config = tmp_path / "config.json"
    store = Profiles(config)
    store.add("local", _profile_fields(base_url="http://localhost:8080"))
    monkeypatch.chdir(root)
    store.set("local", {"ca_file": "ca.pem"})
    assert store.show("local")["ca_file"] == str(ca)
    monkeypatch.chdir(tmp_path)
    assert store.show("local")["ca_file"] == str(ca)


def test_profile_auth_env_reference_stays_bound_to_service_and_lineage(tmp_path, monkeypatch):
    config = tmp_path / "cli.json"
    store = Profiles(config)
    created = store.add("local", _profile_fields())
    store.auth("local", token_env="HEX_TEST_TOKEN")
    first_auth_ref = store.show("local")["auth_ref"]
    monkeypatch.setenv("HEX_TEST_TOKEN", "secret-value-1")
    context, token = store.resolve("local")
    assert token == "secret-value-1"
    assert context["auth_ref"] == first_auth_ref
    assert context["service_key"] == "https://solver.example/hexudon"
    store.auth("local", token_env="HEX_TEST_TOKEN")
    assert store.show("local")["auth_ref"] == first_auth_ref
    persisted = config.read_text(encoding="utf-8")
    assert "secret-value-1" not in persisted
    assert created["auth_ref"] == first_auth_ref


def test_token_file_reference_is_absolute_and_reads_one_final_newline(tmp_path, monkeypatch):
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    token_file = source_dir / "token.txt"
    token_file.write_text("file-token\n", encoding="utf-8")
    config = tmp_path / "cli.json"
    store = Profiles(config)
    store.add("local", _profile_fields())
    monkeypatch.chdir(source_dir)
    store.auth("local", token_file="token.txt")
    monkeypatch.chdir(tmp_path)
    context, token = store.resolve("local")
    assert token == "file-token"
    assert store.show("local")["credential_source"]["path"] == str(token_file)
    assert context["auth_ref"] == store.show("local")["auth_ref"]


def test_profile_auth_never_writes_keyring_token_into_config(tmp_path, monkeypatch):
    values = {}
    fake_keyring = types.SimpleNamespace(
        set_password=lambda service, username, password: values.__setitem__((service, username), password),
        get_password=lambda service, username: values.get((service, username)),
    )
    monkeypatch.setitem(sys.modules, "keyring", fake_keyring)
    config = tmp_path / "cli.json"
    store = Profiles(config)
    created = store.add("local", _profile_fields())
    configured = store.auth("local", token="not-in-config")
    assert configured["auth_ref"] == created["auth_ref"]
    assert "not-in-config" not in config.read_text(encoding="utf-8")
    assert store.resolve("local")[1] == "not-in-config"


def test_noninteractive_resolve_does_not_unlock_os_keyring(tmp_path, monkeypatch):
    calls = []
    fake_keyring = types.SimpleNamespace(
        set_password=lambda *_: None,
        get_password=lambda *_: calls.append("read"),
    )
    monkeypatch.setitem(sys.modules, "keyring", fake_keyring)
    store = Profiles(tmp_path / "cli.json")
    store.add("local", _profile_fields())
    store.auth("local", token="private")
    with pytest.raises(CliError) as error:
        store.resolve("local", noninteractive=True)
    assert error.value.code == "HEADLESS_TOKEN_SOURCE_REQUIRED"
    assert calls == []


def test_target_override_requires_fresh_credential_and_clears_inherited_policy(tmp_path, monkeypatch):
    store = Profiles(tmp_path / "cli.json")
    store.add(
        "live",
        _profile_fields(
            mode="live",
            allow_live=True,
            ca_file=None,
            proxy="http://proxy.example:9000",
        ),
    )
    store.auth("live", token_env="ORIGINAL_TOKEN")
    monkeypatch.setenv("ORIGINAL_TOKEN", "one")
    monkeypatch.setenv("OTHER_TOKEN", "two")
    with pytest.raises(CliError) as error:
        store.resolve("live", mutation=True, overrides={"base_url": "https://other.example/new"})
    assert error.value.code == "CREDENTIAL_REQUIRED_FOR_TARGET_OVERRIDE"
    context, token = store.resolve(
        "live",
        mutation=True,
        overrides={"base_url": "https://other.example/new", "token_env": "OTHER_TOKEN"},
    )
    assert token == "two"
    assert context["base_url"] == "https://other.example/new"
    assert context["service_key"] == "https://other.example/new"
    assert context["allow_live"] is False
    assert context["allow_http"] is False
    assert context["ca_file"] is None
    assert context["proxy"] is None
    assert context["auth_ref"] != store.show("live")["auth_ref"]


def test_mutation_requires_named_profile_and_forbids_mode_override(tmp_path, monkeypatch):
    store = Profiles(tmp_path / "cli.json")
    store.add("local", _profile_fields())
    store.auth("local", token_env="HEX_TEST_TOKEN")
    monkeypatch.setenv("HEXUDON_PROFILE", "local")
    monkeypatch.setenv("HEX_TEST_TOKEN", "token")
    with pytest.raises(CliError) as error:
        store.resolve(mutation=True)
    assert error.value.code == "PROFILE_REQUIRED"
    with pytest.raises(CliError) as error:
        store.resolve("local", mutation=True, overrides={"mode": "practice"})
    assert error.value.code == "MODE_OVERRIDE_FORBIDDEN"


def test_remote_http_requires_explicit_profile_permission(tmp_path):
    store = Profiles(tmp_path / "cli.json")
    with pytest.raises(CliError) as error:
        store.add("remote", _profile_fields(base_url="http://solver.example"))
    assert error.value.code == "HTTP_NOT_ALLOWED"
    profile = store.add("remote", _profile_fields(base_url="http://solver.example", allow_http=True))
    assert profile["allow_http"] is True


def test_config_future_version_and_invalid_auth_ref_fail_closed(tmp_path):
    config = tmp_path / "cli.json"
    config.write_text(
        json.dumps(
            {
                "schema_version": "hexudon.config/v99",
                "revision": 1,
                "active_profile": None,
                "profiles": {},
                "credential_refs": {},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(CliError) as error:
        Profiles(config).load()
    assert error.value.code == "CONFIG_VERSION_UNSUPPORTED"


def test_stale_profile_writer_detects_revision_conflict(tmp_path):
    config = tmp_path / "cli.json"
    first = Profiles(config)
    first.add("local", _profile_fields())
    stale = Profiles(config)
    stale.load()
    first.set("local", {"game_id": "changed"})
    with pytest.raises(CliError) as error:
        stale.set("local", {"game_id": "lost-update"})
    assert error.value.code == "CONFIG_CONFLICT"
    assert Profiles(config).show("local")["game_id"] == "changed"


def test_concurrent_profile_adds_serialize_without_lost_updates(tmp_path):
    config = tmp_path / "cli.json"
    context = multiprocessing.get_context("spawn")
    start_event = context.Event()
    result_queue = context.Queue()
    processes = [
        context.Process(target=_child_add_profile, args=(config, name, start_event, result_queue))
        for name in ("first", "second")
    ]
    for process in processes:
        process.start()
    start_event.set()
    for process in processes:
        process.join(20)
    try:
        assert all(process.exitcode == 0 for process in processes)
        results = [result_queue.get(timeout=1) for _ in processes]
        assert all(error is None for _, error in results), results
        names = {entry["name"] for entry in Profiles(config).list()}
        assert names == {"first", "second"}
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join()

