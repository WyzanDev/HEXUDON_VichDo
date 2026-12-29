#!/usr/bin/env python3
"""Giả lập "match" kiểu BTC cho host local (08/12/2026).

  máy thi --> :8100 (file này) --> host :8000

- GET /manager/api/match và /manager/api/question trả đúng dạng BTC ({"count", "data": [...]}), lấy từ các file
  lan/matches/<id>.json do create_match.py ghi. Như BTC: token trần trong Authorization; "Bearer ..." bị 401.
- Mỗi câu (question) là một trận nhiều đội trên host, id = uuid = game_id. Câu tự bắt đầu khi đủ mọi đội đã vào.
- Như BTC: /api/game/state và /result của câu trong match đánh khoá đội bằng id số (claim "id" trong token, vd "53"),
  không phải tên; /manager/api/match trả id thật của đội.
- Mọi API khác chuyển nguyên sang host.

Chạy: python3 btc_match_server.py --port 8000 8100 --host 127.0.0.1 --host-port 8001
      (host chạy nội bộ: run_host.py --host 127.0.0.1 --port 8001)
"""
from __future__ import annotations

import argparse
import http.client
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
       "transfer-encoding", "upgrade", "content-length"}
ARGS = None
LOCAL = threading.local()
TOKEN_OK: dict[str, tuple[bool, float]] = {}


def load_matches() -> list[dict]:
    out = []
    for f in sorted((HERE / "matches").glob("*.json")):
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            pass
    return out


def upstream() -> http.client.HTTPConnection:
    conn = getattr(LOCAL, "conn", None)
    if conn is None:
        conn = http.client.HTTPConnection(ARGS.host, ARGS.host_port, timeout=60)
        LOCAL.conn = conn
    return conn


def forward(method, path, headers, body):
    for attempt in range(2):
        conn = upstream()
        try:
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            return resp.status, resp.getheaders(), resp.read()
        except (http.client.HTTPException, OSError):
            conn.close()
            LOCAL.conn = None
            if attempt:
                raise


