#!/usr/bin/env python3
"""Máy 2 của trọng tài: chạy HEXA4U (hoặc ALNS) theo yêu cầu của máy 1 qua HTTP.

    python3 trongtai/worker.py                 # nghe 0.0.0.0:8765, in dòng cần chép vào may2.txt của máy 1
    python3 trongtai/worker.py --port 9000

Chỉ chạy được hai solver có sẵn trong gói (không chạy lệnh tùy ý). Mọi yêu cầu phải có khóa X-TT-Key (sinh một lần,
lưu ở trongtai/worker_key.txt).
"""
from __future__ import annotations

import argparse
import json
import re
import secrets
import socket
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tt_core  # noqa: E402

HERE = Path(__file__).resolve().parent
STATE = HERE / "state_worker"
KEY_FILE = HERE / "worker_key.txt"
SAFE = re.compile(r"^[A-Za-z0-9_.\-/]{1,200}$")


def threads_of(share) -> int:
    try:
        share = float(share)
    except (TypeError, ValueError):
        share = 1.0
    return max(1, int(tt_core.cpu_threads() * min(1.0, max(0.05, share))))


class Handler(BaseHTTPRequestHandler):
    key = ""

    def log_message(self, fmt, *args):   # quiet; the job log below is enough
        pass

    def _reply(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorised(self) -> bool:
        if self.headers.get("X-TT-Key", "") != self.key:
            self._reply(403, {"error": "wrong key"})
            return False
        return True

    def do_GET(self):
        if not self._authorised():
            return
        if self.path.startswith("/ping"):
            core = tt_core.HEXA_DIR / "hexa4u" / "bin" / "hexa4u"
            self._reply(200, {"ok": True, "threads": tt_core.cpu_threads(), "hexa_core": core.is_file(),
                              "time": time.time()})
        else:
            self._reply(404, {"error": "not found"})

    def do_POST(self):
        if not self._authorised():
            return
        if not self.path.startswith("/run"):
            self._reply(404, {"error": "not found"})
            return
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
            jobs = []
            for j in body["jobs"]:
                if j["kind"] not in tt_core.SOLVERS or not SAFE.match(j["state"]) or ".." in j["state"]:
                    raise ValueError("bad job")
                jobs.append({"kind": j["kind"], "payload": j["payload"], "seconds": float(j["seconds"]),
                             "threads": threads_of(j.get("share", 1.0)), "state": STATE / j["state"],
                             "players": int(j.get("players") or 0)})
        except Exception as exc:
            self._reply(400, {"error": f"{type(exc).__name__}: {exc}"})
            return
        t0 = time.time()
        res = tt_core.run_jobs_local(jobs)
        print(time.strftime("%H:%M:%S"), "jobs", [(j["kind"], j["state"].name, round(j["seconds"], 1)) for j in jobs],
              "->", [(r.get("elapsed"), "ok" if r.get("value") else r.get("err")) for r in res],
              f"{time.time() - t0:.1f}s", flush=True)
        self._reply(200, {"results": res})


def lan_ips() -> list[str]:
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return sorted(i for i in ips if not i.startswith("127."))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--listen", default="0.0.0.0")
    a = ap.parse_args()
    if not KEY_FILE.is_file():
        KEY_FILE.write_text(secrets.token_hex(8) + "\n")
    Handler.key = KEY_FILE.read_text().strip()
    STATE.mkdir(exist_ok=True)
    core = tt_core.HEXA_DIR / "hexa4u" / "bin" / "hexa4u"
    print(f"Máy 2 (worker) nghe {a.listen}:{a.port}, {tt_core.cpu_threads()} luồng, lõi HEXA4U: "
          f"{'có' if core.is_file() else 'CHƯA CÓ (chạy ./build_hexa.sh)'}")
    print("Chép MỘT dòng sau vào hexudon-tt/may2.txt trên máy 1 (IP là IP LAN của máy này):")
    for ip in lan_ips() or ["<IP-máy-2>"]:
        print(f"    http://{ip}:{a.port} {Handler.key}")
    print("Ctrl+C để dừng.", flush=True)
    ThreadingHTTPServer((a.listen, a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
