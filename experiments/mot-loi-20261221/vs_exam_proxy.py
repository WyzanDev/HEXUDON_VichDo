"""One-core runs of run_pair.py against the exam proxy: hexthi duo at 8 threads, 2x day time + 5 s, same ghosts
(artifacts/jp-rules-20261218/brainiac and H1 step 0, A/A pairs averaged). Seeds of the one-core arm are averaged.

    python3 -I experiments/mot-loi-20261221/vs_exam_proxy.py [--arm one] [--tag DIRNAME]
"""
from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
A = ROOT / "artifacts"


def ref() -> dict:
    out = collections.defaultdict(list)
    for l in (A / "jp-rules-20261218/brainiac/summary.jsonl").read_text().splitlines():
        r = json.loads(l)
        if r["env"] == "ghost":
            out[r["game"]].append((r["tc1"], r["tc2"], r["tc3"]))
    s0 = json.loads((A / "khoang-cach-brainiac-20261218/step0/summary.json").read_text())
    for k, v in s0.items():
        res = json.loads((A / f"khoang-cach-brainiac-20261218/step0/{k}/result.json").read_text())
        out[k].append((res["tc1"], res["tc2"], res["tc3"]))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--summary", default=str(A / "mot-loi-20261221/summary.jsonl"))
    ap.add_argument("--arm", default="one")
    a = ap.parse_args()
    mine = collections.defaultdict(list)
    for l in Path(a.summary).read_text().splitlines():
        r = json.loads(l)
        if r["arm"] == a.arm:
            mine[r["game"]].append((r["tc1"], r["tc2"], r["tc3"]))
    rf = ref()
    mean = lambda v: [sum(x[i] for x in v) / len(v) for i in range(3)]
    tot, worse = [0.0, 0.0, 0.0], 0
    print(f"{'map':12} {'exam proxy':>22} {'mine':>22}  diff")
    for g in sorted(mine):
        if g not in rf:
            continue
        r, m = mean(rf[g]), mean(mine[g])
        d = [y - x for x, y in zip(r, m)]
        tot = [t + x for t, x in zip(tot, d)]
        worse += d[0] < 0 or (d[0] == 0 and d[1] < -2)
        f = lambda v: "/".join(f"{x:.1f}" for x in v)
        print(f"{g:12} {f(r):>22} {f(m):>22}  {f(d)}   (n={len(rf[g])}/{len(mine[g])})")
    print(f"total diff TC1/TC2/TC3: {'/'.join(f'{x:.1f}' for x in tot)}; maps worse beyond noise: {worse}")


if __name__ == "__main__":
    main()
