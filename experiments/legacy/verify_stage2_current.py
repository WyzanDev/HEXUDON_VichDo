"""Check current-source policy equivalence on saved boundary states."""
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from hexudon.core.models import Board
from hexudon.solvers.planning import day_seed,prepare_solver
from hexudon.solvers.research_v3 import plan_day
from hexudon.core.simulator import next_roads,simulate_day


def main():
    bundle=ROOT/'artifacts/research-next/r12-sa-forecast-all'
    summary=json.loads((bundle/'summary.json').read_text());options=json.loads((ROOT/'configs/portfolio-stage2.json').read_text())['planner']['search']
    # Short coverage day, smallest Reference margin, long expensive day, and
    # a Mock regression. No future observation is passed into the planner.
    targets=[('practice','Q01',5),('practice','Q08',8),('practice','Q03',6),('mock_test','Q06',6)]
    checks=[]
    for group,question,day in targets:
        row=next(r for r in summary['rows'] if (r['group'],r['question'])==(group,question))
        data=json.loads((ROOT/row['run']/'result.json').read_text());board=Board.from_json(data['config']);agents=board.initial_agents(data['agent_types']);history=[];brands=set()
        for previous in data['rows'][:day]:
            result=simulate_day(board,agents,next_roads(board,history),previous['plan']['actions'],board.day_steps[previous['day']]);agents=result.agents;history.append(result.traffic);brands|=result.brands
        wall=time.perf_counter();plan=plan_day(board,agents,next_roads(board,history),board.day_steps[day],
            day=day,traffic_history=history,collected_brands=brands,seed=day_seed(summary['seed'],board,day),search=options)
        expected=data['rows'][day]['plan']['actions'];assert plan.actions==expected,(group,question,day)
        checks.append(dict(group=group,question=question,day=day,actions_match=True,
            action_sha256=hashlib.sha256(json.dumps(expected,separators=(',',':')).encode()).hexdigest(),seconds=time.perf_counter()-wall))
        print(group,question,day,'actions match',round(checks[-1]['seconds'],3),flush=True)
    (ROOT/'artifacts/research-stage2/current-source-equivalence.json').write_text(json.dumps({'checks':checks},indent=2)+'\n')


if __name__=='__main__':main()