def host_call(method, path, data=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = json.dumps(data).encode() if data is not None else None
    conn = http.client.HTTPConnection(ARGS.host, ARGS.host_port, timeout=15)
    try:
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        try:
            return json.loads(raw)
        except Exception:  # noqa: BLE001
            return {}
    finally:
        conn.close()


def token_valid(token: str) -> bool:
    hit = TOKEN_OK.get(token)
    if hit and time.time() - hit[1] < 300:
        return hit[0]
    me = host_call("GET", "/api/auth/me", token=token)
    ok = bool((me.get("user") or {}).get("username"))
    TOKEN_OK[token] = (ok, time.time())
    return ok


def autostart_loop():
    """Start each question's game once every team of its match has joined (BTC opens them by schedule)."""
    admin = None
    while True:
        time.sleep(1.0)
        try:
            if admin is None:
                admin = host_call("POST", "/api/auth/login", {"username": ARGS.admin_user,
                                                              "password": ARGS.admin_pass}).get("token")
                if not admin:
                    continue
            for m in load_matches():
                teams = set(m.get("team_names") or [])
                # Questions are played in order: look only at the first one that is not over.
                for q in m.get("questions", []):
                    st = host_call("GET", f"/api/game/state?game_id={q['id']}", token=admin)
                    st = st.get("data", st) if isinstance(st, dict) else {}
                    status = st.get("status")
                    if status in ("finished", "deleted", "interrupted"):
                        continue
                    if status in ("waiting_for_players", "waiting") and teams and \
                            teams.issubset(set(st.get("joined_teams") or [])):
                        r = host_call("POST", "/api/game/start", {"game_id": q["id"]}, token=admin)
                        print(f"[match {m['id']}] bắt đầu {q['name']} ({q['id']}): {r.get('ok')}", flush=True)
                    break
        except Exception as ex:  # noqa: BLE001
            print(f"[autostart] {ex}", flush=True)
            admin = None


QUESTION_IDS: dict[str, str] = {}
QUESTION_IDS_AT = [0.0]
JOINED: set[tuple[str, str]] = set()


def question_ids() -> dict[str, str]:
    if time.time() - QUESTION_IDS_AT[0] > 5:
        QUESTION_IDS.clear()
        for m in load_matches():
            for q in m.get("questions", []):
                QUESTION_IDS[q["id"]] = f"match {m['id']} {q['name']}"
        QUESTION_IDS_AT[0] = time.time()
    return QUESTION_IDS


def auto_join(game_id: str, token: str) -> None:
    """BTC has no lobby: a team that touches a question with its token is present. The host needs /join."""
    key = (game_id, token)
    if key in JOINED:
        return
    JOINED.add(key)
    r = host_call("POST", "/api/game/join", {"game_id": game_id}, token=token)
    me = host_call("GET", "/api/auth/me", token=token)
    who = (me.get("user") or {}).get("username", "?")
    print(f"[auto-join] {who} -> {question_ids().get(game_id, game_id)}: {r.get('ok', r.get('error'))}", flush=True)


TOKEN_USER: dict[str, str] = {}
SUBMITTED: dict[str, dict[str, int]] = {}  # game_id -> team -> last day with an accepted plan


def user_of(token: str) -> str:
    if token not in TOKEN_USER:
        me = host_call("GET", "/api/auth/me", token=token)
        name = (me.get("user") or {}).get("username")
        if not name:
            return ""
        TOKEN_USER[token] = name
    return TOKEN_USER[token]


def note_submit(gid: str, token: str, body: bytes | None) -> None:
    try:
        day = int(json.loads(body or b"{}").get("day"))
    except Exception:  # noqa: BLE001
        return
    team = user_of(token)
    if team:
        prev = SUBMITTED.setdefault(gid, {}).get(team, -1)
        SUBMITTED[gid][team] = max(prev, day)


ADMIN_TOKEN = [None]
BR_CACHE: dict[str, tuple[float, dict]] = {}
COLORS = ["#38bdf8", "#f472b6", "#a3e635", "#fbbf24", "#c084fc", "#fb7185", "#34d399", "#f97316"]


def admin_token():
    if not ADMIN_TOKEN[0]:
        ADMIN_TOKEN[0] = host_call("POST", "/api/auth/login", {"username": ARGS.admin_user,
                                                               "password": ARGS.admin_pass}).get("token")
    return ADMIN_TOKEN[0]


TEAM_IDS: list = [{}, 0.0]  # {username or name: "id"}, time of last refresh


def team_id_map() -> dict:
    """Host user name/username -> numeric user id as a string (BTC keys teams by this id, e.g. "53")."""
    if time.time() - TEAM_IDS[1] > 30:
        users = host_call("GET", "/api/admin/users", token=admin_token()).get("users") or []
        m = {}
        for u in users:
            for k in (u.get("username"), u.get("name")):
                if k and u.get("id") is not None:
                    m[str(k)] = str(u["id"])
        if m:
            TEAM_IDS[0], TEAM_IDS[1] = m, time.time()
    return TEAM_IDS[0]


def btc_team_keys(data: bytes) -> bytes:
    """Rewrite team keys of /api/game/state and /result from host names to BTC numeric ids."""
    try:
        obj = json.loads(data)
    except Exception:  # noqa: BLE001
        return data
    if not isinstance(obj, dict):
        return data
    payload = obj.get("data") if isinstance(obj.get("data"), dict) else obj
    m = team_id_map()
    if not m:
        return data
    for key in ("teams", "detail"):
        if isinstance(payload.get(key), dict):
            payload[key] = {m.get(str(k), str(k)): v for k, v in payload[key].items()}
    if isinstance(payload.get("ranking"), list):
        payload["ranking"] = [m.get(str(t), str(t)) for t in payload["ranking"]]
    return json.dumps(obj, ensure_ascii=False).encode()


def find_match(key: str):
    key = str(key).replace("match_", "")
    for m in load_matches():
        if str(m["id"]) == key:
            return m
    return None


def active_match():
    """The newest match that still has an unfinished question (else the newest)."""
    ms = load_matches()
    return ms[-1] if ms else None


DAILY_CACHE: dict[str, tuple[str, dict]] = {}


def daily_by_team(gid: str, key: str, token: str) -> dict:
    """{team: (servings per day, brands per day)} from the host replay; re-read only when `key` (day/status) changes."""
    hit = DAILY_CACHE.get(gid)
    if hit and hit[0] == key:
        return hit[1]
    r = host_call("GET", f"/api/game/replay?game_id={gid}", token=token)
    r = r.get("data", r) if isinstance(r, dict) else {}
    days = (r.get("replay") or {}).get("days") or r.get("days") or []
    out: dict[str, tuple[list, list]] = {}
    for d in days:
        for t in d.get("teams", []):
            sv, ty = out.setdefault(t.get("team_id"), ([], []))
            sv.append(t.get("servings", 0))
            ty.append(t.get("types", 0))
    DAILY_CACHE[gid] = (key, out)
    return out


def br_summary(m: dict) -> dict:
    """A match rendered in the host's battle-royale summary shape, so /battle-royale can show it."""
    hit = BR_CACHE.get(str(m["id"]))
    if hit and time.time() - hit[0] < 1.5:
        return hit[1]
    tok = admin_token()
    teams = m.get("team_names", [])
    n = len(teams)
    scale = list(range(n, 0, -1))
    meta_teams = {t: {"id": t, "name": t, "is_bot": False, "group": "Human", "color": COLORS[i % len(COLORS)]}
                  for i, t in enumerate(teams)}
    tot = {t: {"total_points": 0, "map_wins": 0, "total_tc1": 0, "total_tc2": 0, "total_tc3": 0, "total_tc4": 0.0,
               "map_breakdown": {}} for t in teams}
    maps_meta, map_results, cur_idx, cur_state, cur_q = [], [], None, {}, None
    for i, q in enumerate(m["questions"]):
        st = host_call("GET", f"/api/game/state?game_id={q['id']}", token=tok)
        st = st.get("data", st) if isinstance(st, dict) else {}
        status = st.get("status") or "waiting_for_players"
        finished = status == "finished"
        tstate = st.get("teams") or {}
        day_now = st.get("day") or 0
        daily = {}
        if status not in ("waiting_for_players", "waiting", "selecting_agents", "selection"):
            daily = daily_by_team(q["id"], f"{status}:{day_now}", tok)
        rows = []
        for t in teams:
            ts = tstate.get(t) or {}
            dt = ts.get("distinct_types")
            agents = ts.get("agents") or []
            rows.append({"team_id": t, "name": t, "is_bot": False, "group": "Human", "color": meta_teams[t]["color"],
                         "tc1": len(dt) if isinstance(dt, list) else int(dt or 0), "tc2": int(ts.get("tc2") or 0),
                         "tc3": int(ts.get("total_servings") or 0),
                         "tc4": round(float(ts.get("response_time") or ts.get("cumulative_response_time") or 0.0), 2),
                         "days_submitted": int(ts.get("days_submitted") or 0),
                         "submitted_today": status == "in_progress" and SUBMITTED.get(q["id"], {}).get(t, -1) >= day_now,
                         "daily_servings": list((daily.get(t) or ([], []))[0]),
                         "daily_types": list((daily.get(t) or ([], []))[1]),
                         "positions": [a.get("cell") for a in agents], "fuels": [a.get("fuel") for a in agents],
                         "agent_types": [1 if a.get("type") == "refuel" else 0 for a in agents]})
        ranking = []
        if finished:
            r = host_call("GET", f"/api/game/result?game_id={q['id']}", token=tok)
            r = r.get("data", r) if isinstance(r, dict) else {}
            ranking = [t for t in (r.get("ranking") or []) if t in meta_teams]
            detail = r.get("detail") or {}
            for row in rows:
                d = detail.get(row["team_id"]) or {}
                row["tc1"], row["tc2"], row["tc3"] = (d.get("distinct_types", row["tc1"]),
                                                      d.get("cumulative_daily_types", row["tc2"]),
                                                      d.get("total_servings", row["tc3"]))
                row["tc4"] = round(float(d.get("cumulative_response_time", row["tc4"]) or 0.0), 2)
        if not ranking:
            ranking = [r_["team_id"] for r_ in sorted(rows, key=lambda r_: (-r_["tc1"], -r_["tc2"], -r_["tc3"], r_["tc4"]))]
        order = {t: k for k, t in enumerate(ranking)}
        rows.sort(key=lambda r_: order.get(r_["team_id"], 99))
        for k, r_ in enumerate(rows, 1):
            r_["rank"] = k
        points = {}
        if finished:
            for k, t in enumerate(ranking):
                pts = scale[k] if k < len(scale) else 0
                points[t] = pts
                row = next(r_ for r_ in rows if r_["team_id"] == t)
                tot[t]["total_points"] += pts
                tot[t]["map_wins"] += k == 0
                tot[t]["total_tc1"] += row["tc1"]
                tot[t]["total_tc2"] += row["tc2"]
                tot[t]["total_tc3"] += row["tc3"]
                tot[t]["total_tc4"] = round(tot[t]["total_tc4"] + row["tc4"], 2)
                tot[t]["map_breakdown"][str(i)] = {"rank": k + 1, "points": pts, "tc1": row["tc1"],
                                                   "tc2": row["tc2"], "tc3": row["tc3"], "tc4": row["tc4"]}
            map_results.append({"map_index": i, "map_name": q["map"], "game_id": q["id"], "ranking": ranking,
                                "standings": rows, "points": points})
        elif cur_idx is None:
            cur_idx, cur_state, cur_q = i, st, q
        qd = q.get("question_data") or {}
        maps_meta.append({"map_index": i, "map_name": f"{q['name']} · {q['map']}", "is_finished": finished,
                          "is_current": False, "status": "finished" if finished else (
                              "running" if status not in ("waiting_for_players", "waiting") else "pending"),
                          "game_id": q["id"], "replay_url": f"/replay?game_id={q['id']}", "ranking": ranking if finished else [],
                          "standings": rows, "points": points, "weight": 1, "total_days": len(qd.get("daySteps") or [])})
    all_done = cur_idx is None
    if all_done:
        cur_idx, cur_q = len(m["questions"]) - 1, m["questions"][-1]
        cur_state = {"status": "finished"}
    maps_meta[cur_idx]["is_current"] = True
    qd = cur_q.get("question_data") or {}
    status = cur_state.get("status") or "waiting_for_players"
    phase = {"selecting_agents": "selection", "selection": "selection", "in_progress": "in_progress",
             "finished": "finished"}.get(status, "waiting_for_players")
    day = cur_state.get("day") or 0
    steps = qd.get("daySteps") or []
    overall = []
    cur_rows = {r_["team_id"]: r_ for r_ in maps_meta[cur_idx]["standings"]}
    for t in teams:
        c = cur_rows.get(t, {})
        overall.append({**meta_teams[t], "team_id": t, **tot[t], "current_map_tc1": c.get("tc1", 0),
                        "current_map_tc2": c.get("tc2", 0), "current_map_tc3": c.get("tc3", 0),
                        "current_map_tc4": c.get("tc4", 0.0)})
    # Same order as the host's battle royale: points, map wins, TC1, TC2, TC3 (higher), then TC4 (lower).
    overall.sort(key=lambda r_: (-r_["total_points"], -r_["map_wins"], -r_["total_tc1"], -r_["total_tc2"],
                                 -r_["total_tc3"], r_["total_tc4"], r_["team_id"]))
    for k, r_ in enumerate(overall, 1):
        r_["rank"] = k
    mp = qd.get("map") or {}
    summary = {
        "game_id": f"match_{m['id']}", "title": f"Match {m['id']}: {m.get('name', '')}",
        "maps": [q["map"] for q in m["questions"]], "maps_meta": maps_meta, "total_maps": len(m["questions"]),
        "current_map_index": cur_idx, "current_map_name": maps_meta[cur_idx]["map_name"],
        "map_name": maps_meta[cur_idx]["map_name"], "is_finished": all_done,
        "status": "finished" if all_done else phase, "contest_phase": "finished" if all_done else phase,
        "current_day": day, "total_days": len(steps),
        "step_limit_today": steps[day] if isinstance(day, int) and 0 <= day < len(steps) else 0,
        "day_deadline_in": cur_state.get("day_deadline_in"), "selection_deadline_in": cur_state.get("selection_deadline_in"),
        "lobby_deadline_in": None, "transition_deadline_in": None,
        "state_revision": f"{m['id']}:{cur_idx}:{day}:{status}:{len(map_results)}",
        # Card "nộp bài": in a running day, teams that have not submitted today; before that, teams not yet in.
        "waiting_for": ([r_["team_id"] for r_ in maps_meta[cur_idx]["standings"] if not r_["submitted_today"]]
                        if phase == "in_progress" else (cur_state.get("waiting_for_players") or [])),
        "map_width": mp.get("width"), "map_height": mp.get("height"), "map_spots_count": len(qd.get("spots") or []),
        "map_brands_count": len({s_.get("brand") for s_ in qd.get("spots") or []}),
        "map_agents_count": len(qd.get("agents") or []), "map_fuel_limit": qd.get("fuelLimits"),
        "total_teams": n, "busy_count": 0, "jammed_count": 0, "human_count": n, "bot_count": 0, "points_scale": scale,
        "teams": meta_teams, "overall_leaderboard": overall, "leaderboard": overall,
        "current_map_leaderboard": maps_meta[cur_idx]["standings"], "map_results": map_results,
        "replay_url": f"/replay?game_id={cur_q['id']}", "created_at": m.get("created_at"),
        "submission_margin_seconds": None,
    }
    BR_CACHE[str(m["id"])] = (time.time(), summary)
    return summary


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def reply(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def manager(self, path):
        auth = self.headers.get("Authorization", "").strip()
        if not auth or auth.lower().startswith("bearer ") or not token_valid(auth):
            return self.reply(401, {"message": "Unauthorized"})
        matches = load_matches()
        if path == "/manager/api/match":
            data = [{"id": m["id"], "name": m.get("name", f"Match {m['id']}"), "is_practice": False,
                     "is_active": True, "teams": [{"id": int(team_id_map().get(t, i + 1)), "name": t}
                               for i, t in enumerate(m.get("team_names", []))],
                     "createdAt": m.get("created_at")} for m in matches]
        else:
            data = [{"id": q["id"], "name": q["name"], "order": q["order"], "match_id": m["id"],
                     "question_data": q.get("question_data", {}), "description": q.get("map", ""),
                     "match": {"id": m["id"], "name": m.get("name")}}
                    for m in matches for q in m.get("questions", [])]
        return self.reply(200, {"count": len(data), "data": data})

    def send_html(self, code, data: bytes):
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_any(self):
        u = urlparse(self.path)
        path = u.path
        qs = parse_qs(u.query)
        if self.command == "GET" and path in ("/manager/api/match", "/manager/api/question"):
            return self.manager(path)
        gid_q = (qs.get("game_id") or qs.get("id") or [""])[0]
        if self.command == "GET" and path == "/api/battle-royale/status" and gid_q.startswith("match_"):
            m = find_match(gid_q)
            if not m:
                return self.reply(404, {"ok": False, "error": "không có match"})
            try:
                return self.reply(200, {"ok": True, "data": br_summary(m)})
            except Exception as ex:  # noqa: BLE001
                return self.reply(500, {"ok": False, "error": str(ex)})
        if self.command == "GET" and path == "/api/game/live" and gid_q.startswith("match_"):
            return self.reply(404, {"detail": "match view polls the summary"})
        if self.command == "GET" and path in ("/battle-royale", "/battle-royale/", "/br", "/live"):
            # Host page lists only real BRs: put the matches first and open the active one by default.
            status, _, data = forward("GET", self.path, {"Host": f"{ARGS.host}:{ARGS.host_port}"}, None)
            page = data.decode("utf-8", "replace")
            ms = load_matches()
            act = active_match()
            want = gid_q or (f"match_{act['id']}" if act else "")
            opts = ""
            for m_ in reversed(ms):
                value = f"match_{m_['id']}"
                sel = " selected" if want == value else ""
                opts += f'<option value="{value}"{sel}>Match {m_["id"]}: {m_.get("name", "")}</option>'
            if opts:
                page = page.replace(" selected>", ">")
                page = re.sub(r'(<select id="room-select"[^>]*>)', lambda mo: mo.group(1) + opts, page, count=1)
                if want:
                    page = re.sub(r"let activeGid = '[^']*';", f"let activeGid = '{want}';", page, count=1)
            return self.send_html(status, page.encode("utf-8"))
        length = int(self.headers.get("Content-Length", 0) or 0)
        body = self.rfile.read(length) if length else None
        gid = (parse_qs(urlparse(self.path).query).get("game_id") or [""])[0]
        if not gid and body:
            try:
                gid = str(json.loads(body).get("game_id") or "")
            except Exception:  # noqa: BLE001
                gid = ""
        auth = self.headers.get("Authorization", "").strip()
        tok = auth[7:].strip() if auth.lower().startswith("bearer ") else auth
        if gid and tok and gid in question_ids():
            threading.Thread(target=auto_join, args=(gid, tok), daemon=True).start()
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP and k.lower() != "host"}
        headers["Host"] = f"{ARGS.host}:{ARGS.host_port}"
        headers["X-Forwarded-For"] = self.client_address[0]
        if body is not None:
            headers["Content-Length"] = str(len(body))
        try:
            status, resp_headers, data = forward(self.command, self.path, headers, body)
            if (self.command == "POST" and path in ("/api/game/actions", "/api/game/action") and status == 200
                    and gid and tok and gid in question_ids()):
                threading.Thread(target=note_submit, args=(gid, tok, body), daemon=True).start()
            if (self.command == "GET" and path in ("/api/game/state", "/api/game/result") and status == 200
                    and gid and gid in question_ids()):
                data = btc_team_keys(data)  # BTC: teams keyed by numeric id ("53"), as in its JWT "id"
        except Exception as ex:  # noqa: BLE001
            return self.reply(502, {"error": f"host không trả lời: {ex}"})
        self.send_response(status)
        for k, v in resp_headers:
            if k.lower() not in HOP:
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    do_GET = do_POST = do_PUT = do_DELETE = do_OPTIONS = do_HEAD = do_PATCH = handle_any


def main():
    global ARGS
    p = argparse.ArgumentParser()
    p.add_argument("--listen", default="192.168.50.1")
    p.add_argument("--port", type=int, nargs="+", default=[8100], help="một hoặc nhiều cổng, vd: --port 8000 8100")
    p.add_argument("--host", default="192.168.50.1")
    p.add_argument("--host-port", type=int, default=8000)
    p.add_argument("--admin-user", default="admin")
    p.add_argument("--admin-pass", default="procon2026")
    ARGS = p.parse_args()
    (HERE / "matches").mkdir(exist_ok=True)
    threading.Thread(target=autostart_loop, daemon=True).start()
    ThreadingHTTPServer.request_queue_size = 128
    servers = []
    for port in ARGS.port:
        srv = ThreadingHTTPServer((ARGS.listen, port), Handler)
        srv.daemon_threads = True
        servers.append(srv)
    print(f"BTC match server {ARGS.listen}:{ARGS.port} -> host {ARGS.host}:{ARGS.host_port}; "
          f"matches: {[m['id'] for m in load_matches()]}", flush=True)
    for srv in servers[1:]:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    servers[0].serve_forever()


if __name__ == "__main__":
    main()
