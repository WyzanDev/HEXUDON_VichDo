from __future__ import annotations

from dataclasses import dataclass
import json
import hashlib
from pathlib import Path
import tempfile
import time
from typing import Any
from urllib.parse import urlparse

import requests


class APIError(RuntimeError):
    def __init__(self, status: int, message: str):
        self.status = status
        super().__init__(f"HTTP {status}: {message}")


@dataclass
class Settings:
    base_url: str
    game_id: str
    token_file: Path
    output_dir: Path
    timeout_seconds: float
    poll_seconds: float
    deadline_margin_seconds: float
    planner: dict
    run_name: str = "baseline"
    min_request_interval: float = 0.35
    solver: str = "baseline"
    seed: int = 20261108

    @classmethod
    def load(cls, path: str = "config.json") -> Settings:
        file = Path(path).resolve()
        data = json.loads(file.read_text())
        base = data["base_url"].rstrip("/")
        url = urlparse(base)
        if not url.netloc or (url.scheme != "https" and not
                              (url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1"))):
            raise ValueError("Use HTTPS for the API, or HTTP on localhost")
        if url.username or url.password or url.query or url.fragment:
            raise ValueError("base_url must not contain credentials, query, or fragment")
        settings = cls(base, data["game_id"], file.parent / data["token_file"],
                       file.parent / data.get("output_dir", "runs"),
                       float(data.get("timeout_seconds", 15)), float(data.get("poll_seconds", 1)),
                       float(data.get("deadline_margin_seconds", 2)), data.get("planner", {}),
                       data.get("run_name", "baseline"), float(data.get("min_request_interval", 0.35)),
                       data.get("solver", "baseline"), data.get("seed", 20261108))
        if (settings.timeout_seconds <= 0 or settings.poll_seconds <= 0 or
                settings.deadline_margin_seconds < 0 or settings.min_request_interval < 0):
            raise ValueError("Invalid timeout/poll/deadline margin")
        if settings.solver not in ("baseline", "hybrid", "coordinated", "portfolio") or type(settings.seed) is not int:
            raise ValueError("solver must be baseline/hybrid/coordinated/portfolio and seed must be an integer")
        return settings


class Client:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.session = requests.Session()

    def close(self):
        self.session.close()

    def _wait_for_slot(self):
        """Coordinate CLI processes sharing a team token, not just one Session."""
        if self.settings.min_request_interval == 0:
            return
        import fcntl
        identity = self.settings.base_url + str(self.settings.token_file.resolve())
        name = "hexudon-rate-" + hashlib.sha256(identity.encode()).hexdigest()[:20]
        with (Path(tempfile.gettempdir()) / name).open("a+") as gate:
            fcntl.flock(gate, fcntl.LOCK_EX)
            gate.seek(0)
            try:
                previous = float(gate.read() or 0)
            except ValueError:
                previous = 0
            current = time.monotonic()
            if previous > current:
                previous = 0  # stale monotonic timestamp after a reboot
            delay = self.settings.min_request_interval - (current - previous)
            if delay > 0:
                time.sleep(delay)
            gate.seek(0)
            gate.truncate()
            gate.write(str(time.monotonic()))
            gate.flush()
            fcntl.flock(gate, fcntl.LOCK_UN)

    def request(self, method: str, path: str, payload: dict | None = None, *, game_api: bool = True) -> Any:
        """``game_api=False`` targets the manager service, which takes the raw token and no game_id."""
        token = self.settings.token_file.read_text().strip()
        if not token or "\n" in token or "\r" in token:
            raise ValueError("Token file must contain exactly one JWT")
        for attempt in range(3):
            self._wait_for_slot()
            try:
                response = self.session.request(
                    method, self.settings.base_url + path,
                    params={"game_id": self.settings.game_id} if method == "GET" and game_api else None,
                    json=payload if method != "GET" else None,
                    headers={"Authorization": ("Bearer " if game_api else "") + token,
                             "Accept": "application/json"},
                    timeout=(min(5, self.settings.timeout_seconds), self.settings.timeout_seconds),
                    allow_redirects=False)
            except requests.RequestException:
                # A timed-out POST may already have committed: never retry it blindly.
                raise APIError(0, "Connection failed/timed out. For POST, read state/history before retrying.") from None
            if method != "GET" or response.status_code != 429 or attempt == 2:
                break
            try:
                delay = float(getattr(response, "headers", {}).get("Retry-After", 1))
            except ValueError:
                delay = 1
            time.sleep(max(1, min(delay, 3)))
        if not 200 <= response.status_code < 300:
            raise APIError(response.status_code, response.text[:1500].replace(token, "[REDACTED]"))
        try:
            return response.json()
        except ValueError:
            raise APIError(response.status_code, "Server did not return JSON") from None

    def get(self, resource: str):
        return self.request("GET", "/api/game/" + resource)

    def manager_get(self, resource: str):
        """Read the competition manager service (questions, matches and team names); GET only."""
        return self.request("GET", "/manager/api/" + resource, game_api=False)

    def select(self, kinds: list[int]):
        return self.request("POST", "/api/game/agent-types",
                            {"game_id": self.settings.game_id, "types": kinds})

    def submit(self, day: int, actions: list[list[int]], mode: str):
        paths = {"practice": "practice/actions", "competitive": "competitive/actions", "live": "actions"}
        if mode not in paths:
            raise ValueError("Unknown play mode")
        result = self.request("POST", "/api/game/" + paths[mode],
                              {"game_id": self.settings.game_id, "day": day, "actions": actions})
        if isinstance(result, dict) and (result.get("valid") is False or result.get("accepted") is False
                                         or result.get("ok") is False or result.get("success") is False):
            raise APIError(200, "Server rejected the submitted plan: " + json.dumps(result))
        return result

    def reset_practice(self):
        return self.request("POST", "/api/game/practice/reset", {"game_id": self.settings.game_id})
