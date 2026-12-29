#!/usr/bin/env python3
"""Xem match BTC bằng giao diện battle-royale của host, KHÔNG cần bật host hay server match (08/12/2026).

  trình duyệt --> 127.0.0.1:8090 (file này) --> site BTC (token của đội)

- Trang /battle-royale: đúng trang Live Leaderboard của host (render_battle_royale_page), danh sách phòng = các match
  BTC mà token thấy; game_id = match_<id>.
- /api/battle-royale/status?game_id=match_14: dựng từ BTC /manager/api/{match,question}, /api/game/{state,result,replay}.
  Chỉ hiện đội đã nộp ít nhất một ngày (ở vòng hiện tại của câu nào đó) cộng đội mình; --all-teams để hiện cả 60 đội Mock.
- /replay?game_id=<uuid câu>: bộ vẽ hexudon_visualizer của host với bản đồ /api/game/config và replay /api/game/replay của BTC.
- Chỉ đọc (GET). Không gửi gì lên BTC ngoài các lần đọc này.

Chạy:  python3 btc_viewer.py --token-file /duong/dan/token.txt [--match 14] [--port 8090]
Mở:    http://127.0.0.1:8090/battle-royale?game_id=match_14
"""
from __future__ import annotations

import argparse
import base64
import errno
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOST_ROOT = HERE.parent / "hexudon_host_20261207"
sys.path.insert(0, str(HOST_ROOT))
from src.server.battle_royale_page import render_battle_royale_page  # noqa: E402
from hexudon_visualizer.visualize import visualize  # noqa: E402

UA = "hexudon-btc-viewer/2026.12"  # Cloudflare của BTC chặn User-Agent mặc định của Python
COLORS = ["#ef4444", "#3b82f6", "#22c55e", "#f59e0b", "#a855f7", "#14b8a6", "#ec4899", "#84cc16", "#f97316", "#06b6d4"]
ARGS = None
TOKEN = ""
MY_ID = ""
CACHE: dict = {}
LOCK = threading.Lock()


# BTC cho mỗi đội ~5 lần đọc/giây, TÍNH CHUNG với client đang thi (cùng token). Viewer giãn mọi lần đọc
# >= --gap giây (mặc định 1.0 s: client 3.3 + viewer 1 < 5 lần/s) và khi bị 429 thì chờ đúng số giây BTC báo, để không giành lượt của client.
PACE_LOCK = threading.Lock()
NEXT_READ = [0.0]


def btc(path: str, manager: bool = False, timeout: float = 15.0):
    """GET trên BTC. /manager/api nhận token trần; /api/game nhận 'Bearer <token>'."""
    auth = TOKEN if manager else f"Bearer {TOKEN}"
    req = urllib.request.Request(ARGS.server.rstrip("/") + path, headers={"User-Agent": UA, "Authorization": auth})
    with PACE_LOCK:
        wait = NEXT_READ[0] - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        NEXT_READ[0] = time.monotonic() + ARGS.gap
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read())
    except urllib.error.HTTPError as ex:
        if ex.code == 429:
            found = re.search(r"retry in (\d+(?:\.\d+)?)\s*s", ex.read().decode("utf-8", "replace"))
            with PACE_LOCK:
                NEXT_READ[0] = max(NEXT_READ[0], time.monotonic() + (float(found.group(1)) if found else 1.0) + ARGS.gap)
        return {"error": f"HTTP {ex.code}"}
    except Exception as ex:  # noqa: BLE001
        return {"error": str(ex)}
    return body.get("data") if isinstance(body, dict) and isinstance(body.get("data"), dict) else body


LAST_GOOD: dict = {}


def steady(path: str):
    """GET thử lại một lần; vẫn lỗi thì trả kết quả đúng gần nhất, để bảng không nháy về 0 khi mạng chập chờn."""
    for _ in range(2):
        body = btc(path)
        if isinstance(body, dict) and not body.get("error"):
            LAST_GOOD[path] = body
            return body
    return LAST_GOOD.get(path, {})


