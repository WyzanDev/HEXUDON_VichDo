"""One core (HEXA4U only, HEX_ONE_CORE=1) against hexthi's two cores (HEXA4U + M3), whole games, JP rules, ghost traffic.

Weak-machine setting: both arms on 4 cores (taskset 0-3, --threads 4, nice 10), 1x the day time, the same map, ghost
and seed; arm order alternates per map (ABBA). Finished games are skipped, so a rerun resumes. Foreign CPU load is
sampled during every game and stored with its result. Output: artifacts/mot-loi-20261221/<arm>/<map>/result.json,
summary.jsonl, run.log, manifest-*.json.

    python3 -I experiments/mot-loi-20261221/run_pair.py [--maps NAME ...]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "artifacts/mot-loi-20261221"
JP = ROOT / "experiments/jp-rules-20261218"
H1 = ROOT / "experiments/khoang-cach-brainiac-20261218"
ARMS = {"duo": (ROOT / "versions/hexthi-jp-20261218", []),
        "one": (ROOT / "versions/hexthi-jp-1core-20261221", ["--setenv", "HEX_ONE_CORE=1"])}
JPM = ["jp-r1-1", "jp-r1-2", "jp-r1-3", "jp-r1-4", "jp-r1-5", "jp-r1-6", "jp-rep-1", "jp-rep-2", "jp-rep-3",
       "jp-sf-1", "jp-sf-2", "jp-sf-3", "jp-sf-4", "jp-final-1"]
GAMES = [(m, JP / f"maps/{m}.json", JP / f"ghosts/{m}.json") for m in JPM if m not in ("jp-r1-1", "jp-sf-1")] + [
    ("vn-M20-G1", ROOT / "chung_ket/maps/vn-2026/M20-G1.json", JP / "ghosts/check/M20-G1.json"),
    ("vn-M20-G2", ROOT / "chung_ket/maps/vn-2026/M20-G2.json", H1 / "ghosts/M20-G2.json"),
    ("vn-M20-G3", ROOT / "chung_ket/maps/vn-2026/M20-G3.json", H1 / "ghosts/M20-G3.json")]
CORES, THREADS, NICE = "0-3", 4, 10
FINGERPRINTS = [ARMS["duo"][0] / "solver/duo2_host.py", ARMS["one"][0] / "solver/duo2_host.py",
                ARMS["duo"][0] / "client/hexclient.py", ARMS["one"][0] / "client/hexclient.py",
                ARMS["duo"][0] / "hexa_repo/hexa4u/bin/hexa4u", ARMS["one"][0] / "hexa_repo/hexa4u/bin/hexa4u",
                ARMS["duo"][0] / "alpha/solve", JP / "arena.py", JP / "jp_rules.py", HERE / "arena_arm.py",
                HERE / "run_pair.py", HERE / "CONTRACT.md"]


def md5(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest() if p.exists() else "missing"


def say(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    with open(OUT / "run.log", "a") as f:
        f.write(line + "\n")


def watch(stop: threading.Event, root: int, samples: list) -> None:
    """Every 20 s: the load and the CPU of processes outside this game's process tree (>= 30 %)."""
    while not stop.wait(20):
        try:
            out = subprocess.run(["ps", "-eo", "pid,ppid,pcpu,comm", "--sort=-pcpu"], capture_output=True, text=True).stdout
            procs = [l.split(None, 3) for l in out.splitlines()[1:] if l.strip()]
            kids, ours, grew = {}, {root, os.getpid()}, True
            for pid, ppid, _, _ in procs:
                kids.setdefault(int(ppid), []).append(int(pid))
            todo = [root]
            while todo:
                for k in kids.get(todo.pop(), []):
                    if k not in ours:
                        ours.add(k)
                        todo.append(k)
            foreign = [(c, float(pc)) for pid, _, pc, c in procs
                       if int(pid) not in ours and float(pc) >= 30 and c != "ps"]
            samples.append({"t": time.strftime("%H:%M:%S"), "load": float(open("/proc/loadavg").read().split()[0]),
                            "foreign": foreign[:4]})
        except Exception:
            pass


def play(arm: str, name: str, m: Path, g: Path, seed: int = 1) -> dict | None:
    root, extra = ARMS[arm]
    d = OUT / arm / (name if seed == 1 else f"{name}-s{seed}")
    if (d / "result.json").exists():
        return json.loads((d / "result.json").read_text())
    d.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["nice", "-n", str(NICE), "taskset", "-c", CORES, sys.executable, "-I", str(HERE / "arena_arm.py"),
           "--client-root", str(root), *extra, "--map", str(m), "--env", f"ghost:{g}", "--out", str(d),
           "--scale", "1", "--slack", "0", "--threads", str(THREADS)] + (["--seed", str(seed)] if seed != 1 else [])
    tag = name if seed == 1 else f"{name}-s{seed}"
    say(f"{tag} [{arm}] start")
    samples, stop = [], threading.Event()
    with open(OUT / f"{arm}-{tag}.log", "w") as log:
        p = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT, start_new_session=True)
        th = threading.Thread(target=watch, args=(stop, p.pid, samples), daemon=True)
        th.start()
        p.wait()
        stop.set()
    if not (d / "result.json").exists():
        say(f"{tag} [{arm}] no result.json (exit {p.returncode})")
        return None
    res = json.loads((d / "result.json").read_text())
    (d / "cpu_samples.json").write_text(json.dumps(samples))
    busy = sum(1 for s in samples if s["foreign"])
    row = {"game": name, "seed": seed, "arm": arm, "status": res["status"], "tc1": res["tc1"], "tc2": res["tc2"], "tc3": res["tc3"],
           "missed_selection": res["missed_selection"],
           "invalid_days": [x["day"] for x in res["days"] if not x.get("valid_plan", True)],
           "rejected_posts": len(res.get("rejected_posts") or []), "wall": res["wall_seconds"],
           "foreign_samples": busy, "samples": len(samples)}
    with open(OUT / "summary.jsonl", "a") as f:
        f.write(json.dumps(row) + "\n")
    say(f"{tag} [{arm}] {json.dumps(row)}")
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--maps", nargs="*")
    ap.add_argument("--seeds", nargs="*", type=int, default=[1])
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    games = [x for x in GAMES if not a.maps or x[0] in a.maps]
    man = {"started": time.strftime("%Y-%m-%d %H:%M:%S"), "cores": CORES, "threads": THREADS, "nice": NICE,
           "md5": {str(p.relative_to(ROOT)): md5(p) for p in FINGERPRINTS},
           "games": {n: {"map": str(m.relative_to(ROOT)), "map_md5": md5(m), "ghost": str(g.relative_to(ROOT)),
                         "ghost_md5": md5(g)} for n, m, g in games}}
    man["seeds"] = a.seeds
    (OUT / f"manifest-{time.strftime('%Y%m%d-%H%M%S')}.json").write_text(json.dumps(man, indent=1) + "\n")
    i = 0
    for seed in a.seeds:
        for name, m, g in games:
            for arm in (("duo", "one") if i % 2 == 0 else ("one", "duo")):
                play(arm, name, m, g, seed)
            i += 1
    say("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
