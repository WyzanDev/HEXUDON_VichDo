from argparse import Namespace
from copy import deepcopy
import json
from pathlib import Path

import pytest

from hexudon.app.api import Settings
from hexudon.core.models import Board
from hexudon.solvers.planning import SEED_DERIVATION, day_seed, seed_fingerprint
from hexudon.app.runner import run_offline


def config():
    return {'map': {'width': 3, 'height': 3, 'cells': [[0] * 3 for _ in range(3)]},
            'spots': [{'pos': 3, 'brand': 0, 'stocks': 2},
                      {'pos': 4, 'brand': 1, 'stocks': 2},
                      {'pos': 5, 'brand': 2, 'stocks': 2}],
            'agents': [0, 2, 8], 'fuelLimits': 12, 'daySteps': [12, 9, 15],
            'players': 1, 'busyThreshold': 3, 'jammedThreshold': 5}


def test_seed_ignores_game_identity_and_metadata_and_normalizes_json():
    first = config()
    first.update(game_id='Q01', startsAt=100, daySeconds=[30] * 3)
    second = deepcopy(first)
    second.update(game_id='Q02', startsAt=999, daySeconds=[45] * 3, team_id='other')
    second['spots'].reverse()
    second['busyThreshold'] = 3.0
    second['jammedThreshold'] = 5.0
    second = dict(reversed(list(second.items())))
    a, b = Board.from_json(first), Board.from_json(second)
    assert seed_fingerprint(a) == seed_fingerprint(b)
    assert [day_seed(20261108, a, d) for d in range(3)] == [
        day_seed(20261108, b, d) for d in range(3)]


@pytest.mark.parametrize('field,value', [
    ('fuelLimits', 13), ('agents', [2, 0, 8]), ('daySteps', [12, 10, 15]),
    ('players', 2), ('busyThreshold', 4), ('jammedThreshold', 6),
    ('spots', [{'pos': 3, 'brand': 7, 'stocks': 2},
               {'pos': 4, 'brand': 1, 'stocks': 2}, {'pos': 5, 'brand': 2, 'stocks': 2}]),
    ('spots', [{'pos': 3, 'brand': 0, 'stocks': 3},
               {'pos': 4, 'brand': 1, 'stocks': 2}, {'pos': 5, 'brand': 2, 'stocks': 2}]),
    ('map', {'width': 3, 'height': 3, 'cells': [[0, 1, 0], [0] * 3, [0] * 3]}),
])
def test_gameplay_changes_affect_seed(field, value):
    first = config()
    second = {**first, field: value}
    a, b = Board.from_json(first), Board.from_json(second)
    assert seed_fingerprint(a) != seed_fingerprint(b)
    assert day_seed(20261108, a, 0) != day_seed(20261108, b, 0)


def test_practice_q01_q02_share_all_day_seeds_but_mock_maps_do_not():
    root = Path(__file__).resolve().parents[1]
    games = json.loads((root / 'configs/games.json').read_text())
    for group in ('practice', 'mock_test'):
        boards = [Board.from_json(json.loads((root / 'benchmarks/comparison-v1/inputs' /
                  f'{games[group][question]}.json').read_text())) for question in ('Q01', 'Q02')]
        seeds = [[day_seed(20261108, b, d) for d in range(len(b.day_steps))] for b in boards]
        assert (seeds[0] == seeds[1]) == (group == 'practice')


@pytest.mark.parametrize('solver', ['baseline', 'hybrid', 'coordinated', 'portfolio'])
def test_closed_loop_match_and_recorded_seeds_ignore_game_id(tmp_path, solver):
    search = {'coverage_seeds': 2, 'alns_iterations': 4, 'coverage_beam_width': 4,
              'coverage_beam_branches': 4, 'local_candidates': 2, 'rescue_candidates': 2,
              'exchange_candidates': 2, 'exchange_rounds': 1,
              'beam_width': 2, 'beam_depth': 2, 'branch_factor': 2,
              'polish_rounds': 0, 'route_master': False, 'patrol_beam_rounds': 0,
              'base_restarts': 0}
    runs = []
    for game_id in ('Q01', 'Q02'):
        settings = Settings('https://example.test', game_id, tmp_path / 'unused-token',
                            tmp_path / 'runs', 2, .01, 2,
                            {'refuelers': 1, 'refuel_threshold': .25, 'search': search},
                            solver=solver)
        runs.append(run_offline(settings, Namespace(types=None, run_name='same-config'), config()).data)
    first, second = runs
    assert first['complete_match'] and second['complete_match']
    assert first['final'] == second['final']
    assert first['seed_config_sha256'] == second['seed_config_sha256']
    assert first['seed_derivation'] == second['seed_derivation'] == SEED_DERIVATION
    for a, b in zip(first['rows'], second['rows'], strict=True):
        assert a['observation'] == b['observation']
        assert a['plan'] == b['plan']
        assert a['result'] == b['result']
        if solver != 'baseline':
            assert a['plan']['day_seed'] == a['plan']['diagnostics']['seed']