LAST_FOCUS: dict = {}


def q_state(gid: str, ttl: float) -> dict:
    st = cached(f"qst:{gid}", ttl, lambda: steady(f"/api/game/state?game_id={gid}"))
    return st if isinstance(st, dict) else {}


def rows(body):
    if isinstance(body, list):
        return body
    return body.get("data") if isinstance(body, dict) and isinstance(body.get("data"), list) else []


KEY_LOCKS: dict = {}


def cached(key: str, ttl: float, fn):
    """Giá trị còn hạn thì dùng lại; hết hạn thì chỉ MỘT luồng đọc lại (các trang mở cùng lúc không đọc trùng)."""
    with LOCK:
        hit = CACHE.get(key)
        klock = KEY_LOCKS.setdefault(key, threading.Lock())
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    with klock:
        with LOCK:
            hit = CACHE.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        val = fn()
        with LOCK:
            CACHE[key] = (time.time(), val)
        return val


def matches() -> list[dict]:
    return cached("matches", 60, lambda: rows(btc("/manager/api/match", manager=True)))


def questions(match_id: str) -> list[dict]:
    def load():
        qs = [q for q in rows(btc("/manager/api/question", manager=True)) if str(q.get("match_id")) == str(match_id)]
        for q in qs:
            qd = q.get("question_data")
            if isinstance(qd, str):
                try:
                    q["question_data"] = json.loads(qd)
                except ValueError:
                    q["question_data"] = {}
        qs.sort(key=lambda q: (q.get("order") if isinstance(q.get("order"), (int, float)) else 1e9, str(q.get("name"))))
        return qs
    return cached(f"q:{match_id}", 60, load)


def replay_days(gid: str, key: str) -> list[dict]:
    """Replay BTC của một câu; chỉ tải lại khi trạng thái/ngày đổi."""
    return cached(f"rp:{gid}:{key}", 3600, lambda: (btc(f"/api/game/replay?game_id={gid}", timeout=30) or {}).get("days") or [])


