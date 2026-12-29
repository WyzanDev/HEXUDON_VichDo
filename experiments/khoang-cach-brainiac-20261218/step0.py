#!/usr/bin/env python3
"""H1 step 0 driver (CONTRACT.md): wait until the JP-rules benchmark has ended, make the two missing ghosts, then
  phase 1: for each screening map, one game with the instrumented hexthi copy (arena_h1.py), then the true-traffic
           oracle on it (oracle.py --traffic true);
  phase 2: the forecast control on every game of phase 1 (oracle.py --traffic forecast), unless --no-forecast.
Resumable: a game with result.json, or an oracle with its json, is not run again.

    python3 -I step0.py [--wait-pid PID] [--out DIR] [--only NAME ...] [--seconds 20] [--no-forecast]

Exit code 2 when a game leaves no candidate dumps (the pipeline is broken: stop rather than spend the night).
A game whose rebuilt day chain disagrees with the client's mornings stops the oracles (not the games): the oracle's
model of the arena would be wrong, and the games are still worth having for a corrected rerun.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
JP = ROOT / "experiments/jp-rules-20261218"
VN = ROOT / "chung_ket/maps/vn-2026"
H1 = ROOT / "versions/hexthi-jp-20261218-h1"
BENCH = ROOT / "artifacts/jp-rules-20261218/brainiac"
# shortest first, so a broken pipeline shows within the first half hour
GAMES = [
    ("jp-r1-2", JP / "maps/jp-r1-2.json", JP / "ghosts/jp-r1-2.json"),
    ("vn-M20-G1", VN / "M20-G1.json", JP / "ghosts/check/M20-G1.json"),
    ("jp-sf-2", JP / "maps/jp-sf-2.json", JP / "ghosts/jp-sf-2.json"),
    ("vn-M20-G2", VN / "M20-G2.json", HERE / "ghosts/M20-G2.json"),
    ("jp-final-1", JP / "maps/jp-final-1.json", JP / "ghosts/jp-final-1.json"),
    ("vn-M20-G3", VN / "M20-G3.json", HERE / "ghosts/M20-G3.json"),
]
FINGERPRINTS = [H1 / "solver/duo2_host.py", H1 / "client/hexclient.py", H1 / "hexa_repo/hexa4u/bin/hexa4u",
                H1 / "alpha/solve", H1 / "hexa_repo/hexa5/duo.py", H1 / "hexa_repo/hexa/game.py",
                H1 / "hexa_repo/src/hexudon_cli/core/day.py", JP / "arena.py", JP / "jp_rules.py", JP / "ghosts_jp.py",
                HERE / "arena_h1.py", HERE / "oracle.py", HERE / "step0.py", HERE / "CONTRACT.md"]


def md5(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest() if p.exists() else "missing"


def say(out: Path, msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    with open(out / "step0.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def run(cmd: list, log: Path) -> int:
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"\n$ {' '.join(str(c) for c in cmd)}\n")
        f.flush()
        return subprocess.run([str(c) for c in cmd], stdout=f, stderr=subprocess.STDOUT).returncode


def make_ghosts(out: Path) -> None:
    sys.path.insert(0, str(JP))
    import ghosts_jp
    ghosts_jp.HERE = HERE   # write to this experiment's ghosts/, never to the benchmark's
    (HERE / "ghosts").mkdir(exist_ok=True)
    for name, m, g in GAMES:
        if not g.exists() and g.parent == HERE / "ghosts":
            say(out, f"ghost {g.name}: {ghosts_jp.make(m)}")


def oracle(out: Path, name: str, m: Path, g: Path, traffic: str, seconds: float) -> dict | None:
    d = out / name
    f = d / ("oracle.json" if traffic == "true" else "oracle_forecast.json")
    if not f.exists():
        say(out, f"{name}: oracle ({traffic} traffic)")
        run([sys.executable, "-I", HERE / "oracle.py", "--run", d, "--map", m, "--ghost", g, "--traffic", traffic,
             "--seconds", seconds], out / f"{name}.log")
    if not f.exists():
        say(out, f"{name}: oracle ({traffic} traffic) failed, see {name}.log")
        return None
    s = json.loads(f.read_text())["summary"]
    say(out, f"{name}: oracle ({traffic} traffic) {json.dumps(s)}")
    return s


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wait-pid", type=int)
    ap.add_argument("--out", type=Path, default=ROOT / "artifacts/khoang-cach-brainiac-20261218/step0")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--seconds", type=float, default=20.0)
    ap.add_argument("--no-forecast", action="store_true")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    if a.wait_pid:
        say(a.out, f"waiting for process {a.wait_pid} (the JP-rules benchmark) to end")
        while Path(f"/proc/{a.wait_pid}").exists():
            time.sleep(30)
        say(a.out, "benchmark ended")
    make_ghosts(a.out)
    games = [g for g in GAMES if not a.only or g[0] in a.only]
    manifest = {"started": time.strftime("%Y-%m-%d %H:%M:%S"), "seconds": a.seconds,
                "md5": {str(p.relative_to(ROOT)): md5(p) for p in FINGERPRINTS},
                "games": {n: {"map": str(m.relative_to(ROOT)), "map_md5": md5(m), "ghost": str(g.relative_to(ROOT)),
                              "ghost_md5": md5(g)} for n, m, g in games}}
    (a.out / f"manifest-{time.strftime('%Y%m%d-%H%M%S')}.json").write_text(json.dumps(manifest, indent=1) + "\n")
    rows: dict = {}
    oracle_ok = True
    for name, m, g in games:
        d = a.out / name
        if not (d / "result.json").exists():
            say(a.out, f"{name}: game")
            run([sys.executable, "-I", HERE / "arena_h1.py", "--map", m, "--env", f"ghost:{g}", "--out", d,
                 "--scale", "2", "--slack", "5"], a.out / f"{name}.log")
        if not (d / "result.json").exists():
            say(a.out, f"{name}: no result.json; next game")
            continue
        res = json.loads((d / "result.json").read_text())
        n_dumps = len(list(d.glob("client_runs/*/run-*/hexa_state/h1_cands/day-*.json")))
        bad = [x["day"] for x in res.get("days", []) if not x.get("valid_plan", True)]
        rows[name] = {"game": [res.get("tc1"), res.get("tc2"), res.get("tc3")], "dumps": n_dumps,
                      "invalid_days": bad, "rejected_posts": len(res.get("rejected_posts") or [])}
        bench = BENCH / name / "result.json"
        if bench.exists() and json.loads(bench.read_text())["meta"]["env"].startswith("ghost:"):
            b = json.loads(bench.read_text())
            rows[name]["benchmark_same_ghost"] = [b.get("tc1"), b.get("tc2"), b.get("tc3")]
        say(a.out, f"{name}: {json.dumps(rows[name])}, wall {res.get('wall_seconds')} s")
        if n_dumps == 0:
            say(a.out, f"{name}: no candidate dumps, the pipeline is broken; stopping")
            return 2
        if oracle_ok:
            s = oracle(a.out, name, m, g, "true", a.seconds)
            if s is not None:
                rows[name]["true"] = s
                if s["chain_mismatch_days"]:
                    oracle_ok = False
                    say(a.out, f"{name}: the rebuilt chain disagrees with the client on days {s['chain_mismatch_days']}"
                               "; no more oracles, the games go on")
        (a.out / "summary.json").write_text(json.dumps(rows, indent=1) + "\n")
    if oracle_ok and not a.no_forecast:
        for name, m, g in games:
            if "true" in rows.get(name, {}):
                s = oracle(a.out, name, m, g, "forecast", a.seconds)
                if s is not None:
                    rows[name]["forecast"] = s
                (a.out / "summary.json").write_text(json.dumps(rows, indent=1) + "\n")
    for key in ("true", "forecast"):
        got = [r[key] for r in rows.values() if key in r]
        if got:
            tot = [round(sum(s["cross_sum"][i] for s in got), 2) for i in range(3)]
            pos = sum(1 for s in got if s["cross_sum"][1] > 0)
            say(a.out, f"done ({key} traffic): {len(got)} games, cross-fitted gain (TC1, TC2, TC3) summed {tot}, "
                       f"TC2 gain > 0 on {pos} games")
    return 0


if __name__ == "__main__":
    sys.exit(main())
