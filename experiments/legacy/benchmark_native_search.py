"""Measure Python vs C++ on identical archived day-start states."""
import argparse,hashlib,json,sys,time,resource,os
from pathlib import Path
ROOT=next(p for p in Path(__file__).resolve().parents if (p/'benchmarks/comparison-v1/dataset.json').exists())
sys.path.insert(0,str(ROOT))
from hexudon.core.models import Board,Agent,road_statuses
from hexudon.solvers.research_v3 import plan_day
from hexudon.cover.route_master import ensure_native as master
from hexudon.patrol.patrol_beam import ensure_native as beam
from hexudon.native.native_search import ensure_native as native


def cpu():
    c=resource.getrusage(resource.RUSAGE_CHILDREN)
    return time.process_time()+c.ru_utime+c.ru_stime


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run',type=Path,required=True);p.add_argument('--day',type=int,required=True)
    p.add_argument('--mode',choices=['python','native'],required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--search',type=Path)
    p.add_argument('--repeats',type=int,default=1);p.add_argument('--timing-context',default='unspecified')
    args=p.parse_args();assert args.repeats>0 and not args.output.exists()
    data=json.loads((args.run/'result.json').read_text());board=Board.from_json(data['config']);row=data['rows'][args.day]
    agents=[Agent.from_json(a) for a in row['observation']['agents']];roads=road_statuses(row['observation'])
    brands={x for r in data['rows'][:args.day] for x in r['result']['daily_brands']}
    history=[]
    from collections import Counter
    for r in data['rows'][:args.day]:history.append(Counter({int(k):v for k,v in r['result']['traffic_counts'].items()}))
    search=json.loads(args.search.read_text()) if args.search else dict(data['planner']['search'])
    search['native_search']=args.mode=='native'
    master();beam();binary=native()
    results=[]
    for index in range(args.repeats):
        start,clock=time.perf_counter(),cpu()
        result=plan_day(board,agents,roads,board.day_steps[args.day],collected_brands=brands,
                        refuel_threshold=.25,seed=row['plan']['day_seed'],search=search,
                        day=args.day,traffic_history=history)
        results.append({'wall_seconds':time.perf_counter()-start,'cpu_seconds':cpu()-clock,
                        'actions_sha256':hashlib.sha256(json.dumps(result.actions,separators=(',',':')).encode()).hexdigest(),
                        'same_actions_as_saved':result.actions==row['plan']['actions'],
                        'score':[len(brands|result.result.brands),len(result.result.brands),result.result.servings],
                        'native':result.diagnostics['base'].get('native_search')})
        output=dict(mode=args.mode,run=str(args.run),day=args.day,seed=row['plan']['day_seed'],search=search,
                    timing_context=args.timing_context,affinity=sorted(os.sched_getaffinity(0)),
                    source_sha256={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in [ROOT/'hexudon/coordinated.py',ROOT/'hexudon/native_search.py',ROOT/'hexudon/native/src/search_accel.cpp']},
                    binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),results=results)
        args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(output,indent=2)+'\n')
        print(args.mode,args.day,results[-1],flush=True)


if __name__=='__main__':main()