def summary(match_id: str) -> dict:
    """Match BTC theo dạng /api/battle-royale/status của host."""
    m = next((x for x in matches() if str(x.get("id")) == str(match_id)), None)
    if not m:
        raise LookupError(f"token không thấy match {match_id}")
    names = {str(t["id"]): t.get("name") or str(t["id"]) for t in m.get("teams") or []}
    qs = questions(match_id)
    if not qs:
        raise LookupError(f"match {match_id} không có câu nào")
    # Câu đang xem: đọc lại mỗi --refresh giây; các câu khác mỗi --others giây (giữ lượt đọc cho client).
    focus_gid = LAST_FOCUS.get(str(match_id))
    per_q = []
    for q in qs:
        ttl = ARGS.refresh if q["id"] == focus_gid else ARGS.others
        st = q_state(q["id"], ttl)
        res = cached(f"qrs:{q['id']}", ttl, lambda q=q: steady(f"/api/game/result?game_id={q['id']}"))
        per_q.append((q, st if isinstance(st, dict) else {}, res if isinstance(res, dict) else {}))
    # Đội hiện: đã nộp ít nhất một ngày ở câu nào đó trong vòng hiện tại, cộng đội mình.
    active = {MY_ID} if MY_ID in names else set()
    for _, _, res in per_q:
        for tid, d in (res.get("detail") or {}).items():
            if ARGS.all_teams or d.get("days_submitted") or d.get("total_servings"):
                active.add(str(tid))
    teams = sorted(active, key=lambda t: (t != MY_ID, names.get(t, t)))
    n = len(teams)
    scale = list(range(n, 0, -1))
    meta = {t: {"id": t, "name": names.get(t, t) + (" ⭐" if t == MY_ID else ""), "is_bot": False, "group": "Human",
                "color": COLORS[i % len(COLORS)]} for i, t in enumerate(teams)}
    tot = {t: {"total_points": 0, "map_wins": 0, "total_tc1": 0, "total_tc2": 0, "total_tc3": 0, "total_tc4": 0.0,
               "map_breakdown": {}} for t in teams}
    maps_meta, map_results, cur_idx = [], [], None
    for i, (q, st, res) in enumerate(per_q):
        qd = q.get("question_data") or {}
        status = st.get("status") or "pending"
        finished = status == "finished"
        day_now = st.get("day") if isinstance(st.get("day"), int) else 0
        detail = {str(k): v for k, v in (res.get("detail") or {}).items()}
        tstate = {str(k): v for k, v in (st.get("teams") or {}).items()}
        daily = {}
        if status in ("in_progress", "finished") and i == ARGS.focus_index(per_q):
            for d in replay_days(q["id"], f"{status}:{day_now}"):
                for t in d.get("teams") or []:
                    sv, ty = daily.setdefault(str(t.get("team_id")), ([], []))
                    sv.append(t.get("servings") or 0)
                    ty.append(t.get("types") or 0)
        rws = []
        for t in teams:
            d, ts = detail.get(t) or {}, tstate.get(t) or {}
            agents = ts.get("agents") or []
            subm = int(d.get("days_submitted") or ts.get("days_submitted") or 0)
            rws.append({"team_id": t, "name": meta[t]["name"], "is_bot": False, "group": "Human", "color": meta[t]["color"],
                        "tc1": int(d.get("distinct_types") or 0), "tc2": int(d.get("cumulative_daily_types") or 0),
                        "tc3": int(d.get("total_servings") or 0),
                        "tc4": round(float(d.get("cumulative_response_time") or 0.0), 2), "days_submitted": subm,
                        "submitted_today": status == "in_progress" and subm > day_now,
                        "daily_servings": (daily.get(t) or ([], []))[0], "daily_types": (daily.get(t) or ([], []))[1],
                        "positions": [a.get("cell") for a in agents], "fuels": [a.get("fuel") for a in agents],
                        "agent_types": [1 if str(a.get("type", "")).startswith("refuel") else 0 for a in agents]})
        order = {str(t): k for k, t in enumerate(res.get("ranking") or [])}
        rws.sort(key=lambda r: (order.get(r["team_id"], 1e9), -r["tc1"], -r["tc2"], -r["tc3"], r["tc4"]))
        ranking = [r["team_id"] for r in rws]
        for k, r in enumerate(rws, 1):
            r["rank"] = k
        points = {}
        if finished:
            # Chỉ chấm điểm đội có chơi câu này ở vòng hiện tại (Mock tự reset: đa số đội không chơi mọi vòng).
            played = [r for r in rws if r["days_submitted"] or r["tc3"]]
            for k, row in enumerate(played):
                t = row["team_id"]
                pts = scale[k] if k < len(scale) else 0
                points[t] = pts
                tt = tot[t]
                tt["total_points"] += pts
                tt["map_wins"] += k == 0
                for a, b in (("total_tc1", "tc1"), ("total_tc2", "tc2"), ("total_tc3", "tc3")):
                    tt[a] += row[b]
                tt["total_tc4"] = round(tt["total_tc4"] + row["tc4"], 2)
                tt["map_breakdown"][str(i)] = {"rank": k + 1, "points": pts, **{x: row[x] for x in ("tc1", "tc2", "tc3", "tc4")}}
            map_results.append({"map_index": i, "map_name": q.get("name"), "game_id": q["id"], "ranking": ranking,
                                "standings": rws, "points": points})
        maps_meta.append({"map_index": i, "map_name": f"{q.get('name')} · ngày {day_now}/{len(qd.get('daySteps') or [])} · {status}",
                          "is_finished": finished, "is_current": False,
                          "status": "finished" if finished else {"selecting_agents": "selection", "in_progress": "in_progress"}.get(status, "pending"),
                          "game_id": q["id"], "replay_url": f"/replay?game_id={q['id']}", "ranking": ranking if finished else [],
                          "standings": rws, "points": points, "weight": q.get("weight") or 1,
                          "total_days": len(qd.get("daySteps") or [])})
    cur_idx = ARGS.focus_index(per_q)
    LAST_FOCUS[str(match_id)] = per_q[cur_idx][0]["id"]
    maps_meta[cur_idx]["is_current"] = True
    q, st, _ = per_q[cur_idx]
    qd = q.get("question_data") or {}
    status = st.get("status") or "pending"
    phase = {"selecting_agents": "selection", "in_progress": "in_progress", "finished": "finished"}.get(status, "waiting_for_players")
    day = st.get("day") if isinstance(st.get("day"), int) else 0
    steps = qd.get("daySteps") or []
    cur_rows = {r["team_id"]: r for r in maps_meta[cur_idx]["standings"]}
    overall = []
    for t in teams:
        c = cur_rows.get(t, {})
        overall.append({**meta[t], "team_id": t, **tot[t], **{f"current_map_{x}": c.get(x, 0) for x in ("tc1", "tc2", "tc3", "tc4")}})
    overall.sort(key=lambda r: (-r["total_points"], -r["map_wins"], -r["total_tc1"], -r["total_tc2"], -r["total_tc3"],
                                r["total_tc4"], r["team_id"]))
    for k, r in enumerate(overall, 1):
        r["rank"] = k
    roads = st.get("road_condition") or {}
    mp = qd.get("map") or {}
    all_done = all(x["is_finished"] for x in maps_meta)
    return {
        "game_id": f"match_{match_id}", "title": f"BTC match {match_id}: {m.get('name', '')}",
        "maps": [x.get("name") for x, _, _ in per_q], "maps_meta": maps_meta, "total_maps": len(per_q),
        "current_map_index": cur_idx, "current_map_name": maps_meta[cur_idx]["map_name"],
        "map_name": maps_meta[cur_idx]["map_name"], "is_finished": all_done,
        "status": "finished" if all_done else phase, "contest_phase": "finished" if all_done else phase,
        "current_day": day, "total_days": len(steps),
        "step_limit_today": steps[day] if 0 <= day < len(steps) else 0,
        "day_deadline_in": st.get("day_deadline_in"), "selection_deadline_in": st.get("selection_deadline_in"),
        "lobby_deadline_in": st.get("selection_opens_in"), "transition_deadline_in": None,
        "state_revision": f"{match_id}:{cur_idx}:{day}:{status}:{len(map_results)}:{sum(r['days_submitted'] for r in cur_rows.values())}",
        "waiting_for": [r["team_id"] for r in maps_meta[cur_idx]["standings"] if not r["submitted_today"]] if phase == "in_progress" else [],
        "map_width": mp.get("width"), "map_height": mp.get("height"), "map_spots_count": len(qd.get("spots") or []),
        "map_brands_count": len({s.get("brand") for s in qd.get("spots") or []}), "map_agents_count": len(qd.get("agents") or []),
        "map_fuel_limit": qd.get("fuelLimits"), "total_teams": n,
        "busy_count": sum(1 for v in roads.values() if v == 1), "jammed_count": sum(1 for v in roads.values() if v == 2),
        "human_count": n, "bot_count": 0, "points_scale": scale, "teams": meta,
        "overall_leaderboard": overall, "leaderboard": overall, "current_map_leaderboard": maps_meta[cur_idx]["standings"],
        "map_results": map_results, "replay_url": f"/replay?game_id={q['id']}", "created_at": m.get("createdAt"),
    }


