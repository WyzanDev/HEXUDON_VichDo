# FIXED 08/12/2026: starts/spots sampled from plain cells only.
# 40 HEXUDON configs following the official level table (easy/medium/hard/very_hard V1-V2, medium/hard V3).
# Unspecified fields (terrain mix, fuel "recommended", busy/jam, easy brands/capacity) are randomised widely.
# Usage: python3 gen40.py OUTDIR
import json, random, sys, os, csv, collections, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from terrain_lib import terrain
OUT = sys.argv[1]; os.makedirs(OUT, exist_ok=True)
MASTER = random.Random(20261207 + 40)
# level: (W, H, days, sec/day, spots, brands, capacity, agents, select_s, count)
LV = {"easy": (32, 32, 6, 30, 32, None, None, 7, 30, 7), "medium": (20, 20, 7, 45, 20, 16, 4, 4, 45, 7),
      "hard": (26, 26, 8, 45, 26, 24, 5, 5, 45, 7), "very_hard": (32, 32, 10, 45, 32, 32, 5, 5, 45, 7),
      "medium_v3": (24, 24, 7, 60, 24, 18, 5, 5, 90, 6), "hard_v3": (32, 32, 8, 60, 32, 26, 7, 7, 120, 6)}
def make(rng, lv):
    W, H, D, sec, spots, brands, cap, ag, sel, _ = LV[lv]
    if brands is None: brands = rng.choice([16, 24, 32])
    if cap is None: cap = rng.choice([3, 4, 5])
    road, pond, mount = rng.uniform(.05, .45), rng.uniform(.08, .45), rng.uniform(.05, .30)
    lo, hi = W + H, 4 * (W + H)
    pat = rng.choice(["uniform", "uniform", "down", "up", "zigzag"])
    if pat == "uniform": days = [rng.randint(lo, hi) for _ in range(D)]
    elif pat == "down": days = [round(hi + (lo - hi) * i / (D - 1)) for i in range(D)]
    elif pat == "up": days = [round(lo + (hi - lo) * i / (D - 1)) for i in range(D)]
    else: days = [hi - rng.randint(0, (hi - lo) // 4) if i % 2 else lo + rng.randint(0, (hi - lo) // 4) for i in range(D)]
    fuel = int(round((W + H) * math.exp(rng.uniform(math.log(0.7), math.log(5.0)))))
    busy = rng.randint(1, 5); jam = rng.randint(busy + 1, 2 * busy + 2)
    for _ in range(80):
        g, reach = terrain(rng, W, H, road, pond, mount)
        plain = [p for p in reach if g[p] == 0]  # FIX 08/12: starts and udon shops must be on plain (rule; BTC maps)
        if len(reach) >= 0.35 * W * H and len(plain) >= ag + spots + 10: break
    else: raise RuntimeError("terrain")
    pts = rng.sample(plain, ag + spots)
    bl = (list(range(brands)) * (spots // brands + 1))[:spots]; rng.shuffle(bl)
    cfg = {"startsAt": 1794579660.0, "daySeconds": [float(sec)] * D, "daySteps": days,
           "map": {"width": W, "height": H, "cells": [g[r * W:(r + 1) * W] for r in range(H)]},
           "spots": [{"pos": p, "brand": b, "stocks": cap} for p, b in zip(pts[ag:], bl)],
           "agents": pts[:ag], "fuelLimits": fuel, "players": 1, "busyThreshold": busy, "jammedThreshold": jam,
           "agent_selection_time_limit": float(sel)}
    c = collections.Counter(g)
    return cfg, dict(level=lv, size=f"{W}x{H}", days=D, sec_per_day=sec, select_s=sel, agents=ag, spots=spots, brands=brands,
                     capacity=cap, fuel=fuel, fuel_per_wh=round(fuel / (W + H), 2), busy=busy, jam=jam, day_pattern=pat,
                     step_min=min(days), step_max=max(days), road=c[1], pond=c[3], mountain=c[2], plain=c[0])
items = []
for lv in LV:
    for _ in range(LV[lv][9]): items.append(make(random.Random(MASTER.randrange(1 << 30)), lv))
MASTER.shuffle(items); rows = []
for i, (cfg, meta) in enumerate(items, 1):
    n = f"LV{i:02d}"; json.dump(cfg, open(os.path.join(OUT, n + ".json"), "w")); rows.append(dict(name=n, **meta))
with open(os.path.join(OUT, "manifest.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
print(collections.Counter(r["level"] for r in rows))
