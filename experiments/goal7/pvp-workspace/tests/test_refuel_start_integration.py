"""The optional refuel repair must run through the normal portfolio entry."""
import pytest

from hexudon import research_v3, refuel_start_cover
from hexudon.hybrid import HybridPlan
from hexudon.models import Board, Spot
from hexudon.simulator import simulate_day


@pytest.mark.parametrize('players,limit,enabled', [(3, 105, True), (1, 105, False), (3, 0, False), (3, 4, False)])
def test_optional_refuel_repair_is_published_and_kept(monkeypatch, players, limit, enabled):
    board = Board(5, 1, [0]*5, {1: Spot(1, 0, 2)}, [2,2], 20, [6], 3,6,players=players)
    agents = board.initial_agents([1,0])
    empty = HybridPlan([[],[]],simulate_day(board,agents,{},[[],[]],6),[])
    better = HybridPlan([[],[5]],simulate_day(board,agents,{},[[],[5]],6),[])
    monkeypatch.setattr(research_v3, 'coordinated_day', lambda *a, **kw: empty)
    calls = []

    def refine(*args):
        calls.append(args)
        return better, {'status':'checked', 'accepted':1}

    monkeypatch.setattr(refuel_start_cover, 'refine', refine)
    published = []
    selected = research_v3.plan_day(board,agents,{},6,day=0,
                    search=dict(prefix_points=0,polish_rounds=0,route_master=False,refuel_start_cover_steps=limit),
                    checkpoint=lambda candidate,stage:published.append((candidate,stage)))
    assert bool(calls) == enabled
    assert selected.actions == (better.actions if enabled else empty.actions)
    assert any(plan is better and stage=='refuel_start_cover' for plan,stage in published) == enabled
    assert selected.diagnostics['refuel_start_cover'].get('accepted',0) == int(enabled)


@pytest.mark.parametrize('value',[-1,True,1.5])
def test_invalid_refuel_limit_rejected_before_search(value):
    with pytest.raises(ValueError,match='non-negative integers'):
        research_v3.plan_day(None,[],{},6,search={'refuel_start_cover_steps':value})