def focus_index(per_q) -> int:
    """Câu "đang xem": --focus Q03 nếu có; nếu không thì câu đang chạy đầu tiên; hết thì câu cuối."""
    if ARGS.focus:
        for i, (q, _, _) in enumerate(per_q):
            if str(q.get("name", "")).lower() == ARGS.focus.lower() or q["id"] == ARGS.focus:
                return i
    running = [i for i, (_, st, _) in enumerate(per_q) if st.get("status") in ("selecting_agents", "in_progress")]
    for i in running:  # câu đội mình đang chơi (đã chọn xe đúng hạn hoặc đã nộp ngày nào)
        me = ((per_q[i][1].get("teams") or {}).get(MY_ID)) or {}
        if me.get("days_submitted") or (me.get("types_selected") and not me.get("missed_selection")):
            return i
    if running:
        return running[0]
    return len(per_q) - 1


def replay_key(gid: str) -> tuple[str, bool]:
    """(trạng thái:ngày, đã xong) của một câu; đọc BTC tối đa mỗi --refresh giây."""
    st = q_state(gid, ARGS.refresh)
    return f"{st.get('status')}:{st.get('day')}", st.get("status") == "finished"


def filtered_days(gid: str, key: str) -> list[dict]:
    """Replay BTC, chỉ giữ đội đã nộp ít nhất một ngày (cộng đội mình) trừ khi --all-teams."""
    def build():
        keep = None
        if not ARGS.all_teams:
            res = cached(f"qrs:{gid}", ARGS.refresh, lambda: steady(f"/api/game/result?game_id={gid}"))
            keep = {str(t) for t, d in ((res or {}).get("detail") or {}).items()
                    if d.get("days_submitted") or d.get("total_servings")} | {MY_ID}
        return [dict(d, teams=[t for t in d.get("teams") or [] if keep is None or str(t.get("team_id")) in keep])
                for d in replay_days(gid, key)]
    return cached(f"fd:{gid}:{key}", 3600, build)


