"""Bounded HTTP transport for the portable HEXUDON CLI.

Requests runs in a spawned child process.  This is deliberate: Requests' socket
timeouts alone do not bound DNS lookup or a slow-drip response.  The parent owns
the monotonic deadline and terminates and reaps the child before returning.
"""

from __future__ import annotations

import contextlib
import email.utils
import json
import math
import multiprocessing
import random
import re
import threading
import time
from datetime import datetime, timezone
from urllib.parse import unquote, urljoin, urlsplit

from .contracts import canonical_url, sanitize, strict_loads
from .errors import CliError


MAX_RESPONSE_BYTES = 16 * 1024 * 1024
_CHUNK_BYTES = 64 * 1024
_TRANSIENT_STATUS = {408, 429, 502, 503, 504}
_SAFE_RESPONSE_HEADERS = {"content-type", "date", "retry-after"}


class Budget:
    """One monotonic deadline shared by a complete CLI operation."""

    def __init__(self, seconds=20, *, cancel_file=None):
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
            raise CliError("INVALID_TIMEOUT", "Timeout must be a finite number of seconds", 2)
        seconds = float(seconds)
        if not math.isfinite(seconds) or seconds <= 0 or seconds > 300:
            raise CliError("INVALID_TIMEOUT", "Timeout must be greater than 0 and at most 300 seconds", 2)
        self.seconds = seconds
        self._deadline = time.monotonic() + seconds
        self.cancel_file = cancel_file
        self._pause_depth = 0
        self._pause_started = None

    def remaining(self):
        now = self._pause_started if self._pause_depth else time.monotonic()
        return max(0.0, self._deadline - now)

    def check(self):
        if self.cancel_file is not None:
            try:
                if self.cancel_file.exists():
                    raise CliError("CANCELED", "The operation was canceled", 130)
            except OSError:
                raise CliError("CANCEL_FILE_ERROR", "The cancellation file could not be checked", 8)
        if self.remaining() <= 0:
            raise CliError("TIMEOUT", "The operation time budget expired", 5)
        return self.remaining()

    @contextlib.contextmanager
    def pause(self):
        """Exclude human wait time from this local work budget.

        Server deadlines are independent wall-clock constraints and are not
        changed by this context manager.
        """
        if self._pause_depth == 0:
            self._pause_started = time.monotonic()
        self._pause_depth += 1
        try:
            yield self
        finally:
            self._pause_depth -= 1
            if self._pause_depth == 0:
                ended = time.monotonic()
                paused_for = max(0.0, ended - self._pause_started)
                self._deadline += paused_for
                self._pause_started = None


def _worker_request(send_conn, parent_liveness_conn, request):
    """Run exactly one HTTP request and stream its decoded body to the parent."""
    try:
        import requests
    except Exception:
        send_conn.send(("error", "dependency"))
        send_conn.close()
        return

    session = requests.Session()
    session.trust_env = False
    parent_gone = threading.Event()
    monitor_stop = threading.Event()

    # Check synchronously before starting the monitor thread. A closed grant
    # channel at process startup must never race the first network call.
    try:
        if parent_liveness_conn.poll(0):
            try:
                parent_liveness_conn.recv_bytes()
            except EOFError:
                parent_gone.set()
    except (EOFError, OSError):
        parent_gone.set()

    def monitor_parent():
        while not monitor_stop.wait(0.05):
            try:
                if parent_liveness_conn.poll():
                    # The parent never writes to this one-way pipe. A readable
                    # pipe therefore means the parent end was closed.
                    try:
                        parent_liveness_conn.recv_bytes()
                    except EOFError:
                        parent_gone.set()
                        session.close()
                        return
            except (EOFError, OSError):
                parent_gone.set()
                session.close()
                return

    monitor = threading.Thread(target=monitor_parent, name="hexudon-parent-watch", daemon=True)
    try:
        if parent_gone.is_set():
            send_conn.send(("error", "parent_gone"))
            return
        monitor.start()
        proxy = request.get("proxy")
        if proxy:
            session.proxies = {"http": proxy, "https": proxy}
        response = session.request(
            request["method"],
            request["url"],
            params=request.get("params"),
            data=request.get("body_bytes"),
            headers=request["headers"],
            timeout=(request["socket_timeout"], request["socket_timeout"]),
            verify=request.get("verify", True),
            allow_redirects=False,
            stream=True,
        )
        if parent_gone.is_set():
            response.close()
            return
        headers = {
            key.lower(): str(value)[:512]
            for key, value in response.headers.items()
            if key.lower() in _SAFE_RESPONSE_HEADERS
        }
        send_conn.send(("meta", int(response.status_code), headers))
        total = 0
        for chunk in response.iter_content(chunk_size=_CHUNK_BYTES):
            if parent_gone.is_set():
                response.close()
                return
            if not chunk:
                continue
            total += len(chunk)  # iter_content yields content after decompression.
            if total > MAX_RESPONSE_BYTES:
                send_conn.send(("too_large",))
                response.close()
                return
            send_conn.send(("chunk", chunk))
        send_conn.send(("end",))
        response.close()
    except requests.exceptions.SSLError:
        try:
            send_conn.send(("error", "tls"))
        except (BrokenPipeError, EOFError, OSError):
            pass
    except requests.exceptions.ProxyError:
        try:
            send_conn.send(("error", "proxy"))
        except (BrokenPipeError, EOFError, OSError):
            pass
    except requests.exceptions.Timeout:
        try:
            send_conn.send(("error", "timeout"))
        except (BrokenPipeError, EOFError, OSError):
            pass
    except requests.exceptions.ConnectionError:
        try:
            send_conn.send(("error", "connection"))
        except (BrokenPipeError, EOFError, OSError):
            pass
    except Exception:
        # Never serialize exception text: it can contain a URL, header, or token.
        try:
            send_conn.send(("error", "request"))
        except (BrokenPipeError, EOFError, OSError):
            pass
    finally:
        monitor_stop.set()
        if monitor.ident is not None:
            monitor.join(timeout=0.2)
        try:
            parent_liveness_conn.close()
        except OSError:
            pass
        try:
            session.close()
        finally:
            send_conn.close()


