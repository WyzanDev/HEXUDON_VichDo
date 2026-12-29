import pytest

from hexudon import multiplayer_topup, research_v3
from hexudon.hybrid import HybridPlan
from hexudon.models import Board, Spot
from hexudon.simulator import simulate_day


@pytest.mark.parametrize('players,day,flag,applied',[(3,0,True,True),(1,0,True,False),
                                                   (3,1,True,False),(3,None,True,False),(3,0,False,False)])
def test_topup_normal_entry_at_end_of_multiplayer_nonfinal_day(monkeypatch,players,day,flag,applied):
    board=Board(5,1,[0]*5,{1:Spot(1,0,2)},[2,2],20,[6,6],3,6,players=players)
    agents=board.initial_agents([1,0])
    incumbent=HybridPlan([[],[]],simulate_day(board,agents,{},[[],[]],6),[])
    alternative=HybridPlan([[-6],[]],simulate_day(board,agents,{},[[-6],[]],6),[])
    monkeypatch.setattr(research_v3,'coordinated_day',lambda *a,**kw:incumbent)
    calls=[]

    def refine(*a,**kw):
        calls.append(kw)
        return alternative,{'status':'checked','selected':True}

    monkeypatch.setattr(multiplayer_topup,'refine',refine)
    published=[]
    actual=research_v3.plan_day(board,agents,{},6,day=day,
                    search=dict(prefix_points=0,polish_rounds=0,route_master=False,multiplayer_topup=flag),
                    checkpoint=lambda c,s:published.append((c,s)))
    assert bool(calls)==applied
    assert actual.actions==(alternative.actions if applied else incumbent.actions)
    assert any(c is alternative and s=='multiplayer_topup' for c,s in published)==applied
    if applied:
        assert calls==[{'next_steps':6}]
        assert actual.diagnostics['multiplayer_topup']['selected']
