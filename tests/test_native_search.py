from copy import deepcopy
import random

from hexudon.core.models import Board,Spot
from hexudon.solvers.hybrid import Decoder
from hexudon.solvers.coordinated import repair, plan_day
from hexudon.native.native_search import NativeSearch,ensure_native


def test_native_repair_matches_python_decisions_and_rng_on_random_fleets():
    for seed in range(30):
        rng=random.Random(seed)
        cells=[rng.randrange(3) for _ in range(40)]
        points=sorted(rng.sample(range(40),14))
        for p in points:cells[p]=0
        starts=[0,9,20,39]
        for p in starts:cells[p]=0
        spots={p:Spot(p,rng.randrange(5),rng.randrange(1,5)) for p in points}
        board=Board(8,5,cells,spots,starts,25,[35],3,5)
        roads={p:rng.randrange(3) for p,t in enumerate(cells) if t==1}
        agents=board.initial_agents([1,0,0,0])
        py=Decoder(board,agents,roads,35,set(),.25)
        cpp=Decoder(board,agents,roads,35,set(),.25)
        cpp.native_search=NativeSearch(cpp)
        rows=[[],*[rng.sample(points,rng.randrange(1,8)) for _ in range(3)]]
        removed=rng.choices(points,k=6)
        first,second=random.Random(seed+11),random.Random(seed+11)
        other=deepcopy(rows)
        expected=repair(rows,removed,py,first)
        actual=repair(other,removed,cpp,second)
        assert actual==expected
        assert first.getstate()==second.getstate()
        assert rows==other==[list(row) for row in expected]


def test_cpp_acceleration_preserves_complete_search_trajectory_and_plan():
    board=Board(8,3,[0]*24,{p:Spot(p,p%4,2) for p in [1,4,6,9,12,16,20]},
                [0,7,23],10,[35],3,5)
    agents=board.initial_agents([1,0,0])
    options=dict(coverage_seeds=4,alns_iterations=32,local_candidates=8,
                 rescue_candidates=8,exchange_candidates=8,exchange_rounds=1)
    for seed in (3,13,103):
        py_pool,cpp_pool=[],[]
        python=plan_day(board,agents,{},35,seed=seed,search=options,candidate_sink=py_pool)
        native=plan_day(board,agents,{},35,seed=seed,search=options,candidate_sink=cpp_pool,native_search=True)
        assert native.actions==python.actions and native.result==python.result
        assert [p.actions for p in cpp_pool]==[p.actions for p in py_pool]
        assert native.diagnostics['improvements']==python.diagnostics['improvements']
        assert native.diagnostics['native_search']['repair_calls']>0
