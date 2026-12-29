from itertools import combinations, product
import random

from hexudon.solvers.coordinated import accept_search
from hexudon.core.models import Board, Spot
from hexudon.solvers.hybrid import Decoder, Plan
from hexudon.patrol.patrol_select import solve, refine
from hexudon.core.simulator import simulate_day
from hexudon.patrol.patrol_rendezvous import refine as rendezvous_refine


def test_select_matches_exhaustive_subsequences_and_incidental_rewards():
    for seed in range(6):
        rng=random.Random(seed);n=5
        prizes=[1]*n;brands=[i%3 for i in range(n)];order=list(range(n));rng.shuffle(order)
        edges=[[[ (rng.randrange(1,6),rng.randrange(1,5),(1<<(j-1)) if j else 0) ]
                 for j in range(n+1)] for i in range(n+1)]
        # An incidental pickup can precede its index in the prescribed order.
        edges[0][order[0]+1][0]=(2,2,(1<<order[0])|(1<<order[-1]))
        expected=(0,0,0,0)
        for k in range(n+1):
            for slots in combinations(range(n),k):
                last=0;mask=0;t=f=0
                for s in slots:
                    target=order[s];dt,df,m=edges[last][target+1][0];t+=dt;f+=df;mask|=m;last=target+1
                if t<=9 and f<=8:
                    b={brands[i] for i in range(n) if mask&(1<<i)}
                    expected=max(expected,(len(b),len(b),mask.bit_count(),-f))
        routes,_=solve(prizes,brands,edges,order,9,8,width=4096,keep=32)
        assert tuple(routes[0]['score'])==expected


def test_search_acceptance_protects_coverage_and_respects_loss_threshold():
    rng=random.Random(7)
    assert not accept_search((3,2,200),(3,3,10),(3,3,10),'threshold',100,rng)
    assert accept_search((3,3,9),(3,3,10),(3,3,10),'threshold',1,rng)
    assert not accept_search((3,3,8),(3,3,10),(3,3,10),'record',1,rng)


def test_select_refinement_replays_and_is_deterministic():
    board=Board(6,1,[0]*6,{1:Spot(1,0,2),3:Spot(3,1,2)},[5,0],20,[10],3,5)
    agents=board.initial_agents([1,0]);actions=[[-10],[2,-8]]
    initial=Plan(actions,simulate_day(board,agents,{},actions,10),[])
    decoder=Decoder(board,agents,{},10,set(),.25)
    a,info=refine(board,agents,{},10,initial,decoder,orders=3,seed=7)
    b,other=refine(board,agents,{},10,initial,decoder,orders=3,seed=7)
    assert a.actions==b.actions and info==other
    assert a.result.servings==2
    assert a.result==simulate_day(board,agents,{},a.actions,10)


def test_rendezvous_search_plans_new_multiple_refills_and_waits():
    board=Board(6,1,[0]*6,{p:Spot(p,p//2,2) for p in (1,3,5)},[2,0],2,[12],3,5)
    agents=board.initial_agents([1,0]);actions=[[-6,2,2],[2]]
    initial=Plan(actions,simulate_day(board,agents,{},actions,12),[])
    decoder=Decoder(board,agents,{},12,set(),.25)
    result,info=rendezvous_refine(board,agents,{},12,initial,decoder,width=128)
    assert result.result.servings==3 and initial.result.servings==1
    assert result.actions[0]==initial.actions[0]
    assert result.result==simulate_day(board,agents,{},result.actions,12)
    assert sum(c['rejected'] for c in info['calls'])==0
