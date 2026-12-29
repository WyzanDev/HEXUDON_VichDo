"""Offline whole-game replay using the canonical one-day simulator."""
import argparse, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hexudon_cli.core.day import Board, DayState, Spot, simulate_day

def load_question(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def simulate_game(question, types, plan):
    m=question["map"]; h,w=m["height"],m["width"]
    cells=tuple(x for row in m["cells"] for x in row)
    spots=tuple(Spot(int(s["brand"]),int(s["pos"]),int(s.get("stocks",s.get("stock",1)))) for s in question["spots"])
    board=Board(h,w,cells,spots,int(question["fuelLimits"]),tuple(question["daySteps"]))
    teams=question["teams"]; positions=tuple(map(int,teams[0]["agents"]))
    fuels=tuple([board.fuel_limit]*len(positions)); types=tuple(map(int,types))
    if len(types)!=len(positions) or sum(t==1 for t in types)>1: raise ValueError("types must have one type per agent and at most one refueler")
    prior=[]; per_day=[]; allbrands=set(); daily_sum=servings=0
    if len(plan)!=len(board.day_steps): raise ValueError("plan day count mismatch")
    for d,steps in enumerate(board.day_steps):
        traffic={}
        for p,c in enumerate(cells):
            if c==1:
                v=(prior[-1].get(p,0) if len(prior)>0 else 0)+(prior[-2].get(p,0) if len(prior)>1 else 0)
                traffic[p]="smooth" if v<int(question["busyThreshold"]) else "congested" if v<int(question["jammedThreshold"]) else "jammed"
        st=DayState(d,int(steps),positions,fuels,types,traffic)
        out=simulate_day(board,st,plan[d]); positions=tuple(out["positions"]); fuels=tuple(out["fuels"])
        prior.append(out["road_stay"]); brands=set(out["brands"]); allbrands |= brands; daily_sum+=len(brands); servings+=out["servings"]
        per_day.append({"brands":sorted(brands),"brand_count":len(brands),"servings":out["servings"]})
    return {"per_day":per_day,"totals":{"distinct":len(allbrands),"daily_sum":daily_sum,"servings":servings}}

def main():
    ap=argparse.ArgumentParser(); sub=ap.add_subparsers(dest="cmd",required=True); sc=sub.add_parser("score"); sc.add_argument("--question",required=True); sc.add_argument("--plan",required=True)
    a=ap.parse_args(); q=load_question(a.question); p=json.loads(Path(a.plan).read_text(encoding="utf-8")); result=simulate_game(q,p["types"],p["plan"]); print(json.dumps(result["totals"],sort_keys=True))
if __name__=="__main__": main()
