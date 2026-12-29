"""Build, invoke and independently verify the offline C++ game planner."""
import argparse, glob, json, os, shutil, subprocess, sys
from pathlib import Path
from fullgame import load_question, simulate_game

ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/"src/hexudon_solver/alns/hexplan.cpp"
BIN=ROOT/"build/alns/hexplan.exe"

def ensure_binary():
    BIN.parent.mkdir(parents=True,exist_ok=True)
    if not BIN.exists() or BIN.stat().st_mtime < SRC.stat().st_mtime:
        compiler=shutil.which("g++")
        if not compiler: raise RuntimeError("g++ is required")
        subprocess.run([compiler,"-O3","-march=native","-std=c++17","-pthread","-static-libgcc","-static-libstdc++",str(SRC),"-o",str(BIN)],check=True)

def convert(q,path):
    m=q["map"]; cells=[x for row in m["cells"] for x in row]; spots=q["spots"]
    with open(path,"w",encoding="utf-8") as f:
        f.write(f"{m['height']} {m['width']} {len(spots)} {q['fuelLimits']} {q['busyThreshold']} {q['jammedThreshold']} {len(q['daySteps'])} {len(q['teams'][0]['agents'])}\n")
        f.write(" ".join(map(str,cells))+"\n")
        for s in spots:f.write(f"{s['pos']} {s['brand']} {s['stocks']}\n")
        f.write(" ".join(map(str,q['daySteps']))+"\n")
        f.write(" ".join(map(str,q['teams'][0]['agents']))+"\n")

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--questions",nargs="+",required=True); ap.add_argument("--time",type=float,default=60); ap.add_argument("--threads",type=int,default=1); ap.add_argument("--seed",type=int,default=1); ap.add_argument("--out",required=True); ap.add_argument("--verbose",action="store_true"); ap.add_argument("--leaderboard",type=Path,help="optional local leaderboard JSON; omit when running shared synthetic benchmarks"); ap.add_argument("--exclude-team",help="optional team ID to exclude from local leaderboard comparison"); a=ap.parse_args(); ensure_binary()
    files=[]
    for pat in a.questions: files.extend(glob.glob(pat))
    out=Path(a.out); out.mkdir(parents=True,exist_ok=True); scores=json.loads(a.leaderboard.read_text(encoding="utf-8")) if a.leaderboard else {}; rows=[]
    for qpath in sorted(set(files)):
        q=load_question(qpath); name=Path(qpath).stem; inp=out/(name+".game.txt"); dest=out/(name+".plan.json"); convert(q,inp)
        cmd=[str(BIN),"--input",str(inp),"--out",str(dest),"--time",str(a.time),"--threads",str(a.threads),"--seed",str(a.seed)]
        if a.verbose: cmd.append("--verbose")
        run=subprocess.run(cmd,check=True,capture_output=True,text=True)
        if a.verbose: (out/(name+".log")).write_text(run.stderr,encoding="utf-8")
        plan=json.loads(dest.read_text(encoding="utf-8")); result=simulate_game(q,plan["types"],plan["plan"]); actual=result["totals"]
        if actual!=plan["score"]: raise RuntimeError(f"score mismatch {name}: solver={plan['score']} replay={actual}")
        key=name.split("_")[-1]; group=scores.get(key,{})
        max_daily=max((v["cumulative_daily_types"] for team,v in group.items() if team!=a.exclude_team),default=-1)
        best=max((v["total_servings"] for team,v in group.items() if team!=a.exclude_team and v["cumulative_daily_types"]==max_daily),default=None)
        rows.append((name,actual,best,actual["servings"]-best if best is not None else None))
    lines=["question | our (distinct, daily, servings) | leaderboard best servings | diff"]
    for n,s,b,d in rows:lines.append(f"{n} | ({s['distinct']}, {s['daily_sum']}, {s['servings']}) | {b if b is not None else 'N/A'} | {f'{d:+d}' if d is not None else 'N/A'}")
    table="\n".join(lines)
    print(table)
    (out/"table.txt").write_text(table+"\n",encoding="utf-8")
if __name__=="__main__":main()
