import pytest

from hexudon.core.models import Agent, Board, Kind, Spot, Terrain
from hexudon.core.simulator import InvalidPlan, simulate_day
from hexudon.tanker.tanker_timeline import TankerScheduler


def test_tanker_meets_patrol_at_arrival_before_next_departure():
    board = Board(4, 1, [Terrain.PLAIN] * 4, {3: Spot(3, 0, 1)},
                  [2, 0], 2, [6], 5, 9)
    agents = [Agent(Kind.REFUEL, 2), Agent(Kind.PATROL, 0, 1)]
    patrol = [2, 2, 2]
    with pytest.raises(InvalidPlan, match='insufficient fuel'):
        simulate_day(board, agents, {}, [[], patrol], 6)

    scheduler = TankerScheduler(board, {}, 6, {})
    planned = scheduler.plan(agents, [[], patrol], target_fuel=0)
    assert planned is not None
    assert planned[1] == patrol
    result = simulate_day(board, agents, {}, planned, 6, capture=True)
    assert result.frames[2]['agents'][1]['fuel'] == 2
    assert result.servings == 1


def test_tanker_rejects_unreachable_required_contact():
    board = Board(4, 1, [Terrain.PLAIN] * 4, {}, [3, 0], 2, [4], 5, 9)
    agents = [Agent(Kind.REFUEL, 3), Agent(Kind.PATROL, 0, 1)]
    scheduler = TankerScheduler(board, {}, 4, {})
    assert scheduler.plan(agents, [[], [2, 2]], target_fuel=0) is None


def test_tanker_can_meet_a_patrol_and_finish_at_a_required_cell():
    board = Board(5, 1, [Terrain.PLAIN] * 5, {}, [2, 0], 2, [6], 5, 9)
    agents = [Agent(Kind.REFUEL, 2), Agent(Kind.PATROL, 0, 1)]
    actions = [[], [2, 2, 2]]
    scheduler = TankerScheduler(board, {}, 6, {})

    planned = scheduler.plan(agents, actions, target_fuel=0, end_pos=0)
    assert planned is not None
    assert simulate_day(board, agents, {}, planned, 6).agents[0].pos == 0
    assert scheduler.plan(agents, actions, target_fuel=0, end_pos=4) is None