def replay_html(gid: str) -> str:
    key, _ = replay_key(gid)

    def build():
        cfg = btc(f"/api/game/config?game_id={gid}", timeout=30)
        if not isinstance(cfg, dict) or cfg.get("error"):
            return f"<h2>Không lấy được bản đồ: {cfg.get('error') if isinstance(cfg, dict) else cfg}</h2>"
        return visualize(map_input=cfg, moves_input={"replay": {"days": filtered_days(gid, key)}, "result": {}},
                         output_path=None, external_assets=True)
    return cached(f"html:{gid}:{key}", 3600, build)


def page(match_id: str) -> str:
    html = render_battle_royale_page(None)
    opts = "".join(f'<option value="match_{m["id"]}"{" selected" if str(m["id"]) == str(match_id) else ""}>'
                   f'BTC match {m["id"]}: {m.get("name", "")}</option>' for m in matches())
    html = re.sub(r'(<select id="room-select"[^>]*>).*?(</select>)', lambda mo: mo.group(1) + opts + mo.group(2), html,
                  count=1, flags=re.S)
    html = re.sub(r"let activeGid = '[^']*';", f"let activeGid = 'match_{match_id}';", html, count=1)
    # Nút chỉ có nghĩa trên host (bước ngày, log ZIP, nhật ký, dashboard): ẩn đi, viewer chỉ đọc.
    hide = ("<style>#btn-force-advance,#btn-download-logs,#btn-view-logs,a[href='/'],a[href^='/dashboard']"
            "{display:none!important}</style>")
    return html.replace("</head>", hide + "</head>", 1)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, code: int, data: bytes, ctype: str):
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass  # trình duyệt đã bỏ yêu cầu (chuyển trang / tải lại)

    def json(self, code: int, obj):
        self.send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def do_GET(self):  # noqa: N802
        u = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(u.query)
        gid = (qs.get("game_id") or [""])[0]
        try:
            if u.path in ("/", "/battle-royale", "/battle-royale/", "/br", "/live"):
                mid = gid.replace("match_", "") if gid.startswith("match_") else ARGS.match
                return self.send(200, page(mid).encode(), "text/html; charset=utf-8")
            if u.path == "/api/battle-royale/status":
                mid = gid.replace("match_", "") or ARGS.match
                data = cached(f"sum:{mid}", ARGS.refresh, lambda: summary(mid))
                return self.json(200, {"ok": True, "data": data})
            if u.path == "/api/game/live":
                # Đường nhanh của trang: cùng state_revision thì chỉ cập nhật đồng hồ, khác thì tải lại bảng.
                mid = gid.replace("match_", "") or ARGS.match
                d = cached(f"sum:{mid}", ARGS.refresh, lambda: summary(mid))
                return self.json(200, {k: d.get(k) for k in ("state_revision", "day_deadline_in", "selection_deadline_in",
                                                               "lobby_deadline_in", "transition_deadline_in", "contest_phase")})
            if u.path == "/replay" and gid:
                return self.send(200, replay_html(gid).encode(), "text/html; charset=utf-8")
            if u.path == "/api/game/replay-version" and gid:  # khung replay hỏi 2.5 s/lần: ngày mới thì tải lại
                key, done = replay_key(gid)
                return self.json(200, {"game_id": gid, "revision": key, "finished": done})
            if u.path == "/api/game/replay" and gid:
                key, _ = replay_key(gid)
                return self.json(200, {"ok": True, "data": {"replay": {"days": filtered_days(gid, key)}, "result": {}}})
            if u.path == "/assets/replay.js":
                return self.send(200, (HOST_ROOT / "hexudon_visualizer/frontend/replay.js").read_bytes(),
                                 "application/javascript; charset=utf-8")
        except Exception as ex:  # noqa: BLE001
            return self.json(502, {"ok": False, "error": str(ex)})
        return self.json(404, {"ok": False, "error": "viewer chỉ có /battle-royale, /replay và dữ liệu cho hai trang đó"})


