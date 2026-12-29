from hexudon.core.models import Agent, Board, Kind, Spot, Terrain
from hexudon.core.simulator import simulate_day
from hexudon.tanker.tanker_elastic import plan
from hexudon.tanker.tanker_timeline import TankerScheduler


def test_patrol_can_wait_for_tanker_before_its_fuel_runs_out():
    board = Board(5, 1, [Terrain.PLAIN] * 5, {3: Spot(3, 0, 1)}, [3, 0],
                  2, [8], 5, 9)
    agents = [Agent(Kind.REFUEL, 3), Agent(Kind.PATROL, 0, 1)]
    actions = [[], [2, 2, 2]]
    fixed = TankerScheduler(board, {}, 8, {})
    assert fixed.plan(agents, actions, target_fuel=0) is None
    assert plan(board, {}, agents, actions, 8, target_fuel=0, max_wait=1) is None
    planned = plan(board, {}, agents, actions, 8, target_fuel=0, max_wait=2)
    assert planned is not None
    assert planned[1] == [2, -2, 2, 2]
    assert simulate_day(board, agents, {}, planned, 8).servings == 1
