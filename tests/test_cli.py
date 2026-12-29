from argparse import Namespace
import json
import os
import time

import pytest

from hexudon.app.api import APIError, Settings
from hexudon.app.cli import play
from hexudon.core.models import Board
from hexudon.solvers.greedy import plan_day as greedy_plan
from hexudon.solvers.planning import day_seed, seed_fingerprint
from hexudon.core.simulator import simulate_day


class Server:
    def __init__(self, tmp_path, *, selection=False, hide_board=False, deadline=None):
        self.settings = Settings('https://example.test', 'game', tmp_path / 'token.txt',
                                 tmp_path / 'runs', 2, 0.01, 2, {'refuelers': 1})
        self.config = {'map': {'width': 3, 'height': 3, 'cells': [[0]*3 for _ in range(3)]},
                       'spots': [{'pos': 4, 'brand': 1, 'stocks': 2}], 'agents': [0, 2, 6],
                       'fuelLimits': 8, 'daySteps': [8], 'players': 1,
                       'busyThreshold': 3, 'jammedThreshold': 5}
        self.selected, self.hide_board = not selection, hide_board
        self.deadline = deadline
        self.submissions = []
        self.types = [1, 0, 0]

    def get(self, resource):
        if resource == 'config':
            return self.config
        if resource == 'board':
            if self.hide_board and not self.selected:
                raise APIError(409, 'not public during selection')
            return {'is_practice': True, 'no_reset': False}
        if resource == 'state':
            return {'status': 'finished' if self.submissions else 'in_progress',
                    'day': len(self.submissions), 'day_deadline_in': self.deadline,
                    'teams': {'53': {'types_selected': self.selected, 'distinct_types': []}}}
        if resource == 'day':
            return {'day': 0, 'endsAt': None, 'traffics': [], 'others': [],
                    'agents': [vars(a) for a in Board.from_json(self.config).initial_agents(self.types)]}
        return {'actions': []} if resource == 'actions' else {'days': []} if resource == 'replay' else {}

    def select(self, kinds):
        self.selected, self.types = True, kinds
        return {'ok': True}

    def submit(self, day, actions, mode):
        assert day == 0
        b = Board.from_json(self.config)
        simulate_day(b, b.initial_agents(self.types), {}, actions, b.day_steps[0])
        for start, commands in zip(b.starts, actions, strict=True):
            pos, used = start, 0
            for command in commands:
                if command < 0:
                    used -= command
                else:
                    used += b.costs(pos, {})[0]
                    pos = b.neighbor(pos, command)
            assert used == b.day_steps[0], 'Server requires exactly the full day'
        self.submissions.append((day, actions, mode))
        return {'ok': True, 'day': day}


def options(mode='practice'):
    return Namespace(mode=mode, reset=False, watch=True, max_days=10, max_wait=1, types=None)


def test_play_accepts_actual_server_in_progress_and_advances(tmp_path, monkeypatch):
    server = Server(tmp_path)
    monkeypatch.setattr('hexudon.app.cli.team_state', lambda c, s: s['teams']['53'])
    play(server, options())
    assert len(server.submissions) == 1
    assert list(server.settings.output_dir.glob('game/baseline/days/day00/plan.json'))
    assert list(server.settings.output_dir.glob('game/baseline/result.json'))


def test_can_select_agents_when_board_is_hidden(tmp_path, monkeypatch):
    server = Server(tmp_path, selection=True, hide_board=True)
    monkeypatch.setattr('hexudon.app.cli.team_state', lambda c, s: s['teams']['53'])
    play(server, options())
    assert server.selected and len(server.submissions) == 1


def test_live_deadline_rejects_before_post(tmp_path, monkeypatch):
    server = Server(tmp_path, deadline=0)
    monkeypatch.setattr('hexudon.app.cli.team_state', lambda c, s: s['teams']['53'])
    with pytest.raises(ValueError, match='deadline'):
        play(server, options('live'))
    assert not server.submissions


@pytest.mark.skipif(os.name != 'posix', reason='test planner is inherited across fork')
def test_live_deadline_submits_latest_valid_checkpoint(tmp_path, monkeypatch):
    server = Server(tmp_path, deadline=1.6)
    server.settings.deadline_margin_seconds = .25
    monkeypatch.setattr('hexudon.app.cli.team_state', lambda c, s: s['teams']['53'])

    def slow_planner(settings, board, agents, roads, steps, *, checkpoint, **kwargs):
        checkpoint(greedy_plan(board, agents, roads, steps), 'test_checkpoint')
        time.sleep(10)

    monkeypatch.setattr('hexudon.app.runner.make_plan', slow_planner)
    play(server, options('live'))
    assert len(server.submissions) == 1
    result = json.loads((server.settings.output_dir / 'game/baseline/result.json').read_text())
    assert result['rows'][0]['plan']['diagnostics']['live_budget'] == {
        'status': 'planning cutoff', 'checkpoint': 'test_checkpoint'}
    assert result['rows'][0]['runtime']['planning_seconds'] < 1.6


def test_portfolio_dispatch_prebuilds_native_and_validates_before_submission(tmp_path, monkeypatch):
    server = Server(tmp_path)
    server.settings.solver = 'portfolio'
    server.settings.run_name = 'portfolio-test'
    server.settings.planner['search'] = {
        'coverage_seeds': 2, 'alns_iterations': 4, 'coverage_beam_width': 4,
        'coverage_beam_branches': 4, 'local_candidates': 2, 'rescue_candidates': 2,
        'exchange_candidates': 2, 'exchange_rounds': 1, 'polish_rounds': 1,
        'swap_star_candidates': 2, 'prefix_points': 2, 'solo_columns': 2,
        'master_columns': 8, 'master_nodes': 1000, 'master_work': 100000,
        'terminal_access': True, 'patrol_beam_rounds': 1, 'patrol_beam_width': 16}
    monkeypatch.setattr('hexudon.app.cli.team_state', lambda c, s: s['teams']['53'])
    play(server, options())
    assert len(server.submissions) == 1
    data = json.loads((server.settings.output_dir / 'game/portfolio-test/result.json').read_text())
    assert data['solver'] == 'portfolio-v3'
    assert {'route_master', 'patrol_beam'} == data['native_kernels'].keys()
    assert data['rows'][0]['plan']['valid']
    assert data['rows'][0]['plan']['diagnostics']['future_day_rollouts'] == 0
    board = Board.from_json(server.config)
    assert data['seed_config_sha256'] == seed_fingerprint(board)
    assert data['rows'][0]['plan']['day_seed'] == day_seed(server.settings.seed, board, 0)
    assert data['rows'][0]['plan']['day_seed'] == data['rows'][0]['plan']['diagnostics']['seed']
