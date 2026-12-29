"""Shared pieces of the arbiter (trọng tài): run one solver (ALNS or HEXA4U) on a client payload, locally or on the
second machine's worker.

A solver is run exactly the way the client runs it: the client's JSON payload on stdin, `--time SECONDS`, and every
JSON line on stdout with "actions" (a day) or "types" (vehicle selection) is a candidate; the newest one counts.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRODUCT = HERE.parent
ALNS_ADAPTER = PRODUCT / "solution" / "bin" / "hexudon_m2"
HEXA_DIR = Path(os.environ.get("TT_HEXA_DIR") or PRODUCT / "HEXA_4U")
HEXA_HOST = HEXA_DIR / "hexa4u" / "host_solver.py"
GRACE = 0.6          # a solver still running this long past its seconds is killed
SOLVERS = ("alns", "hexa")


def log(msg: str) -> None:
    print(f"[TT] {msg}", file=sys.stderr, flush=True)


def cpu_threads() -> int:
    return int(os.environ.get("TT_THREADS") or os.cpu_count() or 4)


def m2_state_name(game_id) -> str:
    """The folder name hexudon_m2 uses for a game (same rule as the adapter)."""
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(game_id or "game"))[:180]


def run_local(kind: str, payload: dict, seconds: float, threads: int, state_dir: str | Path,
              players: int = 0, on_line=None) -> dict:
    """Run one solver here. payload: the client's payload; a day payload gets deadline_epoch = now + seconds.
    Returns {"value": newest actions/types or None, "elapsed", "lines", "err"}."""
    t0 = time.time()
    payload = json.loads(json.dumps(payload))   # private copy
    resp = payload.setdefault("responses", {})
    day = (resp.get("day") or {}).get("data")
    selecting = payload.get("phase") == "select" or not (isinstance(day, dict) and day.get("agents"))
    key = "types" if selecting else "actions"
    if not selecting:
        day["deadline_epoch"] = t0 + seconds
    else:
        payload["selection_seconds"] = seconds
    env = dict(os.environ)
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    if kind == "alns":
        cmd = [sys.executable, str(ALNS_ADAPTER), "--time", f"{seconds:.3f}"]
        env["M2_STATE_DIR"] = str(state_dir)
        env["M2_THREADS"] = str(threads)
    elif kind == "hexa":
        cmd = [sys.executable, str(HEXA_HOST), "--time", f"{seconds:.3f}", "--threads", str(threads)]
        if players:
            cmd += ["--players", str(players)]
        env["HEXA_HOST_STATE"] = str(state_dir)
    else:
        raise ValueError(kind)
    out = {"value": None, "lines": 0, "err": ""}
    tail: list[str] = []
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            bufsize=1, env=env, start_new_session=True)

    def feed():
        try:
            proc.stdin.write(json.dumps(payload))
            proc.stdin.close()
        except OSError:
            pass

    def read_out():
        for raw in proc.stdout:
            line = raw.strip()
            if not line.startswith("{"):
                continue
            try:
                v = json.loads(line).get(key)
            except ValueError:
                continue
            if isinstance(v, list) and v:
                out["value"] = v
                out["lines"] += 1
                if on_line:
                    on_line(v)

    def read_err():
        for raw in proc.stderr:
            tail.append(raw.rstrip())
            del tail[:-4]

    ths = [threading.Thread(target=f, daemon=True) for f in (feed, read_out, read_err)]
    for th in ths:
        th.start()
    try:
        proc.wait(timeout=max(0.1, seconds + GRACE))
    except subprocess.TimeoutExpired:
        out["err"] = "killed"
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        proc.wait()
    for th in ths[1:]:
        th.join(timeout=0.5)
    if proc.returncode and not out["err"]:
        out["err"] = f"exit {proc.returncode}"
    if out["value"] is None and tail:
        out["err"] = (out["err"] + " | " if out["err"] else "") + tail[-1][:200]
    out["elapsed"] = round(time.time() - t0, 3)
    return out


def run_jobs_local(jobs: list[dict]) -> list[dict]:
    """Jobs at the same time, each {"kind", "payload", "seconds", "threads", "state", "players"}."""
    res: list[dict] = [{} for _ in jobs]

    def one(i, j):
        try:
            res[i] = run_local(j["kind"], j["payload"], j["seconds"], j["threads"], j["state"], j.get("players", 0))
        except Exception as exc:   # one broken job must never cost the others
            res[i] = {"value": None, "err": f"{type(exc).__name__}: {exc}", "elapsed": 0}

    ths = [threading.Thread(target=one, args=(i, j), daemon=True) for i, j in enumerate(jobs)]
    for th in ths:
        th.start()
    for th in ths:
        th.join()
    return res


# ---------------------------------------------------------------- second machine (worker) client

def worker_conf() -> tuple[str, str] | None:
    """`may2.txt` next to the product (or TT_WORKER="URL KEY"): the worker's URL and key. None: no second machine."""
    text = os.environ.get("TT_WORKER")
    if text is None:
        f = PRODUCT / "may2.txt"
        if not f.is_file():
            return None
        text = next((ln.strip() for ln in f.read_text().splitlines() if ln.strip() and not ln.strip().startswith("#")),
                    "")
    parts = text.split()
    if not parts:
        return None
    return parts[0].rstrip("/"), (parts[1] if len(parts) > 1 else "")


def worker_call(conf, path: str, body: dict | None, timeout: float) -> dict:
    url, key = conf
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url + path, data=data, method="POST" if data is not None else "GET",
                                 headers={"Content-Type": "application/json", "X-TT-Key": key})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def worker_jobs(conf, jobs: list[dict], wall: float) -> list[dict]:
    """Run jobs on the worker (at the same time there); `state` is a name the worker keeps under its own folder."""
    try:
        return worker_call(conf, "/run", {"jobs": jobs}, timeout=wall + 3.0)["results"]
    except Exception as exc:
        return [{"value": None, "err": f"worker: {type(exc).__name__}: {exc}", "elapsed": 0} for _ in jobs]
