"""Experimental read-only public API for HEXUDON services."""
from __future__ import annotations

import os
from types import MappingProxyType
import unicodedata

from .contracts import canonical_url
from .errors import CliError
from .transport import Budget, Client


READ_API_VERSION = 1

RESOURCE_PATHS = MappingProxyType({
    "config": "/api/game/config",
    "board": "/api/game/board",
    "day": "/api/game/day",
    "state": "/api/game/state",
    "result": "/api/game/result",
    "history": "/api/game/actions",
    "replay": "/api/game/replay",
    "practice-score": "/api/game/practice/score",
    "practice-peer": "/api/game/practice/peer",
    "competitive-state": "/api/game/competitive/state",
})


def _validate_game_id(game_id: str) -> str:
    if not isinstance(game_id, str) or not game_id or len(game_id) > 256:
        raise CliError("INVALID_GAME_ID", "game_id must be a non-empty string of at most 256 characters", 2)
    if any(unicodedata.category(char) == "Cc" for char in game_id):
        raise CliError("INVALID_GAME_ID", "game_id cannot contain control characters", 2)
    return game_id


def _path_for_resource(resource: str) -> str:
    if not isinstance(resource, str) or resource not in RESOURCE_PATHS:
        raise CliError("UNKNOWN_RESOURCE", "The requested resource is not available in the read API", 2)
    return RESOURCE_PATHS[resource]


def read_path(client: Client, path: str, game_id: str) -> dict:
    """GET one of the API's explicitly whitelisted resource paths."""
    valid_game_id = _validate_game_id(game_id)
    if not isinstance(path, str) or path not in RESOURCE_PATHS.values():
        raise CliError("UNKNOWN_RESOURCE_PATH", "The requested path is not available in the read API", 2)
    return client.request("GET", path, params={"game_id": valid_game_id})


def read_resource(client: Client, resource: str, game_id: str) -> dict:
    """GET a named resource and preserve the transport's raw response envelope."""
    return read_path(client, _path_for_resource(resource), game_id)


class ReadClient:
    """Small read-only wrapper around the CLI's bounded HTTP transport."""

    def __init__(self, base_url, token, timeout=15.0, *, ca_file=None, proxy=None, budget=None):
        canonical_base = canonical_url(base_url)
        # Let the transport's Budget class define the supported timeout range
        # and numeric types. The temporary object validates without starting the
        # lifetime used by a later read.
        timeout_budget = Budget(timeout)
        if budget is not None and not isinstance(budget, Budget):
            raise CliError("INVALID_BUDGET", "budget must be a Budget instance", 2)
        if ca_file is not None:
            if not isinstance(ca_file, (str, os.PathLike)):
                raise CliError("INVALID_CA_FILE", "ca_file must be a text file path", 2)
            try:
                ca_file = os.fspath(ca_file)
            except TypeError as exc:
                raise CliError("INVALID_CA_FILE", "ca_file must be a text file path", 2) from exc
            if not isinstance(ca_file, str) or not ca_file.strip():
                raise CliError("INVALID_CA_FILE", "ca_file must be a non-empty text file path", 2)
        if proxy is not None and not isinstance(proxy, str):
            raise CliError("INVALID_PROXY", "proxy must be a URL string", 2)
        self._context = {"base_url": canonical_base, "ca_file": ca_file, "proxy": proxy}
        self._token = token
        self._timeout = timeout_budget.seconds
        self._budget = budget

    def read(self, resource: str, game_id: str) -> dict:
        budget = self._budget if self._budget is not None else Budget(self._timeout)
        client = Client(self._context, self._token, budget)
        return read_resource(client, resource, game_id)

    def __repr__(self) -> str:
        return "ReadClient(base_url={!r}, timeout={!r}, budget={!r})".format(
            self._context["base_url"], self._timeout, "shared" if self._budget is not None else "per-read"
        )
