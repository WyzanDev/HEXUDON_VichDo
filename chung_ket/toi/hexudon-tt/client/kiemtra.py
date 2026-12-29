#!/usr/bin/env python3
"""Kiểm tra trước khi thi: URL, token, API có đúng dạng BTC, mạng, đồng hồ, solver, máy (08/12/2026).

  ./kiemtra            kiểm tra chung (url.txt, token.txt)
  ./kiemtra 14         thêm: match 14 có mấy câu, từng câu đọc được đề/trạng thái/kết quả không
  ./kiemtra 14 --url http://192.168.50.1:8000   thử URL khác trước khi sửa url.txt

Chỉ ĐỌC. Lần thử route nộp bài gửi body rỗng {} — BTC từ chối ngay (422 thiếu game_id), không ghi gì.
Mã thoát: 0 = không có lỗi ❌, 1 = có lỗi.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import socket
import ssl
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UA = "hexudon-pvp-client/2026.12"
FAILS: list[str] = []
WARNS: list[str] = []
# Các URL hay gặp: site BTC, LAN thi thử, máy này.
CANDIDATES = ["https://hexudon.hairbui76.id.vn", "http://192.168.50.1:8000", "http://192.168.50.1:8100",
              "http://127.0.0.1:8000", "http://127.0.0.1:8100"]
# Trường client/solver cần trong /api/game/config và /board, /state, /day, /result (dạng BTC đo 08/12).
NEED = {
    "config": ["daySeconds", "daySteps", "map", "spots", "agents", "fuelLimits", "players", "agent_selection_time_limit"],
    "board": ["is_practice", "daySeconds", "daySteps", "map", "spots"],
    "state": ["status", "day", "day_deadline_in", "selection_deadline_in", "teams", "road_condition"],
    "result": ["ranking", "detail"],
}


def ok(msg):
    print(f"  ✅ {msg}")


def warn(msg):
    WARNS.append(msg)
    print(f"  ⚠️  {msg}")


def fail(msg):
    FAILS.append(msg)
    print(f"  ❌ {msg}")


def info(msg):
    print(f"     {msg}")


def section(title):
    print(f"\n▶ {title}")


NEXT = [0.0]
GAP = 0.35  # BTC: ~5 lần đọc/giây/đội, tính chung với client và ./xem; kiểm tra đi chậm để không giành lượt
RATE_LIMITED = [0]


def http(url, *, auth=None, method="GET", body=None, ua=UA, timeout=10.0, _retry=True):
    """(mã HTTP, thân đã parse JSON hoặc text, headers, giây). Mã 0 = không kết nối được. 429 -> chờ rồi thử lại."""
    wait = NEXT[0] - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    NEXT[0] = time.monotonic() + GAP
    headers = {"User-Agent": ua}
    if auth:
        headers["Authorization"] = auth
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw, code, hdr = resp.read(), resp.status, dict(resp.headers)
    except urllib.error.HTTPError as ex:
        raw, code, hdr = ex.read(), ex.code, dict(ex.headers)
    except Exception as ex:  # noqa: BLE001
        return 0, str(ex), {}, time.monotonic() - t0
    dt = time.monotonic() - t0
    if code == 429 and _retry:
        RATE_LIMITED[0] += 1
        found = re.search(r"retry in (\d+(?:\.\d+)?)\s*s", raw.decode("utf-8", "replace"))
        ra = next((v for k, v in hdr.items() if k.lower() == "retry-after"), None)  # BTC: chờ theo Retry-After
        try:
            wait = min(30.0, max(0.0, float(ra)))
        except (TypeError, ValueError):
            wait = float(found.group(1)) if found else 1.0
        time.sleep(wait + 0.2)
        return http(url, auth=auth, method=method, body=body, ua=ua, timeout=timeout, _retry=False)
    try:
        return code, json.loads(raw), hdr, dt
    except ValueError:
        return code, raw.decode("utf-8", "replace")[:200], hdr, dt


def read_url(arg_url):
    section("URL server")
    if arg_url:
        info(f"dùng --url {arg_url} (url.txt không bị sửa)")
        return arg_url.strip().rstrip("/")
    f = ROOT / "url.txt"
    if not f.is_file():
        fail(f"thiếu {f}: tạo file, dòng đầu là địa chỉ server (vd https://hexudon.hairbui76.id.vn)")
        return None
    lines = [ln.strip() for ln in f.read_text().splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if not lines:
        fail("url.txt rỗng")
        return None
    url = lines[0]
    if len(lines) > 1:
        warn(f"url.txt có {len(lines)} dòng; client chỉ dùng dòng đầu: {url}")
    p = urllib.parse.urlparse(url)
    if p.scheme not in ("http", "https") or not p.netloc:
        fail(f"URL sai dạng: {url!r} (cần http://... hoặc https://...)")
        return None
    if p.path not in ("", "/") or p.query:
        warn(f"URL có thêm đường dẫn {p.path!r}; client sẽ ghép /api/... sau nó. Thường chỉ cần scheme://host[:port]")
    if url.endswith("/"):
        info("bỏ dấu / cuối (client cũng tự bỏ)")
    ok(f"url.txt: {url}")
    return url.rstrip("/")


def check_network(url):
    section("Kết nối mạng")
    p = urllib.parse.urlparse(url)
    host, port = p.hostname, p.port or (443 if p.scheme == "https" else 80)
    for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        if os.environ.get(k):
            warn(f"biến proxy {k} đang đặt: mọi yêu cầu đi qua proxy (no_proxy={os.environ.get('no_proxy', '')!r})")
    try:
        addrs = sorted({a[4][0] for a in socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)})
        ok(f"phân giải {host} -> {', '.join(addrs)}")
    except OSError as ex:
        fail(f"không phân giải được tên {host}: {ex} (sai tên miền, hoặc mất mạng/DNS)")
        return False
    try:
        t0 = time.monotonic()
        with socket.create_connection((host, port), timeout=5):
            pass
        ok(f"mở được TCP {host}:{port} ({(time.monotonic() - t0) * 1000:.0f} ms)")
    except OSError as ex:
        fail(f"không kết nối được {host}:{port}: {ex} (server tắt, sai cổng, hoặc tường lửa)")
        return False
    if p.scheme == "https":
        try:
            ctx = ssl.create_default_context()
            with socket.create_connection((host, port), timeout=5) as s, ctx.wrap_socket(s, server_hostname=host) as ss:
                cert = ss.getpeercert()
            left = (ssl.cert_time_to_seconds(cert["notAfter"]) - time.time()) / 86400
            (ok if left > 3 else warn)(f"chứng chỉ HTTPS hợp lệ, còn {left:.0f} ngày")
        except Exception as ex:  # noqa: BLE001
            fail(f"lỗi HTTPS: {ex}")
    return True


def read_token():
    section("Token")
    f = ROOT / "token.txt"
    if not f.is_file():
        fail(f"thiếu {f}: dán token của đội vào file này (một dòng)")
        return None, {}
    mode = f.stat().st_mode & 0o777
    if mode & 0o077:
        warn(f"token.txt quyền {oct(mode)}: người khác trên máy đọc được; chạy: chmod 600 {f}")
    text = f.read_text()
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        fail("token.txt rỗng")
        return None, {}
    if len(lines) > 1:
        warn(f"token.txt có {len(lines)} dòng; client lấy cả file đã cắt khoảng trắng hai đầu")
    tok = text.strip()
    if tok.lower().startswith("bearer "):
        warn("token có chữ 'Bearer ' ở đầu; client tự bỏ, nhưng nên xoá cho gọn")
        tok = tok[7:].strip()
    bad = sorted({c for c in tok if ord(c) > 126 or c.isspace()})
    if bad:
        fail(f"token có ký tự lạ {bad[:5]} (copy bị che •••• hoặc bị cắt)")
        return None, {}
    claims = {}
    try:
        part = tok.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except Exception:  # noqa: BLE001
        warn("token không phải JWT: không đọc được tên đội/hạn dùng (server vẫn có thể nhận)")
        return tok, {}
    info(f"đội: {claims.get('name')!r}, id: {claims.get('id')}, admin: {claims.get('is_admin')}")
    exp = claims.get("exp")
    if isinstance(exp, (int, float)):
        left = exp - time.time()
        when = time.strftime("%d/%m %H:%M", time.localtime(exp))
        if left <= 0:
            fail(f"token HẾT HẠN lúc {when}: lấy token mới từ BTC")
        elif left < 12 * 3600:
            warn(f"token còn {left / 3600:.1f} giờ (hết hạn {when}): lấy token mới trước khi thi")
        else:
            ok(f"token còn {left / 3600:.0f} giờ (hết hạn {when})")
    if not claims.get("name"):
        warn("token không có 'name': client sẽ hiện tên đội là 'team'")
    return tok, claims


def check_server(url, tok):
    """Server có trả lời như BTC không; trả về 'btc' / 'local' / None."""
    section("Server có đúng là BTC (hoặc server giả lập BTC)?")
    code, body, hdr, dt = http(f"{url}/manager/api/match", auth=tok)
    if code == 0:
        fail(f"không gọi được {url}/manager/api/match: {body}")
        return None, []
    if code == 403 and "1010" in str(body):
        fail("Cloudflare chặn (lỗi 1010) dù đã đặt User-Agent riêng")
        return None, []
    if code == 401:
        fail("server từ chối token (401) ở /manager/api/match: token sai/hết hạn, hoặc nhầm server")
        return None, []
    if code != 200 or not isinstance(body, dict) or not isinstance(body.get("data"), list):
        fail(f"/manager/api/match trả {code} {str(body)[:120]}: server này không có API danh sách match của BTC")
        return None, []
    matches = body["data"]
    ok(f"/manager/api/match: {len(matches)} match: " + ", ".join(f"{m.get('id')}={m.get('name')!r}" for m in matches))
    code_b, _, _, _ = http(f"{url}/manager/api/match", auth=f"Bearer {tok}")
    (ok if code_b == 401 else warn)(f"/manager/api với 'Bearer ' trả {code_b} (BTC: 401, chỉ nhận token trần)")
    code_u, body_u, hdr_u, _ = http(f"{url}/api/game/route-probe", auth=f"Bearer {tok}")
    fastapi = isinstance(body_u, dict) and body_u.get("detail") in ("Not Found", "Method Not Allowed")
    kind = "btc" if fastapi else "local"
    srv = hdr.get("Server") or hdr.get("server") or "?"
    info(f"route lạ trả {code_u} {str(body_u)[:60]} | header Server: {srv}")
    if kind == "btc":
        ok("dạng site BTC chính thức (FastAPI): client gửi vai trò 2 lần, BTC giữ lần cuối")
    else:
        warn("KHÔNG phải site BTC chính thức (server giả lập/host local): client chỉ gửi vai trò 1 lần")
    code_d, body_d, _, _ = http(f"{url}/manager/api/match", auth=tok, ua=f"Python-urllib/{sys.version_info[0]}.{sys.version_info[1]}")
    if code_d == 403:
        info("User-Agent mặc định của Python bị chặn (403) — client đã đặt User-Agent riêng nên không sao")
    return kind, matches


def check_clock(url, tok):
    section("Đồng hồ máy so với server")
    skews, rtts = [], []
    for _ in range(5):
        t_send = time.time()
        code, _, hdr, dt = http(f"{url}/manager/api/match", auth=tok)
        if code == 0:
            continue
        rtts.append(dt)
        date = hdr.get("Date") or hdr.get("date")
        if date:
            skews.append(t_send + dt / 2 - parsedate_to_datetime(date).timestamp())
    if rtts:
        p95 = sorted(rtts)[max(0, int(len(rtts) * 0.95) - 1)]
        msg = f"thời gian một yêu cầu: trung vị {statistics.median(rtts) * 1000:.0f} ms, lớn nhất {max(rtts) * 1000:.0f} ms"
        (ok if p95 < 0.8 else warn)(msg + ("" if p95 < 0.8 else " — mạng chậm: client tự chừa thêm thời gian, nộp bài sớm hơn"))
    if skews:
        s = statistics.median(skews)
        if abs(s) < 1.5:
            ok(f"lệch giờ so với server ≈ {s:+.1f} s (header Date chỉ chính xác ±1 s)")
        else:
            warn(f"máy lệch {s:+.1f} s so với server: client dùng đồng hồ đếm ngược của server nên vẫn đúng hạn, "
                 "nhưng nên đồng bộ giờ: sudo timedatectl set-ntp true")


def precise_skew(url, tok, gids):
    """Lệch giờ chính xác (± nửa thời gian một yêu cầu) từ một câu đang chạy: BTC /day gửi endsAt (giờ server),
    /state gửi day_deadline_in (số giây còn lại) -> giờ server lúc trả lời = endsAt - day_deadline_in."""
    auth = f"Bearer {tok}"
    for gid in gids:
        c1, day, _, _ = http(f"{url}/api/game/day?game_id={gid}", auth=auth)
        t0 = time.time()
        c2, st, _, dt = http(f"{url}/api/game/state?game_id={gid}", auth=auth)
        if c1 != 200 or c2 != 200 or not isinstance(day, dict) or not isinstance(st, dict):
            continue
        ends, left = day.get("endsAt"), st.get("day_deadline_in")
        if st.get("day") != day.get("day") or not isinstance(ends, (int, float)) or not isinstance(left, (int, float)) or left <= 0:
            continue
        skew = (t0 + dt / 2) - (ends - left)
        msg = f"lệch giờ đo chính xác ≈ {skew:+.2f} s (±{dt / 2:.2f} s), từ đồng hồ đếm ngược của câu đang chạy"
        (ok if abs(skew) < 1.0 else warn)(msg + ("" if abs(skew) < 1.0 else
                                                   " — đồng bộ giờ: sudo timedatectl set-ntp true"))
        return
    info("không có câu đang chạy để đo lệch giờ chính xác (cần một câu in_progress)")


def check_routes(url, tok):
    section("Các API client dùng có đúng như BTC không")
    # POST body rỗng: route có thật -> 422 thiếu game_id (không ghi gì); route không có -> 404/405.
    for path in ("/api/game/agent-types", "/api/game/actions", "/api/game/practice/actions"):
        code, body, _, _ = http(f"{url}{path}", auth=f"Bearer {tok}", method="POST", body={})
        if code in (400, 422) or (code in (404, 409) and isinstance(body, dict) and "game" in str(body).lower()):
            ok(f"POST {path}: có (thử body rỗng -> {code}, không ghi gì)")
        elif code == 401:
            fail(f"POST {path}: 401 — token không được nhận ở API thi")
        else:
            fail(f"POST {path}: {code} {str(body)[:80]} — route này có thể đã đổi tên/bị bỏ")


def check_match(url, tok, claims, matches, match_id):
    section(f"Match {match_id}")
    m = next((x for x in matches if str(x.get("id")) == str(match_id)), None)
    if not m:
        fail(f"token không thấy match {match_id} trong /manager/api/match (có: {[x.get('id') for x in matches]})")
        return
    ok(f"match {match_id}: {m.get('name')!r}, is_practice={m.get('is_practice')}, is_active={m.get('is_active')}")
    teams = m.get("teams")
    if isinstance(teams, list) and claims.get("id") is not None:
        mine = [t for t in teams if str(t.get("id")) == str(claims.get("id"))]
        if mine:
            ok(f"đội mình có trong danh sách {len(teams)} đội của match (id {claims.get('id')} = {mine[0].get('name')!r})")
        else:
            fail(f"đội id {claims.get('id')} KHÔNG có trong {len(teams)} đội của match {match_id}: nhầm token hoặc nhầm match")
    code, body, _, _ = http(f"{url}/manager/api/question", auth=tok)
    rows = body.get("data") if isinstance(body, dict) else None
    if code != 200 or not isinstance(rows, list):
        fail(f"/manager/api/question trả {code}: không lấy được danh sách câu")
        return
    qs = sorted([q for q in rows if str(q.get("match_id")) == str(match_id)],
                key=lambda q: (q.get("order") if isinstance(q.get("order"), (int, float)) else 1e9, str(q.get("name"))))
    if not qs:
        fail(f"match {match_id} không có câu nào")
        return
    ok(f"{len(qs)} câu: " + ", ".join(str(q.get("name")) for q in qs))
    running = []
    auth = f"Bearer {tok}"
    for q in qs:
        gid, name = q["id"], q.get("name")
        problems, notes = [], []
        for ep in ("config", "board", "state", "result"):
            code, body, _, _ = http(f"{url}/api/game/{ep}?game_id={gid}", auth=auth, timeout=15)
            data = body.get("data") if isinstance(body, dict) and isinstance(body.get("data"), dict) else body
            if code == 409 and ep in ("board",):
                notes.append(f"{ep}=409 (chưa mở)")
                continue
            if code != 200 or not isinstance(data, dict):
                problems.append(f"{ep}={code}")
                continue
            miss = [k for k in NEED[ep] if k not in data]
            if miss:
                problems.append(f"{ep} thiếu {miss}")
            if ep == "config":
                mp = data.get("map") or {}
                nd = len(data.get("daySteps") or [])
                if len(data.get("daySeconds") or []) != nd:
                    problems.append("daySeconds và daySteps khác độ dài")
                notes.append(f"{mp.get('width')}x{mp.get('height')}, {len(data.get('spots') or [])} quán, "
                             f"{len(data.get('agents') or [])} xe, {nd} ngày, {(data.get('daySeconds') or [0])[0]:.0f}s/ngày")
            if ep == "state":
                notes.insert(0, f"{data.get('status')} ngày {data.get('day')}")
                if data.get("status") == "in_progress":
                    running.append(gid)
        code, body, _, _ = http(f"{url}/api/game/day?game_id={gid}", auth=auth)
        if code not in (200, 409):
            problems.append(f"day={code}")
        line = f"{name}: " + "; ".join(notes)
        if problems:
            fail(line + " | LỖI: " + ", ".join(problems))
        else:
            ok(line)
    section("Lệch giờ đo chính xác")
    precise_skew(url, tok, running)


def check_m2():
    sol = ROOT / "solution" / "bin"
    for name in ("hexudon_m2", "m2_solve"):
        f = sol / name
        if not f.is_file():
            fail(f"thiếu {f}")
        elif not os.access(f, os.X_OK):
            fail(f"{f} không có quyền chạy: chmod +x {f}")
        else:
            ok(f"có {f.relative_to(ROOT)}")
    m2 = sol / "m2_solve"
    if m2.is_file() and os.access(m2, os.X_OK):
        try:
            r = subprocess.run([str(m2)], input="", capture_output=True, text=True, timeout=10)
            out = (r.stdout + r.stderr).strip().splitlines()
            ok(f"m2_solve chạy được (mã {r.returncode}): {out[0][:80] if out else 'không in gì'}")
        except Exception as ex:  # noqa: BLE001
            fail(f"m2_solve không chạy được: {ex} (thử: bash solution/build.sh)")


def check_external_solver(pick):
    """solver.txt trỏ tới solver ngoài (vd HEXA4U: .../hexa4u/hexa4u_host.sh)."""
    line = next((ln.strip() for ln in pick.read_text().splitlines() if ln.strip() and not ln.strip().startswith("#")), "")
    f = (ROOT / line) if line and not Path(line).is_absolute() else Path(line)
    if not line or not f.is_file():
        fail(f"solver.txt trỏ tới {f} nhưng không có file đó")
        return
    ok(f"solver (solver.txt): {f.relative_to(ROOT) if f.is_relative_to(ROOT) else f}")
    engine_dir = f.parent
    if engine_dir.name.startswith("hexa"):  # gói HEXA: lõi C++ biên dịch sẵn ở <engine>/bin/<engine>
        exe = engine_dir / "bin" / engine_dir.name
        if exe.is_file() and os.access(exe, os.X_OK):
            ok(f"lõi C++ đã biên dịch: {exe.relative_to(ROOT)}")
        elif shutil.which("g++"):
            warn(f"chưa có {exe.relative_to(ROOT)}: lần chạy đầu sẽ tự biên dịch (vài giây, ăn vào ngày 0). "
                 f"Biên dịch trước: bash {ROOT / 'build.sh'}")
        else:
            fail(f"chưa có {exe.name} và máy không có g++ để biên dịch")
        repo = engine_dir.parent
        r = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(repo)!r}); "
                            f"import hexa.host_solver"], capture_output=True, text=True, timeout=60)
        if r.returncode == 0:
            ok("mã Python của solver nạp được (hexa.host_solver)")
        else:
            fail("không nạp được hexa.host_solver: " + (r.stderr.strip().splitlines() or ["?"])[-1][:120])


def check_local():
    section("Máy và solver")
    v = sys.version_info
    (ok if v >= (3, 10) else fail)(f"Python {v.major}.{v.minor}.{v.micro}")
    pick = ROOT / "solver.txt"
    if pick.is_file():
        check_external_solver(pick)
    else:
        check_m2()
    n = os.cpu_count() or 1
    load = os.getloadavg()[0] if hasattr(os, "getloadavg") else 0.0
    threads = os.environ.get("M2_THREADS")
    info(f"{n} luồng CPU{f', M2_THREADS={threads}' if threads else ''}; tải 1 phút {load:.1f}")
    if load > n * 0.5:
        warn(f"máy đang bận (tải {load:.1f} / {n} luồng): tắt việc nặng khác trước khi thi")
    free = shutil.disk_usage(ROOT).free / 2**30
    (ok if free > 1 else warn)(f"đĩa trống {free:.1f} GB")
    state = ROOT / "solution" / "state"
    if state.is_dir():
        olds = [d for d in state.iterdir() if d.is_dir()]
        if olds:
            info(f"solution/state có {len(olds)} trận cũ (không ảnh hưởng: trạng thái gắn theo game_id và map)")
    try:
        procs = subprocess.run(["pgrep", "-af", "online_pvp_client.py|btc_viewer.py"], capture_output=True, text=True).stdout
    except OSError:
        procs = ""
    mine = [ln for ln in procs.splitlines() if ln.strip() and str(os.getpid()) not in ln.split()[0]]
    if mine:
        warn(f"đang có {len(mine)} chương trình dùng server chạy song song (client/viewer): chúng dùng CHUNG hạn mức "
             "~5 lần đọc/giây của token. Chỉ để một ./thi; ./xem bản mới đọc thưa (≤ 1,7 lần/giây)")
        for ln in mine[:4]:
            info(ln[:110])
    if os.environ.get("M2_PARAMS"):
        warn(f"M2_PARAMS={os.environ['M2_PARAMS']!r} đang đặt: solver chạy khác bản đã chốt")


def suggest(bad_url):
    section("Thử các địa chỉ hay gặp (server có thể đã đổi URL)")
    found = []
    for u in CANDIDATES:
        if u.rstrip("/") == (bad_url or "").rstrip("/"):
            continue
        code, body, _, dt = http(f"{u}/manager/api/match", timeout=3)
        if code:
            found.append(u)
            ok(f"{u} trả lời ({code}, {dt * 1000:.0f} ms)")
        else:
            info(f"{u}: không trả lời")
    if found:
        info(f"Nếu BTC báo URL mới: ghi vào url.txt, hoặc thử trước: ./kiemtra --url {found[0]}")


def main():
    ap = argparse.ArgumentParser(description="Kiểm tra trước khi thi (chỉ đọc)")
    ap.add_argument("match", nargs="?", help="match_id cần kiểm tra (vd 14)")
    ap.add_argument("--url", help="thử URL này thay cho url.txt")
    a = ap.parse_args()
    print(f"HEXUDON kiểm tra — thư mục {ROOT}")
    url = read_url(a.url)
    tok, claims = read_token()
    reachable = bool(url) and check_network(url)
    kind, matches = (None, [])
    if reachable and tok:
        kind, matches = check_server(url, tok)
        if kind:
            check_clock(url, tok)
            check_routes(url, tok)
            if a.match:
                check_match(url, tok, claims, matches, a.match)
    if not reachable or not kind:
        suggest(url)
    check_local()
    if RATE_LIMITED[0]:
        warn(f"BTC trả 429 (quá ~5 lần đọc/giây/đội) {RATE_LIMITED[0]} lần trong lúc kiểm tra, đã chờ và thử lại. "
             "Đừng chạy ./kiemtra trong lúc ./thi đang thi; ./xem đã tự đọc thưa")
    print("\n" + "=" * 70)
    if FAILS:
        print(f"❌ {len(FAILS)} lỗi, {len(WARNS)} cảnh báo. Sửa lỗi ❌ trước khi chạy ./thi")
    elif WARNS:
        print(f"⚠️  Không có lỗi, {len(WARNS)} cảnh báo (xem ở trên). Có thể chạy ./thi")
    else:
        print("✅ Tất cả ổn. Có thể chạy ./thi" + (f" {a.match}" if a.match else " MATCH_ID"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