def main():
    global ARGS, TOKEN, MY_ID
    p = argparse.ArgumentParser(description="Xem match BTC bằng giao diện battle-royale của host (không cần host).")
    p.add_argument("--token-file", required=True, help="file chứa token của đội (chỉ đọc)")
    p.add_argument("--server", default="https://hexudon.hairbui76.id.vn")
    p.add_argument("--match", default="14", help="match mở mặc định")
    p.add_argument("--focus", default=None, help="câu hiện ở khung chính, vd Q03 (mặc định: câu đang chạy đầu tiên)")
    p.add_argument("--all-teams", action="store_true", help="hiện mọi đội của match, kể cả đội không chơi")
    p.add_argument("--refresh", type=float, default=5.0, help="giây giữa hai lần đọc câu đang xem")
    p.add_argument("--others", type=float, default=30.0, help="giây giữa hai lần đọc các câu khác")
    p.add_argument("--gap", type=float, default=1.0, help="khoảng tối thiểu giữa hai lần đọc BTC (BTC: ~5 lần/giây/đội)")
    p.add_argument("--listen", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8090)
    ARGS = p.parse_args()
    ARGS.focus_index = focus_index
    TOKEN = Path(ARGS.token_file).expanduser().read_text().strip()
    if TOKEN.lower().startswith("bearer "):
        TOKEN = TOKEN[7:].strip()
    try:
        part = TOKEN.split(".")[1]
        MY_ID = str(json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))).get("id") or "")
    except Exception:  # noqa: BLE001
        MY_ID = ""
    srv = None
    for port in range(ARGS.port, ARGS.port + 10):  # cổng bận (viewer khác đang chạy) -> thử cổng kế tiếp
        try:
            srv = ThreadingHTTPServer((ARGS.listen, port), Handler)
            break
        except OSError as ex:
            if ex.errno != errno.EADDRINUSE:
                raise
            print(f"Cổng {port} đang bận, thử {port + 1}...", flush=True)
    if srv is None:
        sys.exit(f"Cổng {ARGS.port}-{ARGS.port + 9} đều bận; tắt viewer cũ hoặc thêm --port KHÁC")
    ARGS.port = srv.server_address[1]
    srv.daemon_threads = True
    print(f"BTC viewer: http://{ARGS.listen}:{ARGS.port}/battle-royale?game_id=match_{ARGS.match}  (nguồn {ARGS.server})",
          flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("Đã dừng viewer.")


if __name__ == "__main__":
    main()
