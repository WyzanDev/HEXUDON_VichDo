"""Per-map comparison of the two arms of run_pair.py (TC1 > TC2 > TC3) and the contract's verdict.

    python3 -I experiments/mot-loi-20261221/compare.py
"""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "artifacts/mot-loi-20261221"
NOISE_TC2 = 2      # A/A on the same ghost (H1 step 0): 47/47, 95/96, 154/152


def main() -> None:
    rows = {}
    for line in (OUT / "summary.jsonl").read_text().splitlines():
        r = json.loads(line)
        g = r["game"] if r.get("seed", 1) == 1 else f"{r['game']}-s{r['seed']}"
        rows.setdefault(g, {})[r["arm"]] = r
    tot = {"duo": [0, 0, 0], "one": [0, 0, 0]}
    worse_tc1 = worse_beyond = better = same = 0
    print(f"{'map':12} {'duo':>14} {'one':>14}   one-duo   foreign(duo/one)")
    for g, a in rows.items():
        if "duo" not in a or "one" not in a:
            print(f"{g:12} incomplete")
            continue
        d, o = (a["duo"]["tc1"], a["duo"]["tc2"], a["duo"]["tc3"]), (a["one"]["tc1"], a["one"]["tc2"], a["one"]["tc3"])
        for k in tot:
            tot[k] = [x + y for x, y in zip(tot[k], (d, o)[k == "one"])]
        diff = tuple(y - x for x, y in zip(d, o))
        worse_tc1 += diff[0] < 0
        worse_beyond += diff[0] < 0 or (diff[0] == 0 and diff[1] < -NOISE_TC2)
        better += o > d
        same += o == d
        bad = [x for x in ("duo", "one") if a[x]["invalid_days"] or a[x]["rejected_posts"] or a[x]["missed_selection"]]
        print(f"{g:12} {str(d):>14} {str(o):>14}   {str(diff):12} {a['duo']['foreign_samples']}/{a['one']['foreign_samples']}"
              + (f"  INVALID {bad}" if bad else ""))
    n = sum(1 for a in rows.values() if len(a) == 2)
    print(f"maps {n}: one better {better}, equal {same}, worse {n - better - same}; totals duo {tot['duo']} one {tot['one']}")
    keep = worse_tc1 == 0 and tot["one"][1] - tot["duo"][1] >= -NOISE_TC2
    stop = worse_beyond >= 3
    print(f"contract: TC1 lower on {worse_tc1} maps, worse beyond noise on {worse_beyond} maps -> "
          + ("KEEP one core" if keep and not stop else "STOP: keep M3 as a short side source" if stop else "INCONCLUSIVE"))


if __name__ == "__main__":
    main()
