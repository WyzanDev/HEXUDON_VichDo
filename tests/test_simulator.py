from collections import Counter
import json
from pathlib import Path

import pytest

from hexudon.app.cli import verify_replay
from hexudon.core.records import load_replay
from hexudon.core.models import Agent, Board, Kind, Spot, Terrain
from hexudon.core.simulator import InvalidPlan, next_roads, pad_day_actions, simulate_day


def board():
    return Board(4, 3, [0] * 12, {5: Spot(5, 7, 1)}, [4, 6, 8], 4, [12, 12], 3, 5)


def test_boundaries_and_pond():
    b = board()
    assert b.neighbor(0, 5) is None
    assert b.neighbor(3, 2) is None  # no wrapping to the next row
    assert b.neighbor(4, 0) is None
    b.cells[5] = Terrain.POND
    with pytest.raises(InvalidPlan):
        simulate_day(b, [Agent(Kind.PATROL, 4, 4)], {}, [[2]], 2)


@pytest.mark.parametrize('actions,steps', [([[2]], 1), ([[2, 2, 2]], 4), ([[6]], 3),
                                         ([[True]], 3), ([[-4]], 3), ([], 3)])
def test_invalid_commands_and_day_boundary(actions, steps):
    with pytest.raises(InvalidPlan):
        simulate_day(board(), [Agent(Kind.PATROL, 4, 4)], {}, actions, steps)


def test_not_enough_fuel_rejects_whole_plan():
    with pytest.raises(InvalidPlan, match='fuel'):
        simulate_day(board(), [Agent(Kind.PATROL, 4, 0)], {}, [[2]], 2)


def test_source_cost_and_arrival_fuel():
    b = board()
    b.cells[4] = Terrain.MOUNTAIN
    r = simulate_day(b, [Agent(Kind.PATROL, 4, 4)], {}, [[2]], 3, capture=True)
    assert [f['agents'][0]['cell'] for f in r.frames] == [4, 4, 4, 5]
    assert [f['agents'][0]['fuel'] for f in r.frames] == [4, 4, 4, 2]


def test_stock_shared_within_team_and_visited_reset_daily():
    b = board()
    a = [Agent(Kind.PATROL, 4, 4), Agent(Kind.PATROL, 6, 4)]
    r = simulate_day(b, a, {}, [[2], [5]], 2)
    assert r.servings == 1 and r.stock[5] == 0
    again = simulate_day(b, r.agents, {}, [[-2], [-2]], 2)
    assert again.servings == 1


def test_same_agent_cannot_collect_twice():
    b = board()
    b.spots[5] = Spot(5, 7, 3)
    r = simulate_day(b, [Agent(Kind.PATROL, 4, 4)], {}, [[2, 5, 2]], 6)
    assert r.servings == 1


def test_tanker_can_rescue_stationary_empty_patrol():
    b = board()
    a = [Agent(Kind.REFUEL, 4), Agent(Kind.PATROL, 5, 0)]
    r = simulate_day(b, a, {}, [[2, -3], [-3, 2]], 5, capture=True)
    assert r.agents[1].pos == 6 and r.agents[1].fuel == 3
    assert r.frames[2]['agents'][1]['fuel'] == b.fuel_limit


def test_road_traffic_uses_two_days_and_all_teams():
    b = board()
    b.cells[4] = Terrain.ROAD
    r = simulate_day(b, [Agent(Kind.PATROL, 4, 4)], {4: 2}, [[2]], 4)
    assert r.traffic[4] == 4
    assert next_roads(b, [Counter({4: 2}), Counter({4: 8})], players=2)[4] == 2
    assert next_roads(b, [Counter({4: 100}), Counter(), Counter()], players=2)[4] == 0


def test_padding_explicit_waits_preserves_all_frames_and_traffic():
    b = board()
    b.cells[4] = Terrain.ROAD
    b.cells[5] = Terrain.MOUNTAIN
    agents = [Agent(Kind.REFUEL, 4), Agent(Kind.PATROL, 6, 4)]
    actions = [[2], [5, -1]]
    roads = {4: 2}
    padded = pad_day_actions(b, agents, roads, actions, 8)
    assert padded == [[2, -4], [5, -1, -5]]
    assert actions == [[2], [5, -1]]
    assert simulate_day(b, agents, roads, actions, 8, capture=True) == simulate_day(
        b, agents, roads, padded, 8, capture=True)
    assert pad_day_actions(b, agents, roads, padded, 8) == padded


def test_padding_stationary_agent_and_rejecting_overrun():
    b = board()
    agents = [Agent(Kind.PATROL, 4, 4)]
    assert pad_day_actions(b, agents, {}, [[]], 3) == [[-3]]
    with pytest.raises(InvalidPlan):
        pad_day_actions(b, agents, {}, [[-4]], 3)


def test_real_server_replay_if_available():
    root = Path(__file__).resolve().parents[1]
    directory = root / 'runs/c57bfe4b-55ef-416f-893f-1ccaf86a8b87/baseline'
    if not (directory / 'result.json').exists():
        pytest.skip('Fetch a reference replay to run this integration regression')
    config, replay, actions = load_replay(directory)
    b = Board.from_json(config)
    result = verify_replay(b, replay, actions)
    assert result['verified_days'] == len(b.day_steps)
