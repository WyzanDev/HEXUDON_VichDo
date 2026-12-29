import json
import sys

import pytest

research = pytest.importorskip('experiments.legacy.coverage_cp_sat', exc_type=ImportError)

from hexudon.core.models import Board, Spot
from hexudon.core.simulator import next_roads
from experiments.legacy.coverage_rollout import load_prefix
from experiments.legacy.practice_trajectory import extend


def solve_saved_trajectory(board, actions):
    roles = [0, 1]
    initial = load_prefix(board, roles, {'rows': [], 'score': [0, 0, 0]})
    state = initial
    for day, commands in enumerate(actions):
        state = extend(board, state, commands, day)
        assert state is not None
    model = research.GridCoverage(board, roles, initial, state.rows, 0, len(actions))
    assert model.model.Validate() == ''
    solver = research.cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.max_time_in_seconds = 5
    solver.parameters.fix_variables_to_their_hinted_value = True
    assert solver.Solve(model.model) == research.cp_model.OPTIMAL
    decoded = model.decode(solver)
    assert decoded.score() == state.score()
    assert decoded.agents == state.agents
    assert decoded.traffic == state.traffic
    return state


def test_grid_model_replays_multiple_refills_and_cross_day_fuel():
    board = Board(3, 1, [0, 0, 0], {p: Spot(p, p, 1) for p in range(3)},
                  [0, 2], 1, [4, 4], 1, 2)
    state = solve_saved_trajectory(board, [
        [[2, 2], [5, 2]],
        [[5, 5], [5]],
    ])
    assert state.score() == (3, 6, 6)


def test_grid_model_replays_congestion_from_both_previous_days():
    board = Board(3, 1, [0, 1, 0], {0: Spot(0, 0, 1), 2: Spot(2, 1, 1)},
                  [0, 2], 3, [3, 4, 6], 1, 2)
    state = solve_saved_trajectory(board, [
        [[2, 2], []],
        [[5, 5], [5, 5]],
        [[2, 2], [2, 2]],
    ])
    assert state.score() == (2, 6, 6)
    assert next_roads(board, state.traffic)[1] == 2


def test_grid_model_finds_a_missing_brand_outside_the_warm_route():
    board = Board(3, 1, [0, 0, 0], {p: Spot(p, p, 1) for p in range(3)},
                  [0, 2], 2, [4], 1, 2)
    initial = load_prefix(board, [0, 1], {'rows': [], 'score': [0, 0, 0]})
    warm = extend(board, initial, [[2], []], 0)
    assert warm.score() == (2, 2, 2)
    model = research.GridCoverage(board, [0, 1], initial, warm.rows, 0, 1)
    model.model.Add(model.coverage_objective > model.baseline_objective)
    solver = research.cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.max_time_in_seconds = 5
    assert solver.Solve(model.model) == research.cp_model.OPTIMAL
    assert model.decode(solver).score() == (3, 3, 3)


def test_terminal_fuel_preference_keeps_coverage_as_the_first_priority():
    board = Board(3, 1, [0, 0, 0], {p: Spot(p, p, 1) for p in range(3)},
                  [0], 2, [4], 1, 2)
    initial = load_prefix(board, [0], {'rows': [], 'score': [0, 0, 0]})
    warm = extend(board, initial, [[]], 0)
    model = research.GridCoverage(board, [0], initial, warm.rows, 0, 1, terminal_fuel=True)
    solver = research.cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.max_time_in_seconds = 5
    assert solver.Solve(model.model) == research.cp_model.OPTIMAL
    result = model.decode(solver)
    assert result.score() == (3, 3, 3)
    assert result.agents[0].fuel == 0 < warm.agents[0].fuel


def test_cli_retains_the_balanced_handoff_when_coverage_and_servings_tie(tmp_path, monkeypatch):
    config = dict(map=dict(width=4, height=1, cells=[[0, 0, 0, 0]]),
                  spots=[dict(pos=1, brand=0, stocks=1), dict(pos=2, brand=1, stocks=1)],
                  agents=[0, 3], fuelLimits=3, daySteps=[4], busyThreshold=1,
                  jammedThreshold=2, players=1)
    fixture = tmp_path / 'fixture.json'
    fixture.write_text(json.dumps(config))
    board = Board.from_json(config)
    initial = load_prefix(board, [0, 1], {'rows': [], 'score': [0, 0, 0]})
    warm = extend(board, initial, [[2, 2], []], 0)
    assert warm.agents[0].fuel == 1
    source = tmp_path / 'warm.json'
    source.write_text(json.dumps(dict(fixture=str(fixture), roles=[0, 1],
                                     score=list(warm.score()), rows=warm.rows)))
    output = tmp_path / 'result.json'
    monkeypatch.setattr(sys, 'argv', ['coverage_cp_sat', '--warm', str(source), '--output', str(output),
                                     '--seconds', '5', '--workers', '1', '--free-agents', '1',
                                     '--minimum-terminal-fuel', '2', '--terminal-fuel'])
    research.main()
    report = json.loads(output.read_text())
    assert report['score'] == list(warm.score())
    assert report['rows'][0]['end_agents'][0]['fuel'] == board.fuel_limit
    assert report['replay']['valid']