def _build_url(base_url, path):
    if not isinstance(path, str) or not path.startswith("/"):
        raise CliError("INVALID_REQUEST", "Request path must be an absolute API path", 2)
    if any(ord(char) < 32 or ord(char) == 127 or char == "\\" for char in path):
        raise CliError("INVALID_REQUEST", "Request path contains invalid characters", 2)
    parsed = urlsplit(path)
    if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
        raise CliError("INVALID_REQUEST", "Request path cannot change the service target", 2)
    decoded_path = unquote(parsed.path)
    if re.search(r"%(?:2f|5c)", parsed.path, re.I) or any(part in {".", ".."} for part in decoded_path.split("/")):
        raise CliError("INVALID_REQUEST", "Request path contains traversal or encoded separators", 2)
    try:
        safe_base = canonical_url(base_url)
    except CliError as exc:
        raise CliError("INVALID_REQUEST", "Configured service URL is invalid", 2) from exc
    return urljoin(safe_base.rstrip("/") + "/", path.lstrip("/"))


def _retry_after_seconds(value):
    if not value:
        return None
    try:
        delay = float(value.strip())
        if math.isfinite(delay) and delay >= 0:
            return delay
    except (TypeError, ValueError):
        pass
    try:
        parsed = email.utils.parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return max(0.0, (parsed - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


def _decode_body(raw):
    if not raw:
        return None, False
    try:
        return strict_loads(raw.decode("utf-8-sig")), True
    except CliError:
        # Transport preserves the response status but does not expose raw server
        # text to command renderers. Adapters can treat None as unrecognized.
        return None, False
    except UnicodeError:
        return None, False


class Client:
    """HTTP client with a single shared budget and explicit transport settings."""

    def __init__(self, context, token, budget):
        if not isinstance(context, dict):
            raise CliError("INVALID_CONTEXT", "Transport context must be an object", 2)
        if not isinstance(budget, Budget):
            raise CliError("INVALID_BUDGET", "Transport requires a Budget instance", 2)
        self.context = dict(context)
        self.token = token
        self.budget = budget

    def _spawn_once(self, method, url, params, body, body_bytes):
        try:
            remaining = self.budget.check()
        except CliError as exc:
            if method == "POST":
                raise CliError(exc.code, exc.message, exc.exit_code, exc.details, "not_sent") from exc
            raise
        token = self.token
        # request() rejects every unauthenticated path except the exact public
        # host-info endpoint before this worker is reached.
        public_host_info = token is None and method == "GET"
        if (not isinstance(token, str) or not token) and not public_host_info:
            raise CliError("CREDENTIAL_REQUIRED", "A credential is required for this request", 2,
                           operation_status="not_sent" if method == "POST" else None)
        if isinstance(token, str) and any(ord(char) < 32 or ord(char) == 127 for char in token):
            raise CliError("INVALID_CREDENTIAL", "Credential contains invalid header characters", 2,
                           operation_status="not_sent" if method == "POST" else None)
        headers = {"Accept": "application/json"}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        request = {
            "method": method,
            "url": url,
            "params": params,
            "body_bytes": body_bytes,
            "headers": headers,
            "socket_timeout": max(0.05, min(remaining, 5.0)),
            "verify": self.context.get("ca_file") or True,
            "proxy": self.context.get("proxy"),
        }
        if body is not None:
            request["headers"]["Content-Type"] = "application/json"
        recv_conn = send_conn = parent_liveness_recv = parent_liveness_send = process = None
        try:
            mp = multiprocessing.get_context("spawn")
            recv_conn, send_conn = mp.Pipe(duplex=False)
            parent_liveness_recv, parent_liveness_send = mp.Pipe(duplex=False)
            process = mp.Process(target=_worker_request,
                                 args=(send_conn, parent_liveness_recv, request), daemon=False)
            process.start()
            send_conn.close()
            parent_liveness_recv.close()
        except Exception as exc:
            child_may_run = process is not None and process.pid is not None
            for conn in (send_conn, parent_liveness_recv, parent_liveness_send, recv_conn):
                try:
                    if conn is not None:
                        conn.close()
                except OSError:
                    pass
            if child_may_run:
                try:
                    if process.is_alive():
                        process.terminate()
                    process.join()
                    if process.is_alive() and hasattr(process, "kill"):
                        process.kill()
                        process.join()
                    process.close()
                except Exception:
                    pass
            if child_may_run and method == "POST":
                raise CliError("MUTATION_UNKNOWN", "The request outcome is unknown after worker startup", 7,
                               operation_status="unknown") from exc
            raise CliError("TRANSPORT_START_FAILED", "Could not start bounded request worker", 8,
                           operation_status="not_sent" if method == "POST" else None) from exc

        status = None
        headers = {}
        raw = bytearray()
        worker_error = None
        too_large = False
        complete = False
        try:
            while not complete:
                remaining = self.budget.remaining()
                if remaining <= 0:
                    worker_error = "timeout"
                    break
                try:
                    self.budget.check()
                except CliError as exc:
                    if exc.code not in {"CANCELED", "CANCEL_FILE_ERROR", "TIMEOUT"}:
                        raise
                    recv_conn.close()
                    worker_error = {"CANCELED": "canceled", "CANCEL_FILE_ERROR": "cancel_file_error",
                                    "TIMEOUT": "timeout"}[exc.code]
                    break
                if not recv_conn.poll(min(remaining, 0.05)):
                    continue
                try:
                    message = recv_conn.recv()
                except (EOFError, OSError):
                    worker_error = "worker_exit"
                    break
                kind = message[0]
                if kind == "meta":
                    status, headers = message[1], message[2]
                elif kind == "chunk":
                    raw.extend(message[1])
                    if len(raw) > MAX_RESPONSE_BYTES:
                        too_large = True
                        break
                elif kind == "too_large":
                    too_large = True
                    break
                elif kind == "error":
                    worker_error = message[1]
                    break
                elif kind == "end":
                    complete = True
                else:
                    worker_error = "worker_protocol"
                    break
        finally:
            recv_conn.close()
            # A complete response can be returned only after the worker is gone.
            # If it is still alive, stop it; the parent never leaves a request
            # thread/process running after reporting a result.
            try:
                parent_liveness_send.close()
            except (OSError, AttributeError):
                pass
            if process.is_alive():
                process.join(timeout=0.1)
                if process.is_alive() and hasattr(process, "kill"):
                    process.kill()
                elif process.is_alive():
                    process.terminate()
            process.join()
            process.close()

        if too_large:
            if method == "POST":
                raise CliError("MUTATION_UNKNOWN", "The response exceeded the 16 MiB limit after dispatch", 7,
                               operation_status="unknown")
            raise CliError("RESPONSE_TOO_LARGE", "The response exceeded the 16 MiB decompressed limit", 6)
        if worker_error:
            if worker_error == "canceled" and method == "POST":
                raise CliError("MUTATION_UNKNOWN", "The request outcome is unknown after cancellation", 7,
                               operation_status="unknown")
            if worker_error == "canceled":
                raise CliError("CANCELED", "The operation was canceled", 130)
            if worker_error == "cancel_file_error":
                if method == "POST":
                    raise CliError("MUTATION_UNKNOWN", "The request outcome is unknown after cancellation-file failure", 7,
                                   operation_status="unknown")
                raise CliError("CANCEL_FILE_ERROR", "The cancellation file could not be checked", 8)
            if worker_error == "dependency":
                raise CliError("TRANSPORT_DEPENDENCY_MISSING", "The Requests HTTP dependency is unavailable", 8,
                               operation_status="not_sent" if method == "POST" else None)
            if method == "POST":
                raise CliError("MUTATION_UNKNOWN", "The request outcome is unknown after dispatch", 7,
                               operation_status="unknown")
            return None, None, {}, worker_error, False
        if status is None or not complete:
            if method == "POST":
                raise CliError("MUTATION_UNKNOWN", "The request outcome is unknown after dispatch", 7,
                               operation_status="unknown")
            return None, None, {}, "worker_protocol", False
        data, valid_json = _decode_body(bytes(raw))
        return status, data, headers, None, valid_json

    def request(self, method, path, params=None, body=None):
        if not isinstance(method, str) or method.upper() not in {"GET", "POST"}:
            raise CliError("INVALID_REQUEST", "Only GET and POST requests are supported", 2)
        method = method.upper()
        try:
            self.budget.check()
        except CliError as exc:
            if method == "POST":
                raise CliError(exc.code, exc.message, exc.exit_code, exc.details, "not_sent") from exc
            raise
        try:
            url = _build_url(self.context.get("base_url"), path)
        except CliError as exc:
            if method == "POST":
                raise CliError(exc.code, exc.message, exc.exit_code, exc.details, "not_sent") from exc
            raise
        if params is not None and not isinstance(params, (dict, list, tuple)):
            raise CliError("INVALID_REQUEST", "Query parameters must be an object or sequence", 2,
                           operation_status="not_sent" if method == "POST" else None)
        if self.token is None and not (method == "GET" and path == "/_host/v1/info"):
            raise CliError("CREDENTIAL_REQUIRED", "Unauthenticated requests are limited to public host info", 2,
                           operation_status="not_sent" if method == "POST" else None)
        body_bytes = None
        if body is not None:
            try:
                body_bytes = json.dumps(body, ensure_ascii=False, sort_keys=True, allow_nan=False,
                                        separators=(",", ":")).encode("utf-8")
            except (TypeError, ValueError) as exc:
                raise CliError("INVALID_REQUEST", "Request body is not valid JSON data", 2,
                               operation_status="not_sent" if method == "POST" else None) from exc
            if len(body_bytes) > MAX_RESPONSE_BYTES:
                raise CliError("REQUEST_TOO_LARGE", "Request body exceeds the 16 MiB limit", 2,
                               operation_status="not_sent" if method == "POST" else None)
        try:
            self.budget.check()
        except CliError as exc:
            if method == "POST":
                raise CliError(exc.code, exc.message, exc.exit_code, exc.details, "not_sent") from exc
            raise

        attempts = 1 if method == "POST" else 2
        last_status = None
        last_data = None
        last_headers = {}
        last_body_valid_json = False
        for attempt in range(attempts):
            status, data, headers, transport_error, body_valid_json = self._spawn_once(
                method, url, params, body, body_bytes
            )
            if transport_error:
                retryable = method == "GET" and attempt == 0 and transport_error in {"timeout", "connection"}
                if retryable and self.budget.remaining() > 0.05:
                    delay = min(random.uniform(0.05, 0.2), self.budget.remaining())
                    if delay > 0:
                        time.sleep(delay)
                    continue
                if method == "POST":
                    raise CliError("MUTATION_UNKNOWN", "The request outcome is unknown after dispatch", 7,
                                   operation_status="unknown")
                code = "REQUEST_TIMEOUT" if transport_error == "timeout" else "NETWORK_UNAVAILABLE"
                raise CliError(code, "The service could not be reached within the operation budget", 5,
                               {"reason": transport_error})

            last_status, last_data, last_headers = status, data, headers
            last_body_valid_json = body_valid_json
            if method != "GET" or status not in _TRANSIENT_STATUS or attempt + 1 >= attempts:
                return {"status": status, "data": sanitize(data, (self.token,)),
                        "headers": sanitize(headers, (self.token,)),
                        "body_valid_json": body_valid_json}

            retry_after = _retry_after_seconds(headers.get("retry-after"))
            delay = retry_after if retry_after is not None else random.uniform(0.05, 0.2)
            remaining = self.budget.remaining()
            if delay >= remaining or remaining <= 0:
                return {"status": last_status, "data": sanitize(last_data, (self.token,)),
                        "headers": sanitize(last_headers, (self.token,)),
                        "body_valid_json": body_valid_json}
            if delay > 0:
                time.sleep(delay)
        return {"status": last_status, "data": sanitize(last_data, (self.token,)),
                "headers": sanitize(last_headers, (self.token,)),
                "body_valid_json": last_body_valid_json}
