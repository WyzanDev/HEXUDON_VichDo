"""Profile one saved day; not a new match or a quality benchmark."""
import argparse,cProfile,json,pstats,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from hexudon.core.models import Board,Agent,road_statuses
from hexudon.solvers.research_v3 import plan_day
from hexudon.cover.route_master import ensure_native
from hexudon.patrol.patrol_beam import ensure_native as prepare_beam

p=argparse.ArgumentParser();p.add_argument('--run',type=Path,required=True);p.add_argument('--day',type=int,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
d=json.loads((args.run/'result.json').read_text());b=Board.from_json(d['config']);row=d['rows'][args.day]
agents=[Agent.from_json(a) for a in row['observation']['agents']];roads=road_statuses(row['observation'])
brands=set(x for r in d['rows'][:args.day] for x in r['result']['daily_brands'])
ensure_native();prepare_beam();args.output.mkdir(parents=True,exist_ok=False)
prof=cProfile.Profile();start=time.perf_counter();prof.enable()
plan=plan_day(b,agents,roads,b.day_steps[args.day],collected_brands=brands,seed=row['plan']['day_seed'],refuel_threshold=.25,search=d['planner']['search'],day=args.day)
prof.disable();elapsed=time.perf_counter()-start;prof.dump_stats(str(args.output/'profile.pstats'))
stats=pstats.Stats(prof);functions=[]
for (file,line,name),(cc,nc,tt,ct,callers) in stats.stats.items():functions.append(dict(file=file,line=line,function=name,primitive_calls=cc,calls=nc,self_seconds=tt,cumulative_seconds=ct))
functions.sort(key=lambda x:x['cumulative_seconds'],reverse=True)
report=dict(run=str(args.run),day=args.day,profile_seconds=elapsed,profiling_concurrent_research=True,score=[len(brands|plan.result.brands),len(plan.result.brands),plan.result.servings],same_actions=plan.actions==row['plan']['actions'],top_cumulative=functions[:45],top_self=sorted(functions,key=lambda x:x['self_seconds'],reverse=True)[:35])
(args.output/'summary.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({k:v for k,v in report.items() if k not in ['top_cumulative','top_self']},indent=2))
for r in report['top_self'][:20]:print(round(r['self_seconds'],3),round(r['cumulative_seconds'],3),r['calls'],r['file'].split('/')[-1],r['function'])
