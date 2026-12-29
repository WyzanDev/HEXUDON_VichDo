#!/usr/bin/env python3
"""Tạo một "match" kiểu BTC trên host local: mỗi map là một câu (question) = một trận nhiều đội có game_id uuid.

  python3 create_match.py 101 LV01-LV05 huy,luc,ban
  python3 create_match.py 102 LV03,LV07 huy,luc --name "Bang B"
  python3 create_match.py 900 LV26 doi_a,doi_b --day-seconds 8 --days 3 --selection 10   (thử nhanh)

Map lấy trong host/maps/<--dir> (mặc định level40_v2). Ghi lan/matches/<id>.json; btc_match_server.py đọc file này.
Đội chơi:  python online_pvp_client.py <id> TOKEN
"""
from __future__ import annotations

import argparse
import json
import re
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOST_ROOT = HERE.parent / "hexudon_host_20261207"


def call(server, path, data=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(server + path, data=json.dumps(data).encode() if data is not None else None,
                                 headers=headers, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as ex:
        return json.loads(ex.read() or b"{}")


def expand_maps(spec: str) -> list[str]:
    out = []
    for part in [p.strip() for p in spec.split(",") if p.strip()]:
        m = re.fullmatch(r"([A-Za-z]*)(\d+)-([A-Za-z]*)(\d+)", part)
        if m:
            prefix, a, _, b = m.group(1) or "LV", int(m.group(2)), m.group(3), int(m.group(4))
            width = len(m.group(2))
            out += [f"{prefix}{i:0{width}d}" for i in range(a, b + 1)]
        else:
            out.append(part)
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("match_id", type=int)
    p.add_argument("maps", help="vd LV01-LV05 hoặc LV03,LV07")
    p.add_argument("teams", help="tên đội, cách nhau dấu phẩy: huy,luc,ban")
    p.add_argument("--name", default=None)
    p.add_argument("--dir", default="level40_v2", help="thư mục map trong host/maps")
    p.add_argument("--server", default="http://192.168.50.1:8000", help="host (cổng 8000)")
    p.add_argument("--admin-user", default="admin")
    p.add_argument("--admin-pass", default="procon2026")
    p.add_argument("--day-seconds", type=float, default=None, help="thử nhanh: đặt số giây mỗi ngày")
    p.add_argument("--days", type=int, default=None, help="thử nhanh: chỉ giữ N ngày đầu")
    p.add_argument("--selection", type=float, default=None, help="thử nhanh: giây chọn xe")
    p.add_argument("--players", type=int, default=None, help="số đội ghi trong config (mặc định: số đội chơi)")
    a = p.parse_args()

    reg = HERE / "matches" / f"{a.match_id}.json"
    if reg.exists():
        raise SystemExit(f"Match {a.match_id} đã có ({reg}); chọn số khác.")
    teams = [t.strip() for t in a.teams.split(",") if t.strip()]
    adm = call(a.server, "/api/auth/login", {"username": a.admin_user, "password": a.admin_pass}).get("token")
    if not adm:
        raise SystemExit("Không đăng nhập được admin trên host.")
    known = {u["username"] for u in call(a.server, "/api/admin/users", token=adm).get("users", [])}
    missing = [t for t in teams if t not in known]
    if missing:
        raise SystemExit(f"Chưa có tài khoản: {missing}")

    questions = []
    for order, name in enumerate(expand_maps(a.maps), 1):
        f = HOST_ROOT / "maps" / a.dir / f"{name}.json"
        if not f.is_file():
            raise SystemExit(f"Không thấy map {f}")
        cfg = json.loads(f.read_text(encoding="utf-8"))
        if a.days:
            cfg["daySteps"] = cfg["daySteps"][:a.days]
            cfg["daySeconds"] = cfg["daySeconds"][:a.days]
        if a.day_seconds:
            cfg["daySeconds"] = [a.day_seconds] * len(cfg["daySteps"])
        if a.selection:
            cfg["agent_selection_time_limit"] = a.selection
        gid = str(uuid.uuid4())
        r = call(a.server, "/api/host/init-match", {"game_id": gid, "map_data": cfg, "teams": teams,
                                                    "is_practice": False}, token=adm)
        if not r.get("ok"):
            raise SystemExit(f"Tạo câu {name} lỗi: {r}")
        qname = f"Q{order:02d}"
        questions.append({"id": gid, "name": qname, "order": order, "map": f"{a.dir}/{name}",
                          "question_data": {**cfg, "game_id": gid, "players": a.players or len(teams)}})
        print(f"  {qname}  {a.dir}/{name}  game_id={gid}")
    reg.parent.mkdir(exist_ok=True)
    reg.write_text(json.dumps({"id": a.match_id, "name": a.name or f"Match {a.match_id}", "team_names": teams,
                               "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "questions": questions},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"✓ Match {a.match_id}: {len(questions)} câu, đội {teams}. Mỗi câu tự bắt đầu khi đủ đội.")
    print(f"  Đội chơi: python online_pvp_client.py {a.match_id} TOKEN")


if __name__ == "__main__":
    main()
