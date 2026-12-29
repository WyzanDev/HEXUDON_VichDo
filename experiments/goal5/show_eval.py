"""Print eval_all.py result files: final score, slowest day and per-day steps:types/seconds."""
import json
import sys

for path in sys.argv[1:]:
    for d in json.load(open(path))["results"]:
        if "error" in d:
            print(d["label"], "ERROR", d["error"][-200:])
            continue
        days = " ".join(f"{x['steps']}:{x['types']}/{x['seconds']:.0f}s" for x in d["days"])
        print(d["label"], tuple(d["final"]), "max", max(x["seconds"] for x in d["days"]), "|", days)
