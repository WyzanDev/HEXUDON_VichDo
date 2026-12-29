"""Recorded traffic environments: the real road status and the other teams' cars for every day of a real game.

VN 10/12/2026 final: /api/game/config and /api/game/day responses in our client logs (chung_ket/logs/client_logs).
JP 37th KOSEN (Takamatsu): state-dayN.json of the two games in the public KabutoEbi/Procon37_Kyogi runtime folder.
Output: environments/<map>.json = {"source", "players", "days": {day: {"statuses": {cell: 0|1|2}, "others": [...]}}}.
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
VN_MAPS = ROOT / "chung_ket/maps/vn-2026"
LOGS = ROOT / "chung_ket/logs/client_logs"
OUT = HERE / "environments"


def key(cfg: dict) -> str:
    """Fingerprint of the gameplay part of a config (map, spots, starts, days, fuel, thresholds)."""
    m = cfg["map"]
    cells = m["cells"]
    if cells and isinstance(cells[0], list):
        cells = [c for row in cells for c in row]
    agents = [a if isinstance(a, int) else a["pos"] for a in cfg["agents"]]
    part = [m["width"], m["height"], cells, sorted((s["pos"], s["brand"], s["stocks"]) for s in cfg["spots"]),
            agents, list(cfg["daySteps"]), cfg.get("fuelLimits", cfg.get("fuelLimit")), cfg["busyThreshold"],
            cfg["jammedThreshold"]]
    return hashlib.sha256(json.dumps(part).encode()).hexdigest()


def vn() -> dict:
    maps = {key(json.loads(p.read_text())): p.stem for p in sorted(VN_MAPS.glob("*.json"))}
    found: dict[str, dict] = {}
    for path in sorted(LOGS.glob("match_*.log")):
        current = None
        for line in path.open(encoding="utf-8"):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            r = e.get("response")
            if e.get("event") != "HTTP_RESPONSE" or not isinstance(r, dict):
                continue
            if "daySteps" in r and "map" in r and "spots" in r and "agents" in r:
                current = maps.get(key(r))
                if current:
                    found.setdefault(current, {"source": [], "players": r.get("players"), "days": {}})
                    if path.name not in found[current]["source"]:
                        found[current]["source"].append(path.name)
            elif "traffics" in r and current and isinstance(r.get("day"), int):
                found[current]["days"][str(r["day"])] = {
                    "statuses": {str(t["pos"]): int(t["status"]) for t in r["traffics"]},
                    "others": [{"id": o.get("id"), "agents": [{"kind": int(a["kind"]), "pos": int(a["pos"])}
                                                              for a in o["agents"]]} for o in r["others"]],
                    "teams": 1 + len(r["others"]),
                }
    return found


def jp(repo: Path) -> dict:
    runs = {"round1-match1": "match-01", "semifinal-match1": "match-02"}
    out = {}
    for name, run in runs.items():
        d = repo / "match_info/runtime" / run
        setting = json.loads((d / "setting.json").read_text())
        days = {}
        for p in sorted(d.glob("state-day*.json")):
            s = json.loads(p.read_text())
            days[str(s["day"])] = {
                "statuses": {str(t["pos"]): int(t["status"]) for t in s["traffics"]},
                "others": [{"id": o.get("id"), "agents": [{"kind": int(a["kind"]), "pos": int(a["pos"])}
                                                          for a in o["agents"]]} for o in s["others"]],
                "teams": 1 + len(s["others"]),
            }
        out[name] = {"source": [f"KabutoEbi/Procon37_Kyogi@be24aff8 match_info/runtime/{run}"],
                     "players": setting.get("players"), "days": days}
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--jp-repo", type=Path, help="downloaded KabutoEbi/Procon37_Kyogi tree (match_info/...)")
    a = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    envs = {f"vn-{k}": v for k, v in vn().items()}
    if a.jp_repo:
        envs.update({f"jp-{k}": v for k, v in jp(a.jp_repo).items()})
    for name, env in sorted(envs.items()):
        (OUT / f"{name}.json").write_text(json.dumps(env, indent=1) + "\n")
        days = sorted(int(d) for d in env["days"])
        print(f"{name:24s} players={env['players']} days={days} sources={len(env['source'])}")


if __name__ == "__main__":
    main()
