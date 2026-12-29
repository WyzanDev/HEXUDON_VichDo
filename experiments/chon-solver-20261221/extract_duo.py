"""Per-day head-to-head of the planners inside hexthi's judge (JP-rules arena) and inside our final-day arbiter.

hexthi on one machine (duo2_host.plan_day_2m, mode 1m): the HEXA4U pool (A, A2..A4: four runs, threads/4 each) runs
for half of the solver time, then M3 (B, all threads) for the other half; each candidate's today (b0 brands, s0
servings) is an exact replay from the same morning. Our arbiter (chung_ket/toi, 10/12): HEXA4U and ALNS on two
machines at the same time. Writes artifacts/chon-solver-20261221/duo_days.jsonl and arbiter_days.jsonl, prints tables.

    python3 -I experiments/chon-solver-20261221/extract_duo.py
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "artifacts/chon-solver-20261221"
RUNS = [("bench", p) for p in sorted((ROOT / "artifacts/jp-rules-20261218/brainiac").glob("*/result.json"))] + \
       [("h1", p) for p in sorted((ROOT / "artifacts/khoang-cach-brainiac-20261218/step0").glob("*/result.json"))]
LINE = re.compile(r"^DUO2 day (\d+): (\{.*\})\s*$")


def today(c: dict) -> tuple:
    return (c["b0"], c["s0"])


def duo_rows() -> list[dict]:
    rows = []
    for src, res in RUNS:
        game = res.parent.name
        if "." in game:          # aborted runs kept aside
            continue
        meta = json.loads(res.read_text())["meta"]
        logs = sorted(res.parent.glob("client_runs/*/run-*/hexa_state/*.log"))
        for lg in logs:
            for line in lg.read_text(errors="replace").splitlines():
                m = LINE.match(line)
                if not m:
                    continue
                d, info = int(m.group(1)), json.loads(m.group(2))
                cands = {k: v for k, v in info.items() if isinstance(v, dict) and "b0" in v}
                a = {k: v for k, v in cands.items() if k[0] == "A"}
                b = cands.get("B")
                row = {"src": src, "game": game, "env": meta["env"].split(":")[0], "day": d,
                       "names": sorted(cands), "pick": info.get("pick"), "todayPick": info.get("todayPick"),
                       "tA": info.get("tA"), "tB": info.get("tB"), "cutB": info.get("cutB"),
                       "a_best": max(today(v) for v in a.values()) if a else None,
                       "a_main": today(a["A"]) if "A" in a else None,
                       "b": today(b) if b else None,
                       "a_best_v": max(v["v"] for v in a.values()) if a else None,
                       "b_v": b["v"] if b else None}
                rows.append(row)
    return rows


def arbiter_rows() -> list[dict]:
    f = ROOT / "chung_ket/logs/trongtai_state/arbiter.jsonl"
    rows = []
    for line in f.read_text().splitlines():
        r = json.loads(line)
        if "hexa" in r and "alns" in r:
            rows.append({"game": r["game"][:8], "day": r["day"], "t": r["t"], "hexa": today(r["hexa"]),
                         "alns": today(r["alns"]), "hexa_v": r["hexa"]["v"], "alns_v": r["alns"]["v"],
                         "pick": r.get("pick"), "t_hexa": r.get("t_hexa"), "t_alns": r.get("t_alns")})
    return rows


def tally(pairs: list[tuple]) -> dict:
    """pairs of (x, y) comparable tuples: x better / equal / y better, and mean differences per field."""
    w = sum(1 for x, y in pairs if x > y)
    e = sum(1 for x, y in pairs if x == y)
    n = len(pairs)
    md = [round(sum(x[i] - y[i] for x, y in pairs) / n, 3) for i in range(len(pairs[0][0]))] if n else []
    return {"n": n, "first_better": w, "equal": e, "second_better": n - w - e, "mean_diff": md}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    duo = duo_rows()
    (OUT / "duo_days.jsonl").write_text("".join(json.dumps(r) + "\n" for r in duo))
    arb = arbiter_rows()
    (OUT / "arbiter_days.jsonl").write_text("".join(json.dumps(r) + "\n" for r in arb))
    both = [r for r in duo if r["b"] and r["a_best"]]
    print(f"hexthi days: {len(duo)} from {len({(r['src'], r['game']) for r in duo})} games; with B and A: {len(both)}; "
          f"B absent: {sum(1 for r in duo if not r['b'])} (cutB {sorted({str(r['cutB']) for r in duo if not r['b']})})")
    for label, sel in (("all", both), ("JP maps", [r for r in both if r["game"].startswith("jp")]),
                       ("VN maps", [r for r in both if r["game"].startswith("vn")])):
        print(f"  [{label}] today (brands, servings): HEXA4U pool best vs M3 {tally([(r['a_best'], r['b']) for r in sel])}")
        print(f"  [{label}] today: HEXA4U main run A vs M3 {tally([(r['a_main'], r['b']) for r in sel if r['a_main']])}")
        print(f"  [{label}] judge two-day value: pool best vs M3 {tally([(tuple(r['a_best_v']), tuple(r['b_v'])) for r in sel])}")
    fam = {}
    for r in duo:
        k = (r["pick"] or "?")[0]
        fam[k] = fam.get(k, 0) + 1
    print(f"  judge picks by family: {fam}")
    print(f"final 10/12 arbiter days: {len(arb)}")
    print(f"  today (brands, servings): HEXA4U vs ALNS {tally([(r['hexa'], r['alns']) for r in arb])}")
    print(f"  judge two-day value: HEXA4U vs ALNS {tally([(tuple(r['hexa_v']), tuple(r['alns_v'])) for r in arb])}")
    pk = {}
    for r in arb:
        pk[r["pick"]] = pk.get(r["pick"], 0) + 1
    print(f"  picks: {pk}")


if __name__ == "__main__":
    main()
