#!/usr/bin/env python3
"""Bảng kết quả của test_trongtai.sh:  python3 tt_summary.py host/tt_runs/<giờ>   (ghi KET_QUA.md trong thư mục đó)."""
import json
import sys
from collections import defaultdict
from pathlib import Path

T = Path(sys.argv[1])
rows = []
lines = (T / "runs.tsv").read_text().splitlines()[1:]
for ln in lines:
    rid, mp, src, mode, rep, gid = (ln.split("\t") + [""] * 6)[:6]
    r = {"id": rid, "map": mp, "src": src, "mode": mode, "rep": rep, "gid": gid, "tc": None}
    f = T / "storage" / "replays" / f"{gid}.json"
    try:
        d = json.loads(f.read_text())
        det = (d.get("result") or {}).get("detail", {}).get("tt")
        if det:
            r["tc"] = (det["distinct_types"], det["cumulative_daily_types"], det["total_servings"])
            r["days"] = f"{det.get('days_submitted')}/{d.get('total_days')}"
    except (OSError, ValueError):
        pass
    logf = T / f"run_{rid}" / "state" / "arbiter.jsonl"
    picks, late, worst = defaultdict(int), 0, None
    try:
        for x in logf.read_text().splitlines():
            e = json.loads(x)
            if "day" not in e:
                continue
            if e.get("mode") == "duo":
                picks[e.get("pick")] += 1
                # as on two machines: the slower solver of the window, the round trip, the judge, printing
                used = max(e.get("t_hexa") or 0, e.get("t_alns") or 0) + 0.3 + (e.get("t_judge") or 0) + 0.2
                spare = e.get("B", 0) - used
            else:
                spare = e.get("B", 0) - (e.get("elapsed") or 0)
            worst = spare if worst is None else min(worst, spare)
            if spare < 0:
                late += 1
    except (OSError, ValueError):
        pass
    r["picks"] = dict(picks)
    r["spare"] = worst
    rows.append(r)

out = ["# Kết quả trọng tài HEXA4U + ALNS (một đội, tuần tự)", "",
       f"Thư mục: `{T}`", "",
       "| map | xe theo | lần | ALNS một mình | HEXA4U một mình | Trọng tài | Trọng tài chọn (ngày) |",
       "|---|---|---|---|---|---|---|"]
groups = defaultdict(dict)
for r in rows:
    groups[(r["map"], r["src"], r["rep"])][r["mode"]] = r
fmt = lambda r: ("/".join(map(str, r["tc"])) + ("" if r.get("days", "").split("/")[0] == r.get("days", "").split("/")[-1] else f" ({r['days']} ngày)")) if r and r.get("tc") else "—"
tot = defaultdict(lambda: [0, 0, 0])
cnt = defaultdict(int)
for (mp, src, rep), g in sorted(groups.items()):
    duo = g.get("duo")
    picks = ", ".join(f"{k} {v}" for k, v in sorted((duo or {}).get("picks", {}).items(), key=lambda kv: str(kv[0]))) or "—"
    out.append(f"| {mp} | {src} | {rep} | {fmt(g.get('alns'))} | {fmt(g.get('hexa'))} | {fmt(duo)} | {picks} |")
    for m in ("alns", "hexa", "duo"):
        r = g.get(m)
        if r and r.get("tc"):
            for i in range(3):
                tot[(src, m)][i] += r["tc"][i]
            cnt[(src, m)] += 1
REAL = {"LV31": "Q01: vu 32/320/863 · huy 32/320/847 · luc 32/320/845",
        "LV05": "Q02: vu 32/320/877 · huy 32/320/864 · luc 32/320/860"}
seen = sorted({r["map"] for r in rows if r["map"] in REAL})
if seen:
    out += ["", "Trận thật match 103 (cùng traffic của luc và vu; chỉ so được với bản đầy đủ 10 ngày):", ""]
    out += [f"- {mp} {REAL[mp]}" for mp in seen]
out += ["", "## Cộng dồn theo nguồn chọn xe", "", "| xe theo | kiểu | số trận | ΣTC1 | ΣTC2 | ΣTC3 |", "|---|---|---|---|---|---|"]
for (src, m), v in sorted(tot.items()):
    out.append(f"| {src} | {m} | {cnt[(src, m)]} | {v[0]} | {v[1]} | {v[2]} |")
out += ["", "## Thời gian",
        "Cột dư = giây còn lại trước hạn thật của ngày, ngày sát nhất. Trọng tài: solver chậm hơn của cửa sổ + 0,3 s mạng + phần chấm + 0,2 s, như khi 2 máy chạy song song.", "",
        "| match | map | xe theo | kiểu | dư ít nhất (s) |", "|---|---|---|---|---|"]
for r in rows:
    out.append(f"| {r['id']} | {r['map']} | {r['src']} | {r['mode']} | "
               f"{'—' if r['spare'] is None else round(r['spare'], 2)} |")
text = "\n".join(out) + "\n"
(T / "KET_QUA.md").write_text(text, encoding="utf-8")
print(text)
