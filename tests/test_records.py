import json

import pytest

from hexudon.app.api import APIError
from hexudon.app.cli import verify_replay
from hexudon.core.models import Board
from hexudon.core.records import RunStore, load_replay, read, require_same_round
from hexudon.core.simulator import simulate_day
from test_cli import Server, options


def make_store(tmp_path):
    server = Server(tmp_path)
    store = RunStore(tmp_path / 'runs', 'game', 'baseline', server.config, mode='practice')
    store.data['team_id'] = '53'
    return server, store


def record(server, store, *, migration=False):
    actions = [[-8], [5, 4, -4], [-8]]
    store.record(0, server.get('day'), actions, runtime={'planning_seconds': None if migration else .2},
                 measure_validation=not migration)
    return actions


def test_named_runs_never_overwrite(tmp_path):
    server, first = make_store(tmp_path)
    second = RunStore(tmp_path / 'runs', 'game', 'baseline', server.config, mode='offline')
    assert first.path.name == 'baseline' and second.path.name == 'baseline-02'
    assert sorted(p.name for p in first.path.iterdir()) == ['days', 'result.json']
    first.flush()
    reopened = RunStore.open(first.path)
    assert reopened.data == first.data
    assert len(list(first.path.parent.iterdir())) == 2


@pytest.mark.parametrize('game,name', [('..', 'baseline'), ('game', '../token'), ('/tmp', 'base')])
def test_names_cannot_escape_run_directory(tmp_path, game, name):
    server = Server(tmp_path)
    with pytest.raises(ValueError):
        RunStore(tmp_path / 'runs', game, name, server.config, mode='practice')


def test_unsubmitted_prediction_is_not_a_completed_result(tmp_path):
    server, store = make_store(tmp_path)
    record(server, store)
    store.finish('partial')
    saved = read(store.path / 'result.json')
    assert saved['recorded_days'] == 1
    assert saved['submitted_days'] == saved['resolved_days'] == 0
    assert not saved['complete_match']
    assert saved['rows'][0]['result'] is None
    assert saved['final_source'] == 'prediction'


def test_historical_timings_stay_unknown(tmp_path):
    server, store = make_store(tmp_path)
    record(server, store, migration=True)
    saved = read(store.path / 'result.json')
    assert saved['timing']['planning_seconds']['total'] is None
    assert saved['timing']['validation_seconds']['samples'] == 0


def test_server_reconciliation_and_verifier_round_trip(tmp_path):
    server, store = make_store(tmp_path)
    actions = record(server, store)
    b = Board.from_json(server.config)
    result = simulate_day(b, b.initial_agents(server.types), {}, actions, 8, capture=True)
    replay = {'days': [{'day': 0, 'steps': 8, 'road_condition': {}, 'teams': [{
        'team_id': '53', 'servings': result.servings, 'types': len(result.brands),
        'kinds': server.types, 'frames': result.frames}]}]}
    store.accepted(0, {'ok': True, 'day': 0}, .03)
    store.reconcile(replay, {'detail': {'53': {'distinct_types': 1, 'cumulative_daily_types': 1,
                                            'total_servings': 1}}})
    store.finish('finished')
    saved = read(store.path / 'result.json')
    assert saved['final'] == [1, 1, 1] and saved['final_source'] == 'server'
    assert saved['complete_match']
    assert saved['verification']['verified_days'] == 1
    assert saved['timing']['submit_seconds']['total'] == .03
    assert saved['rows'][0]['result']['agent_metrics'][1]['servings'] == 1
    config, replay, history = load_replay(store.path)
    assert verify_replay(Board.from_json(config), replay, history)['verified_days'] == 1


def test_failed_submission_preserves_the_plan_and_error(tmp_path, monkeypatch):
    from hexudon.app.cli import play
    server = Server(tmp_path)
    monkeypatch.setattr('hexudon.app.cli.team_state', lambda c, s: s['teams']['53'])
    def reject(*args):
        raise APIError(422, 'invalid submission')
    monkeypatch.setattr(server, 'submit', reject)
    with pytest.raises(APIError):
        play(server, options())
    saved = read(server.settings.output_dir / 'game/baseline/result.json')
    assert saved['status'] == 'failed' and not saved['complete_match']
    assert saved['rows'][0]['submission']['accepted'] is None
    assert saved['events'][-1]['kind'] == 'error'


def test_same_game_id_with_new_start_time_is_a_different_round():
    require_same_round({'startsAt': 100}, {'startsAt': 100.0})
    with pytest.raises(ValueError, match='restarted'):
        require_same_round({'startsAt': 100}, {'startsAt': 700})
